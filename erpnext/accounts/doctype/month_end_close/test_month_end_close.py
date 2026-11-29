# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# See license.txt

import frappe
from frappe.utils import add_days, add_months, get_first_day, get_last_day, getdate

from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Company PH"
CASH = "1101 - Cash on Hand - _TCPH"
CAPITAL = frappe._dict()  # filled in setUp


def make_je(posting_date, amount=100, submit=True):
	je = frappe.get_doc(
		{
			"doctype": "Journal Entry",
			"company": COMPANY,
			"posting_date": posting_date,
			"accounts": [
				{"account": CASH, "debit_in_account_currency": amount},
				{"account": CAPITAL.account, "credit_in_account_currency": amount},
			],
		}
	).insert()
	if submit:
		je.submit()
	return je


def make_close(month_start, **kwargs):
	return frappe.get_doc(
		{"doctype": "Month End Close", "company": COMPANY, "from_date": month_start, **kwargs}
	).insert()


def complete_manual_tasks(close):
	for task in close.tasks:
		if not task.check_name:
			task.status = "Done"
	close.save()


class TestMonthEndClose(ERPNextTestSuite):
	def setUp(self):
		CAPITAL.account = frappe.db.get_value(
			"Account", {"company": COMPANY, "account_name": "Capital Stocks", "is_group": 0}
		)
		# A month before last, so no other test's "today" entries fall in it.
		self.month_start = get_first_day(add_months(getdate(), -2))
		self.month_end = get_last_day(self.month_start)
		frappe.db.delete("Month End Close", {"company": COMPANY})
		frappe.db.delete("Accounting Period", {"company": COMPANY})
		self.reviewer = "test_mec_reviewer@example.com"
		if not frappe.db.exists("User", self.reviewer):
			frappe.get_doc(
				{"doctype": "User", "email": self.reviewer, "first_name": "Reviewer", "send_welcome_email": 0}
			).insert()
		frappe.get_doc("User", self.reviewer).add_roles("Accounts Manager", "Accounts User")

	def test_defaults_and_period(self):
		close = make_close(add_days(self.month_start, 9))
		self.assertEqual(getdate(close.from_date), self.month_start)
		self.assertEqual(getdate(close.to_date), self.month_end)
		self.assertEqual(close.prepared_by, "Administrator")
		self.assertTrue(any(t.check_name == "draft_documents" for t in close.tasks))
		self.assertRaises(frappe.DuplicateEntryError, make_close, self.month_start)

	def test_current_month_cannot_be_closed(self):
		self.assertRaisesRegex(frappe.ValidationError, "not ended", make_close, getdate())

	def test_draft_check_finds_drafts(self):
		draft = make_je(add_days(self.month_start, 3), submit=False)
		close = make_close(self.month_start)
		failed = close.run_checks()
		task = next(t for t in close.tasks if t.check_name == "draft_documents")
		self.assertEqual(task.status, "Open")
		self.assertIn("Journal Entry", task.result)
		self.assertGreaterEqual(failed, 1)

		draft.delete()
		close.reload()
		close.run_checks()
		task = next(t for t in close.tasks if t.check_name == "draft_documents")
		self.assertEqual(task.status, "Done")
		self.assertEqual(task.done_by, "Administrator")

	def test_sign_off_needs_checklist_and_a_second_reviewer(self):
		make_je(add_days(self.month_start, 2))
		close = make_close(self.month_start)
		close.run_checks()
		self.assertRaisesRegex(frappe.ValidationError, "still open", close.submit)

		close.reload()
		complete_manual_tasks(close)
		self.assertRaisesRegex(frappe.ValidationError, "reviewed", close.submit)
		self.assertRaisesRegex(frappe.ValidationError, "cannot also review", close.mark_reviewed)

		with self.set_user(self.reviewer):
			close = frappe.get_doc("Month End Close", close.name)
			close.mark_reviewed("Looks right")
			close.submit()

		close.reload()
		self.assertEqual(close.reviewed_by, self.reviewer)
		self.assertTrue(close.accounting_period)

		# the month is now locked for journal entries and investment transactions
		self.assertRaises(frappe.ValidationError, make_je, add_days(self.month_start, 5))

		close.cancel()
		self.assertEqual(frappe.db.get_value("Accounting Period", close.accounting_period, "disabled"), 1)
		make_je(add_days(self.month_start, 5))
