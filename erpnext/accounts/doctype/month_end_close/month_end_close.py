# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Month End Close: the month-end bookkeeping process flow for one company and month.

The checklist follows the twelve steps in month_end_steps.py. The bookkeeper works through
steps 1-7 (automatic checks plus ticked control points), then the reviewer (supervisor) records
the review outcome (step 8). If errors are found (step 9) each goes in the Discrepancy Log, the
bookkeeper links the correcting journal entry and the reviewer approves it (9a). Then the
financial statements are checked (10), the closing entries posted (11) and the close signed off,
which locks the month (12).

A failing automatic check can be overridden by marking it Not Applicable with a note; re-running
the checks keeps the override and updates the result. Cancelling a signed-off close reopens the
month: its closing entries are cancelled and its Accounting Period is disabled.
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, formatdate, get_first_day, get_last_day, getdate, now_datetime

from erpnext.accounts.doctype.month_end_close.month_end_checks import CHECKS, steps_done
from erpnext.accounts.doctype.month_end_close.month_end_steps import (
	BEFORE_CLOSING,
	BEFORE_REVIEW,
	REVIEWER,
	default_tasks,
)

REVIEWER_ROLE = "Accounts Manager"


class MonthEndClose(Document):
	def validate(self):
		self.from_date = get_first_day(self.from_date)
		self.to_date = get_last_day(self.from_date)
		self.period_name = formatdate(self.from_date, "MMM yyyy")
		if getdate(self.to_date) >= getdate():
			# Accounting Period refuses future dates, and a month cannot be closed before it ends.
			frappe.throw(_("{0} has not ended yet").format(self.period_name), title=_("Month Not Over"))
		self.validate_duplicate()
		self.validate_reviewer()
		if not self.prepared_by:
			self.prepared_by = frappe.session.user
			self.prepared_on = now_datetime()
		if not self.tasks:
			for task in default_tasks():
				self.append("tasks", {**task, "task": _(task["task"]), "activities": _(task["activities"])})
		if self.post_closing_entries and not self.closing_account:
			self.closing_account = frappe.db.get_value(
				"Account",
				{
					"company": self.company,
					"account_name": "Retained Earnings",
					"is_group": 0,
					"root_type": "Equity",
				},
			)
		self.stamp_tasks()
		self.update_discrepancies()
		self.set_status()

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

	def validate_reviewer(self):
		if not self.reviewer:
			return
		if self.reviewer == (self.prepared_by or frappe.session.user):
			frappe.throw(_("The reviewer must be someone other than the bookkeeper"), title=_("Reviewer"))
		if REVIEWER_ROLE not in frappe.get_roles(self.reviewer):
			frappe.throw(_("The reviewer must have the {0} role").format(REVIEWER_ROLE), title=_("Reviewer"))

	# ------------------------------------------------------------------ checklist

	def previous_rows(self, doctype):
		if self.is_new():
			return {}
		return {d.name: d for d in frappe.get_all(doctype, filters={"parent": self.name}, fields=["*"])}

	def stamp_tasks(self):
		previous = self.previous_rows("Month End Close Task")
		for task in self.tasks:
			old = previous.get(task.name)
			changed = old is None or old.status != task.status
			if task.status == "Open":
				task.done_by = task.done_on = None
				continue
			if not changed and task.done_by:
				continue
			if not self.flags.from_checks:
				self.validate_task_change(task)
			task.done_by = frappe.session.user
			task.done_on = now_datetime()

	def validate_task_change(self, task):
		"""A person ticks a control point: reviewer rows need the reviewer; overrides need a note."""
		if task.owner_role == REVIEWER:
			self.validate_is_reviewer(
				_("Control point {0} is for the reviewer").format(frappe.bold(task.task))
			)
		if task.check_name and task.status == "Not Applicable" and not task.notes:
			frappe.throw(
				_("Add a note explaining why {0} does not apply").format(frappe.bold(task.task)),
				title=_("Note Needed"),
			)
		if task.check_name and task.status == "Done":
			frappe.throw(
				_(
					"{0} is checked automatically: use Run Checks, or mark it Not Applicable with a note"
				).format(frappe.bold(task.task)),
				title=_("Automatic Check"),
			)

	def validate_is_reviewer(self, message=None):
		user = frappe.session.user
		allowed = REVIEWER_ROLE in frappe.get_roles(user) and user != self.prepared_by
		if self.reviewer:
			allowed = allowed and user == self.reviewer
		if not allowed:
			who = self.reviewer or _("an {0} other than the bookkeeper").format(REVIEWER_ROLE)
			frappe.throw(
				(message or _("This is for the reviewer")) + ". " + _("Only {0} can do this.").format(who),
				frappe.PermissionError,
			)

	@frappe.whitelist()
	def run_checks(self):
		"""Run every automatic check and update its control point. Returns how many need attention."""
		self.check_permission("write")
		failed = self._run_checks()
		self.save_from_checks()
		return failed

	def save_from_checks(self):
		"""Save statuses set by the checks or by a review action, not ticked by a person."""
		self.flags.from_checks = True
		try:
			self.save()
		finally:
			self.flags.from_checks = False

	def _run_checks(self):
		failed = 0
		for task in self.tasks:
			check = CHECKS.get(task.check_name)
			if not check:
				continue
			passed, result = check(self)
			overridden = task.status == "Not Applicable" and task.notes and passed is False
			task.result = result + (" " + _("(overridden: {0})").format(task.notes) if overridden else "")
			if overridden:
				continue
			if passed is None:
				task.status = "Not Applicable"
			elif passed:
				task.status = "Done"
			else:
				task.status = "Open"
				failed += 1
		return failed

	# ------------------------------------------------------------------ review

	@frappe.whitelist()
	def record_review(self, outcome: str, notes: str | None = None):
		"""Step 8: the reviewer records the outcome of the supervisory review."""
		self.check_permission("write")
		self.validate_is_reviewer(_("The supervisory review is for the reviewer"))
		if outcome not in ("No Errors Found", "Errors Found"):
			frappe.throw(_("Choose the review outcome"))
		self._run_checks()
		open_steps = self.open_tasks(BEFORE_REVIEW)
		if open_steps:
			frappe.throw(
				_("Finish steps 1 to 7 before the review. Still open:") + "<br>" + "<br>".join(open_steps),
				title=_("Not Ready for Review"),
			)
		self.review_outcome = outcome
		self.reviewed_by = frappe.session.user
		self.reviewed_on = now_datetime()
		if notes:
			self.review_notes = notes
		self._run_checks()
		self.save_from_checks()

	@frappe.whitelist()
	def approve_corrections(self):
		"""Step 9a: the reviewer approves every corrected discrepancy."""
		self.check_permission("write")
		self.validate_is_reviewer(_("Corrections are approved by the reviewer"))
		corrected = [d for d in self.discrepancies if d.status == "Corrected"]
		if not corrected:
			frappe.throw(_("No corrected entries are waiting for approval"))
		for row in corrected:
			row.status = "Approved"
			row.approved_by = frappe.session.user
			row.approved_on = now_datetime()
		self._run_checks()
		self.flags.approving = True
		try:
			self.save_from_checks()
		finally:
			self.flags.approving = False
		return len(corrected)

	def update_discrepancies(self):
		previous = self.previous_rows("Month End Close Discrepancy")
		for row in self.discrepancies:
			old = previous.get(row.name)
			if not row.reported_by:
				row.reported_by = frappe.session.user
			if old and old.status == "Approved":
				if (row.correcting_entry or None) != (
					old.correcting_entry or None
				) or row.status != "Approved":
					frappe.throw(_("Row {0}: an approved correction cannot be changed").format(row.idx))
				continue
			if (
				row.status == "Approved"
				and not (old and old.status == "Approved")
				and not self.flags.approving
			):
				# Only approve_corrections() sets Approved.
				row.status = "Corrected" if row.correcting_entry else "Open"
			if row.correcting_entry:
				je = frappe.db.get_value(
					"Journal Entry", row.correcting_entry, ["company", "docstatus"], as_dict=True
				)
				if not je or je.company != self.company or je.docstatus != 1:
					frappe.throw(
						_("Row {0}: the correcting entry must be a submitted Journal Entry of {1}").format(
							row.idx, self.company
						)
					)
				if row.status == "Open":
					row.status = "Corrected"
					row.corrected_by = frappe.session.user
			else:
				row.status = "Open"
				row.corrected_by = None

	# ------------------------------------------------------------------ closing entries

	@frappe.whitelist()
	def make_closing_entries(self):
		"""Step 11: post a Period Closing Voucher closing the month's revenue and expense."""
		self.check_permission("write")
		if not self.post_closing_entries:
			frappe.throw(_("Tick 'Post Closing Entries' first"))
		if not self.closing_account:
			frappe.throw(_("Choose the Retained Earnings Account"))
		self._run_checks()
		open_steps = self.open_tasks(BEFORE_CLOSING)
		if open_steps:
			frappe.throw(
				_("Finish steps 1 to 10 before the closing entries. Still open:")
				+ "<br>"
				+ "<br>".join(open_steps),
				title=_("Not Ready to Close"),
			)
		if (
			self.period_closing_voucher
			and frappe.db.get_value("Period Closing Voucher", self.period_closing_voucher, "docstatus") == 1
		):
			frappe.throw(_("Closing entries are already posted: {0}").format(self.period_closing_voucher))

		from erpnext.accounts.doctype.period_closing_voucher.period_closing_voucher import (
			get_previous_closed_period_in_current_year,
		)
		from erpnext.accounts.utils import get_fiscal_year

		fiscal_year, year_start, _year_end = get_fiscal_year(self.to_date, company=self.company)[:3]
		previous_end = get_previous_closed_period_in_current_year(fiscal_year, self.company)
		pcv = frappe.get_doc(
			{
				"doctype": "Period Closing Voucher",
				"company": self.company,
				"fiscal_year": fiscal_year,
				"transaction_date": self.to_date,
				"period_start_date": add_days(previous_end, 1) if previous_end else year_start,
				"period_end_date": self.to_date,
				"closing_account_head": self.closing_account,
				"remarks": _("Month-end closing entries for {0} ({1})").format(self.period_name, self.name),
			}
		)
		pcv.insert()
		pcv.submit()
		self.period_closing_voucher = pcv.name
		self._run_checks()
		self.save_from_checks()
		return pcv.name

	# ------------------------------------------------------------------ sign-off

	def open_tasks(self, steps=None):
		return [
			f"{t.step}. {t.task}"
			for t in self.tasks
			if t.status == "Open" and (steps is None or t.step in steps)
		]

	def set_status(self):
		if self.docstatus == 2:
			self.status = "Cancelled"
		elif self.docstatus == 1:
			self.status = "Closed"
		elif self.review_outcome == "Errors Found" and (
			not self.discrepancies or any(d.status != "Approved" for d in self.discrepancies)
		):
			self.status = "Corrections"
		elif not self.review_outcome:
			self.status = "Ready for Review" if steps_done(self, BEFORE_REVIEW) else "In Progress"
		else:
			self.status = "Ready to Sign Off" if not self.open_tasks() else "Closing"

	def before_submit(self):
		self._run_checks()
		self.flags.from_checks = True
		self.stamp_tasks()
		self.flags.from_checks = False
		if not self.review_outcome:
			frappe.throw(_("The close must be reviewed before it is signed off"), title=_("Review Needed"))
		if self.reviewed_by == self.prepared_by:
			frappe.throw(
				_("The person who prepared the close cannot also review it"), title=_("Review Needed")
			)
		open_tasks = self.open_tasks()
		if open_tasks:
			frappe.throw(
				_("These control points are still open:")
				+ "<br>"
				+ "<br>".join(frappe.bold(t) for t in open_tasks),
				title=_("Checklist Not Complete"),
			)
		self.status = "Closed"

	def on_submit(self):
		if self.lock_books:
			self.lock_period()

	def on_cancel(self):
		self.db_set("status", "Cancelled")
		self.ignore_linked_doctypes = ("Period Closing Voucher", "Accounting Period")
		# Reopening the month undoes both locks. The Accounting Period goes first, since it would
		# block the reversal of the closing entries. ERPNext refuses to cancel closing entries when
		# a later month is closed; that error stops this cancel too, so months reopen latest first.
		if self.accounting_period and frappe.db.exists("Accounting Period", self.accounting_period):
			frappe.db.set_value("Accounting Period", self.accounting_period, "disabled", 1)
		if self.period_closing_voucher:
			pcv = frappe.get_doc("Period Closing Voucher", self.period_closing_voucher)
			if pcv.docstatus == 1:
				pcv.cancel()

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
