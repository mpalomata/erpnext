# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Month End Close: a checklist for one company and month, reviewed by a second person.

Automatic checks are re-run on submit; signing off (submitting) needs every task done or marked
not applicable and a reviewer other than the preparer. With "Lock the Month" ticked, submitting
creates an Accounting Period that closes every period-closing doctype for the month; cancelling
the close disables that period again.
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, formatdate, get_first_day, get_last_day, getdate, now_datetime

DRAFT_CHECK_DOCTYPES = (
	"Sales Invoice",
	"Purchase Invoice",
	"Journal Entry",
	"Payment Entry",
	"Investment Transaction",
)

# check_name -> task label; manual tasks have no check_name
DEFAULT_TASKS = (
	("draft_documents", "No draft invoices, payments, journal or investment entries left in the month"),
	("bank_reconciliation", "All bank transactions in the month are matched"),
	("trial_balance", "Trial balance is in balance at month end"),
	("investment_prices", "Month-end prices are recorded for every investment held"),
	(None, "Depreciation, accruals and prepayments are posted"),
	(None, "Receivables and payables ageing is reviewed"),
	(None, "VAT and withholding tax figures are reviewed (BIR VAT Return, Withholding Tax Summary)"),
	(None, "Financial statements are reviewed"),
)


class MonthEndClose(Document):
	def validate(self):
		self.from_date = get_first_day(self.from_date)
		self.to_date = get_last_day(self.from_date)
		self.period_name = formatdate(self.from_date, "MMM yyyy")
		if getdate(self.to_date) >= getdate():
			# Accounting Period refuses future dates, and a month cannot be closed before it ends.
			frappe.throw(_("{0} has not ended yet").format(self.period_name), title=_("Month Not Over"))
		self.validate_duplicate()
		if not self.prepared_by:
			self.prepared_by = frappe.session.user
			self.prepared_on = now_datetime()
		if not self.tasks:
			self.set_default_tasks()
		self.stamp_tasks()

	def validate_duplicate(self):
		existing = frappe.db.exists(
			"Month End Close",
			{
				"company": self.company,
				"from_date": self.from_date,
				"docstatus": ("<", 2),
				"name": ("!=", self.name),
			},
		)
		if existing:
			frappe.throw(
				_("{0} already has a month-end close for {1}: {2}").format(
					self.company, self.period_name, existing
				),
				frappe.DuplicateEntryError,
			)

	def set_default_tasks(self):
		for check_name, task in DEFAULT_TASKS:
			self.append("tasks", {"task": _(task), "check_name": check_name, "status": "Open"})

	def stamp_tasks(self):
		previous = {}
		if not self.is_new():
			previous = {
				d.name: d.status
				for d in frappe.get_all(
					"Month End Close Task", filters={"parent": self.name}, fields=["name", "status"]
				)
			}
		for task in self.tasks:
			if task.status == "Open":
				task.done_by = task.done_on = None
			elif previous.get(task.name) != task.status or not task.done_by:
				task.done_by = frappe.session.user
				task.done_on = now_datetime()

	@frappe.whitelist()
	def run_checks(self):
		"""Run every automatic check and update its task. Returns the number that failed."""
		self.check_permission("write")
		failed = self._run_checks()
		self.save()
		return failed

	def _run_checks(self):
		failed = 0
		for task in self.tasks:
			if not task.check_name:
				continue
			check = CHECKS.get(task.check_name)
			if not check:
				continue
			passed, result = check(self)
			task.result = result
			if passed:
				if task.status == "Open":
					task.status = "Done"
			else:
				failed += 1
				task.status = "Open"
		return failed

	@frappe.whitelist()
	def mark_reviewed(self, notes: str | None = None):
		"""Record the current user as reviewer. The reviewer must not be the preparer."""
		self.check_permission("write")
		if "Accounts Manager" not in frappe.get_roles():
			frappe.throw(_("Only an Accounts Manager can review a month-end close"), frappe.PermissionError)
		if frappe.session.user == self.prepared_by:
			frappe.throw(
				_("The person who prepared the close cannot also review it"), title=_("Review Needed")
			)
		self.reviewed_by = frappe.session.user
		self.reviewed_on = now_datetime()
		if notes:
			self.review_notes = notes
		self.save()

	def before_submit(self):
		self._run_checks()
		self.stamp_tasks()
		open_tasks = [t.task for t in self.tasks if t.status == "Open"]
		if open_tasks:
			frappe.throw(
				_("These tasks are still open:") + "<br>" + "<br>".join(frappe.bold(t) for t in open_tasks),
				title=_("Checklist Not Complete"),
			)
		if not self.reviewed_by:
			frappe.throw(_("The close must be reviewed before it is signed off"), title=_("Review Needed"))
		if self.reviewed_by == self.prepared_by:
			frappe.throw(
				_("The person who prepared the close cannot also review it"), title=_("Review Needed")
			)

	def on_submit(self):
		if self.lock_books:
			self.lock_period()

	def on_cancel(self):
		if self.accounting_period and frappe.db.exists("Accounting Period", self.accounting_period):
			frappe.db.set_value("Accounting Period", self.accounting_period, "disabled", 1)

	def lock_period(self):
		existing = frappe.db.get_value(
			"Accounting Period",
			{"company": self.company, "start_date": self.from_date, "end_date": self.to_date},
		)
		if existing:
			period = frappe.get_doc("Accounting Period", existing)
			period.disabled = 0
			closed = {d.document_type for d in period.closed_documents}
			for doctype in frappe.get_hooks("period_closing_doctypes"):
				if doctype not in closed:
					period.append("closed_documents", {"document_type": doctype, "closed": 1})
			for row in period.closed_documents:
				row.closed = 1
			period.save(ignore_permissions=True)
		else:
			period = frappe.get_doc(
				{
					"doctype": "Accounting Period",
					"period_name": f"{self.period_name} Close",
					"company": self.company,
					"start_date": self.from_date,
					"end_date": self.to_date,
				}
			).insert(ignore_permissions=True)
		self.db_set("accounting_period", period.name)


# ---------------------------------------------------------------------- checks
# Each check returns (passed, message).


def check_draft_documents(doc):
	found = []
	for doctype in DRAFT_CHECK_DOCTYPES:
		count = frappe.db.count(
			doctype,
			{
				"company": doc.company,
				"docstatus": 0,
				"posting_date": ("between", (doc.from_date, doc.to_date)),
			},
		)
		if count:
			found.append(f"{count} {_(doctype)}")
	if found:
		return False, _("Drafts still open: {0}").format(", ".join(found))
	return True, _("No drafts")


def check_bank_reconciliation(doc):
	bt = frappe.qb.DocType("Bank Transaction")
	rows = (
		frappe.qb.from_(bt)
		.select(bt.name)
		.where(
			(bt.company == doc.company)
			& (bt.docstatus == 1)
			& (bt.date[doc.from_date : doc.to_date])
			& (bt.unallocated_amount > 0.005)
		)
	).run(pluck=True)
	if rows:
		return False, _("{0} bank transactions not matched").format(len(rows))
	return True, _("All matched")


def check_trial_balance(doc):
	gle = frappe.qb.DocType("GL Entry")
	from frappe.query_builder.functions import Sum

	row = (
		frappe.qb.from_(gle)
		.select(Sum(gle.debit).as_("debit"), Sum(gle.credit).as_("credit"))
		.where((gle.company == doc.company) & (gle.is_cancelled == 0) & (gle.posting_date <= doc.to_date))
	).run(as_dict=True)[0]
	difference = flt(flt(row.debit) - flt(row.credit), 2)
	if difference:
		return False, _("Debits and credits differ by {0}").format(difference)
	return True, _("Debits equal credits")


def check_investment_prices(doc):
	from erpnext.accounts.doctype.investment_transaction.investment_transaction import get_holdings

	holdings = get_holdings(doc.company, doc.to_date)
	missing = [
		security
		for security in holdings
		if not frappe.db.exists(
			"Investment Price",
			{"security": security, "price_date": ("between", (doc.from_date, doc.to_date))},
		)
	]
	if missing:
		return False, _("No price this month for: {0}").format(", ".join(missing[:10]))
	if not holdings:
		return True, _("No investments held")
	return True, _("Prices recorded for {0} securities").format(len(holdings))


CHECKS = {
	"draft_documents": check_draft_documents,
	"bank_reconciliation": check_bank_reconciliation,
	"trial_balance": check_trial_balance,
	"investment_prices": check_investment_prices,
}
