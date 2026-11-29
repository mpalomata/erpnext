# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# See license.txt

import frappe
from frappe.utils import add_days, add_months, get_first_day, get_last_day, getdate

from erpnext.accounts.doctype.month_end_close.month_end_steps import REVIEWER, STEPS
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Company PH"
CASH = "1101 - Cash on Hand - _TCPH"
REVIEWER_USER = "test_mec_reviewer@example.com"
CLERK_USER = "test_mec_clerk@example.com"


def ledger(account_name):
	return frappe.db.get_value("Account", {"company": COMPANY, "account_name": account_name, "is_group": 0})


def make_je(posting_date, amount=100, submit=True, attach=True, debit=CASH, credit=None):
	je = frappe.get_doc(
		{
			"doctype": "Journal Entry",
			"company": COMPANY,
			"posting_date": posting_date,
			"accounts": [
				{"account": debit, "debit_in_account_currency": amount, "cost_center": "Main - _TCPH"},
				{"account": credit or ledger("Capital Stocks"), "credit_in_account_currency": amount},
			],
		}
	).insert()
	if attach:
		frappe.get_doc(
			{
				"doctype": "File",
				"file_name": f"{je.name}.txt",
				"content": b"voucher",
				"attached_to_doctype": "Journal Entry",
				"attached_to_name": je.name,
				"is_private": 1,
			}
		).insert()
	if submit:
		je.submit()
	return je


def task(close, check_name=None, text=None):
	for t in close.tasks:
		if (check_name and t.check_name == check_name) or (text and t.task.startswith(text)):
			return t
	raise AssertionError(f"no task {check_name or text}")


def tick_manual(close, owner):
	for t in close.tasks:
		if not t.check_name and t.owner_role == owner and t.status == "Open":
			t.status = "Done"
	close.save()


def make_user(email, *roles):
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0}
		).insert()
	frappe.get_doc("User", email).add_roles(*roles)


class TestMonthEndClose(ERPNextTestSuite):
	def setUp(self):
		# Two months back, so no other test's "today" entries fall in it.
		self.month_start = get_first_day(add_months(getdate(), -2))
		self.month_end = get_last_day(self.month_start)
		frappe.db.delete("Month End Close", {"company": COMPANY})
		frappe.db.delete("Accounting Period", {"company": COMPANY})
		make_user(REVIEWER_USER, "Accounts Manager", "Accounts User")
		make_user(CLERK_USER, "Accounts User")

	def make_close(self, **kwargs):
		return frappe.get_doc(
			{
				"doctype": "Month End Close",
				"company": COMPANY,
				"from_date": add_days(self.month_start, 9),
				"close_due_date": add_days(self.month_end, 10),
				"reviewer": REVIEWER_USER,
				**kwargs,
			}
		).insert()

	def test_checklist_follows_the_process_flow(self):
		close = self.make_close()
		self.assertEqual(
			(getdate(close.from_date), getdate(close.to_date)), (self.month_start, self.month_end)
		)
		self.assertEqual(close.status, "In Progress")
		expected = sum(len(controls) for *_, controls in STEPS)
		self.assertEqual(len(close.tasks), expected)
		self.assertEqual([t.step for t in close.tasks][:3], ["1", "2", "2"], "steps are in process order")
		self.assertEqual(task(close, "review_recorded").owner_role, REVIEWER)
		self.assertEqual(close.closing_account, ledger("Retained Earnings"))
		self.assertRaises(frappe.DuplicateEntryError, self.make_close)

	def test_reviewer_must_be_a_second_manager(self):
		self.assertRaisesRegex(
			frappe.ValidationError, "other than the bookkeeper", self.make_close, reviewer="Administrator"
		)
		self.assertRaisesRegex(
			frappe.ValidationError, "Accounts Manager", self.make_close, reviewer=CLERK_USER
		)
		self.assertRaisesRegex(frappe.ValidationError, "not ended", self.make_close, from_date=getdate())

	def test_source_document_and_recording_checks(self):
		make_je(add_days(self.month_start, 1))
		bare = make_je(add_days(self.month_start, 2), attach=False)
		gap = make_je(add_days(self.month_start, 3), submit=False, attach=False)
		make_je(add_days(self.month_start, 4))
		close = self.make_close()
		close.run_checks()
		self.assertEqual(task(close, "supporting_documents").status, "Open")
		self.assertIn(bare.name, task(close, "supporting_documents").result)
		self.assertIn("Journal Entry", task(close, "draft_documents").result)
		self.assertEqual(task(close, "voucher_balance").status, "Done")
		self.assertEqual(task(close, "posting_references").status, "Done")
		self.assertEqual(task(close, "schedule_set").status, "Done")
		self.assertEqual(task(close, "investment_prices").status, "Not Applicable")

		# deleting the draft leaves a hole in the numbering
		gap.delete()
		close.reload()
		close.run_checks()
		self.assertEqual(task(close, "draft_documents").status, "Done")
		sequence = task(close, "voucher_sequence")
		self.assertEqual(sequence.status, "Open")
		self.assertIn(gap.name, sequence.result)

		# an automatic check can be overridden only with a note, and the override survives a re-run
		sequence.status = "Not Applicable"
		self.assertRaisesRegex(frappe.ValidationError, "Add a note", close.save)
		close.reload()
		sequence = task(close, "voucher_sequence")
		sequence.status, sequence.notes = "Not Applicable", "Draft deleted in error; reviewed"
		close.save()
		close.run_checks()
		self.assertEqual(task(close, "voucher_sequence").status, "Not Applicable")
		self.assertIn("overridden", task(close, "voucher_sequence").result)

		# an automatic check cannot be ticked by hand
		close.reload()
		task(close, "supporting_documents").status = "Done"
		self.assertRaisesRegex(frappe.ValidationError, "checked automatically", close.save)

	def test_review_corrections_closing_entries_and_sign_off(self):
		make_je(add_days(self.month_start, 2), amount=500, debit=ledger("Contractual Services"), credit=CASH)
		close = self.make_close()
		close.run_checks()
		self.assertRaisesRegex(
			frappe.ValidationError, "Finish steps 1 to 7", self.review, close, "Errors Found"
		)

		tick_manual(close, "Bookkeeper")
		self.assertRaises(frappe.PermissionError, close.record_review, "No Errors Found")  # bookkeeper
		close.reload()
		# the reviewer's own control point in step 6 is still open
		self.assertRaisesRegex(
			frappe.ValidationError, "Finish steps 1 to 7", self.review, close, "Errors Found"
		)
		with self.set_user(CLERK_USER):
			clerk_view = frappe.get_doc("Month End Close", close.name)
			task(clerk_view, text="Adjusting entry vouchers authorised").status = "Done"
			self.assertRaises(frappe.PermissionError, clerk_view.save)
		with self.set_user(REVIEWER_USER):
			reviewer_view = frappe.get_doc("Month End Close", close.name)
			tick_manual(reviewer_view, REVIEWER)

		self.review(close, "Errors Found")
		close.reload()
		self.assertEqual(close.status, "Corrections")
		self.assertEqual(task(close, "discrepancy_log").status, "Open")

		# step 9a: log the error, post and link the correction, supervisor approves
		close.append("discrepancies", {"description": "Fee posted to the wrong account", "amount": 500})
		close.save()
		close.run_checks()
		self.assertEqual(task(close, "discrepancy_log").status, "Done")
		self.assertEqual(task(close, "corrections_approved").status, "Open")
		fix = make_je(
			add_days(self.month_start, 20),
			amount=500,
			debit=ledger("Professional Fees"),
			credit=ledger("Contractual Services"),
		)
		close.discrepancies[0].correcting_entry = fix.name
		close.save()
		self.assertEqual(close.discrepancies[0].status, "Corrected")
		self.assertRaises(frappe.PermissionError, close.approve_corrections)
		with self.set_user(REVIEWER_USER):
			self.assertEqual(frappe.get_doc("Month End Close", close.name).approve_corrections(), 1)
		close.reload()
		self.assertEqual(close.discrepancies[0].status, "Approved")
		self.assertEqual(task(close, "corrections_approved").status, "Done")
		close.discrepancies[0].correcting_entry = None
		self.assertRaisesRegex(frappe.ValidationError, "cannot be changed", close.save)
		close.reload()

		# step 10 manual control, then step 11 closing entries
		tick_manual(close, "Bookkeeper")
		self.assertEqual(task(close, "nominal_zeroed").status, "Open")
		with self.change_settings("Accounts Settings", use_legacy_controller_for_pcv=1):
			pcv = close.make_closing_entries()
		close.reload()
		self.assertEqual(close.period_closing_voucher, pcv)
		self.assertEqual(task(close, "nominal_zeroed").status, "Done", task(close, "nominal_zeroed").result)
		self.assertEqual(task(close, "tb_post_closing").status, "Done")
		self.assertEqual(close.status, "Ready to Sign Off", close.open_tasks())

		close.submit()
		self.assertEqual(close.status, "Closed")
		self.assertTrue(close.accounting_period)
		self.assertRaises(frappe.ValidationError, make_je, add_days(self.month_start, 5))

		close.cancel()
		self.assertEqual(frappe.db.get_value("Accounting Period", close.accounting_period, "disabled"), 1)
		make_je(add_days(self.month_start, 5))

	def test_no_errors_path_skips_corrections(self):
		close = self.make_close(post_closing_entries=0)
		close.run_checks()
		tick_manual(close, "Bookkeeper")
		with self.set_user(REVIEWER_USER):
			tick_manual(frappe.get_doc("Month End Close", close.name), REVIEWER)
		self.review(close, "No Errors Found")
		close.reload()
		self.assertEqual(task(close, "corrections_approved").status, "Not Applicable")
		self.assertEqual(task(close, "nominal_zeroed").status, "Not Applicable")
		tick_manual(close, "Bookkeeper")
		self.assertEqual(close.status, "Ready to Sign Off", close.open_tasks())
		close.submit()
		self.assertEqual(close.status, "Closed")

	def review(self, close, outcome):
		with self.set_user(REVIEWER_USER):
			frappe.get_doc("Month End Close", close.name).record_review(outcome, "checked")
