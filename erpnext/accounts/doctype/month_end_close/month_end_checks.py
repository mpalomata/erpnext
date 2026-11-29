# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Automatic month-end control checks.

Each check takes the Month End Close and returns (passed, message):
passed is True (control met), False (needs attention) or None (does not apply this month).
"""

import re
from collections import defaultdict

import frappe
from frappe import _
from frappe.query_builder.functions import Sum
from frappe.utils import flt, fmt_money, formatdate

RECORDED_DOCTYPES = (
	"Sales Invoice",
	"Purchase Invoice",
	"Journal Entry",
	"Payment Entry",
	"Investment Transaction",
)
# Entries that need a paper voucher behind them; sales invoices are printed from the system.
SUPPORTED_DOCTYPES = ("Purchase Invoice", "Payment Entry", "Journal Entry", "Investment Transaction")
# Journal entries the system makes itself.
SYSTEM_JOURNAL_TYPES = ("Depreciation Entry", "Exchange Gain Or Loss", "Exchange Rate Revaluation")
SHOW = 5  # how many offending documents a message names


def _names(items):
	items = list(items)
	text = ", ".join(str(i) for i in items[:SHOW])
	return text + (_(" and {0} more").format(len(items) - SHOW) if len(items) > SHOW else "")


def _money(doc, amount):
	currency = frappe.get_cached_value("Company", doc.company, "default_currency")
	return fmt_money(amount, currency=currency)


def _in_month(doc):
	return {"company": doc.company, "posting_date": ("between", (doc.from_date, doc.to_date))}


# ---------------------------------------------------------------------- step 1


def check_schedule_set(doc):
	if not doc.close_due_date:
		return False, _("Set the closing deadline")
	if not doc.reviewer:
		return False, _("Choose the reviewer")
	return True, _("Due {0}; reviewer {1}").format(formatdate(doc.close_due_date), doc.reviewer)


# ---------------------------------------------------------------------- step 2


def check_supporting_documents(doc):
	missing = []
	for doctype in SUPPORTED_DOCTYPES:
		filters = {**_in_month(doc), "docstatus": 1}
		if doctype == "Journal Entry":
			filters["voucher_type"] = ("not in", SYSTEM_JOURNAL_TYPES)
		names = frappe.get_all(doctype, filters=filters, pluck="name")
		if not names:
			continue
		attached = set(
			frappe.get_all(
				"File",
				filters={"attached_to_doctype": doctype, "attached_to_name": ("in", names)},
				pluck="attached_to_name",
			)
		)
		missing += [n for n in names if n not in attached]
	if missing:
		return False, _("No attachment on {0} vouchers: {1}").format(len(missing), _names(missing))
	return True, _("Every voucher has an attachment")


# ---------------------------------------------------------------------- step 3


def check_draft_documents(doc):
	found = []
	for doctype in RECORDED_DOCTYPES:
		count = frappe.db.count(doctype, {**_in_month(doc), "docstatus": 0})
		if count:
			found.append(f"{count} {_(doctype)}")
	if found:
		return False, _("Drafts still open: {0}").format(", ".join(found))
	return True, _("No drafts")


SEQUENCE = re.compile(r"^(?P<prefix>.*\D)(?P<number>\d+)$")
AMENDMENT = re.compile(r"-\d+$")


def check_voucher_sequence(doc):
	"""Gaps in each naming series within the month. Cancelled documents keep their number;
	a gap means a document was deleted. An amendment ("...-00012-1") counts as its original."""
	gaps = []
	for doctype in RECORDED_DOCTYPES:
		numbers = defaultdict(set)
		for row in frappe.get_all(doctype, filters=_in_month(doc), fields=["name", "amended_from"]):
			name = AMENDMENT.sub("", row.name) if row.amended_from else row.name
			match = SEQUENCE.match(name)
			if match:
				numbers[(match["prefix"], len(match["number"]))].add(int(match["number"]))
		for (prefix, width), found in numbers.items():
			missing = sorted(set(range(min(found), max(found) + 1)) - found)
			gaps += [f"{prefix}{str(n).zfill(width)}" for n in missing]
	if gaps:
		return False, _("Missing voucher numbers: {0}").format(_names(gaps))
	return True, _("No gaps")


def check_voucher_balance(doc):
	gle = frappe.qb.DocType("GL Entry")
	rows = (
		frappe.qb.from_(gle)
		.select(gle.voucher_no, Sum(gle.debit).as_("debit"), Sum(gle.credit).as_("credit"))
		.where(
			(gle.company == doc.company)
			& (gle.is_cancelled == 0)
			& (gle.posting_date[doc.from_date : doc.to_date])
		)
		.groupby(gle.voucher_type, gle.voucher_no)
	).run(as_dict=True)
	off = [r.voucher_no for r in rows if flt(r.debit, 2) != flt(r.credit, 2)]
	if off:
		return False, _("Debits and credits differ on: {0}").format(_names(off))
	return True, _("{0} vouchers balance").format(len(rows))


# ---------------------------------------------------------------------- step 4


def check_posting_references(doc):
	gle = frappe.qb.DocType("GL Entry")
	rows = (
		frappe.qb.from_(gle)
		.select(gle.voucher_type, gle.voucher_no)
		.distinct()
		.where(
			(gle.company == doc.company)
			& (gle.is_cancelled == 0)
			& (gle.posting_date[doc.from_date : doc.to_date])
		)
	).run(as_dict=True)
	by_type = defaultdict(list)
	for r in rows:
		by_type[r.voucher_type].append(r.voucher_no)
	orphans = []
	for voucher_type, names in by_type.items():
		if not voucher_type or not frappe.db.exists("DocType", voucher_type):
			orphans += names
			continue
		submitted = set(
			frappe.get_all(voucher_type, filters={"name": ("in", names), "docstatus": 1}, pluck="name")
		)
		orphans += [n for n in names if n not in submitted]
	if orphans:
		return False, _("Ledger lines without a submitted voucher: {0}").format(_names(orphans))
	return True, _("{0} vouchers posted").format(len(rows))


# ---------------------------------------------------------------------- steps 5, 7, 11


def trial_balance_totals(doc):
	gle = frappe.qb.DocType("GL Entry")
	row = (
		frappe.qb.from_(gle)
		.select(Sum(gle.debit).as_("debit"), Sum(gle.credit).as_("credit"))
		.where((gle.company == doc.company) & (gle.is_cancelled == 0) & (gle.posting_date <= doc.to_date))
	).run(as_dict=True)[0]
	return flt(row.debit, 2), flt(row.credit, 2)


def _trial_balance(doc, label):
	debit, credit = trial_balance_totals(doc)
	if debit != credit:
		return False, _("{0}: debits {1}, credits {2}").format(label, _money(doc, debit), _money(doc, credit))
	return True, _("{0}: debits = credits = {1}").format(label, _money(doc, debit))


def check_tb_unadjusted(doc):
	passed, message = _trial_balance(doc, _("Unadjusted"))
	if not doc.unadjusted_tb_debit or not steps_done(doc, ("6",)):
		doc.unadjusted_tb_debit = trial_balance_totals(doc)[0]
	return passed, message


def check_tb_adjusted(doc):
	passed, message = _trial_balance(doc, _("Adjusted"))
	doc.adjusted_tb_debit = trial_balance_totals(doc)[0]
	return passed, message


def check_tb_post_closing(doc):
	if not doc.post_closing_entries:
		return None, _("Closing entries are not posted this month")
	if not closing_entries_done(doc):
		return False, _("Post the closing entries first")
	return _trial_balance(doc, _("Post-closing"))


# ---------------------------------------------------------------------- step 6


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


def check_subledger_reconciliation(doc):
	"""Each receivable/payable account's ledger balance against the sum of its party balances."""
	accounts = frappe.get_all(
		"Account",
		filters={"company": doc.company, "is_group": 0, "account_type": ("in", ("Receivable", "Payable"))},
		pluck="name",
	)
	if not accounts:
		return None, _("No receivable or payable accounts")
	gle = frappe.qb.DocType("GL Entry")
	ledger = dict(
		(
			frappe.qb.from_(gle)
			.select(gle.account, Sum(gle.debit_in_account_currency) - Sum(gle.credit_in_account_currency))
			.where(
				(gle.company == doc.company)
				& (gle.account.isin(accounts))
				& (gle.is_cancelled == 0)
				& (gle.posting_date <= doc.to_date)
			)
			.groupby(gle.account)
		).run()
	)
	ple = frappe.qb.DocType("Payment Ledger Entry")
	parties = dict(
		(
			frappe.qb.from_(ple)
			.select(ple.account, Sum(ple.amount_in_account_currency))
			.where(
				(ple.company == doc.company)
				& (ple.account.isin(accounts))
				& (ple.delinked == 0)
				& (ple.posting_date <= doc.to_date)
			)
			.groupby(ple.account)
		).run()
	)
	off = [
		f"{a} ({_money(doc, flt(ledger.get(a)))} vs {_money(doc, flt(parties.get(a)))})"
		for a in accounts
		if flt(ledger.get(a), 2) != flt(parties.get(a), 2)
	]
	if off:
		return False, _("Control account and party balances differ: {0}").format(_names(off))
	return True, _("{0} control accounts agree").format(len(accounts))


def check_investment_prices(doc):
	from erpnext.accounts.doctype.investment_transaction.investment_transaction import get_holdings

	holdings = get_holdings(doc.company, doc.to_date)
	if not holdings:
		return None, _("No investments held")
	missing = [
		security
		for security in holdings
		if not frappe.db.exists(
			"Investment Price",
			{"security": security, "price_date": ("between", (doc.from_date, doc.to_date))},
		)
	]
	if missing:
		return False, _("No price this month for: {0}").format(_names(missing))
	return True, _("Prices recorded for {0} securities").format(len(holdings))


def check_depreciation(doc):
	ads = frappe.qb.DocType("Asset Depreciation Schedule")
	row = frappe.qb.DocType("Depreciation Schedule")
	asset = frappe.qb.DocType("Asset")
	due = (
		frappe.qb.from_(row)
		.join(ads)
		.on(ads.name == row.parent)
		.join(asset)
		.on(asset.name == ads.asset)
		.select(ads.asset)
		.distinct()
		.where(
			(row.parenttype == "Asset Depreciation Schedule")
			& (ads.docstatus == 1)
			& (ads.status == "Active")
			& (asset.docstatus == 1)
			& (asset.company == doc.company)
			& (row.schedule_date <= doc.to_date)
			& (row.journal_entry.isnull() | (row.journal_entry == ""))
		)
	).run(pluck=True)
	if due:
		return False, _("Depreciation due but not posted for: {0}").format(_names(due))
	return True, _("All depreciation due is posted")


# ---------------------------------------------------------------------- steps 8, 9, 9a


def check_review_recorded(doc):
	if not doc.review_outcome:
		return False, _("Waiting for the supervisor's review")
	return True, _("{0} by {1}").format(_(doc.review_outcome), doc.reviewed_by)


def check_discrepancy_log(doc):
	if not doc.review_outcome:
		return False, _("Waiting for the supervisor's review")
	if doc.review_outcome == "No Errors Found":
		return True, _("No errors found")
	if not doc.discrepancies:
		return False, _("Errors were found: list each one in the Discrepancy Log")
	return True, _("{0} errors logged").format(len(doc.discrepancies))


def check_corrections_approved(doc):
	if doc.review_outcome == "No Errors Found":
		return None, _("No errors to correct")
	if not doc.review_outcome:
		return False, _("Waiting for the supervisor's review")
	open_rows = [d for d in doc.discrepancies if d.status != "Approved"]
	if open_rows or not doc.discrepancies:
		return False, _("{0} of {1} corrections still to post or approve").format(
			len(open_rows), len(doc.discrepancies)
		)
	return True, _("All {0} corrections approved").format(len(doc.discrepancies))


# ---------------------------------------------------------------------- step 10


def root_type_balances(doc, from_date=None):
	"""{root_type: debit - credit} up to the month end (from `from_date` if given)."""
	gle = frappe.qb.DocType("GL Entry")
	acc = frappe.qb.DocType("Account")
	query = (
		frappe.qb.from_(gle)
		.join(acc)
		.on(acc.name == gle.account)
		.select(acc.root_type, Sum(gle.debit) - Sum(gle.credit))
		.where((gle.company == doc.company) & (gle.is_cancelled == 0) & (gle.posting_date <= doc.to_date))
		.groupby(acc.root_type)
	)
	if from_date:
		query = query.where(gle.posting_date >= from_date)
	return {root: flt(balance, 2) for root, balance in query.run()}


def check_fs_cross_tie(doc):
	b = root_type_balances(doc)
	assets = b.get("Asset", 0)
	liabilities = -b.get("Liability", 0)
	equity = -b.get("Equity", 0)
	profit = -(b.get("Income", 0) + b.get("Expense", 0))
	difference = flt(assets - liabilities - equity - profit, 2)
	figures = _("assets {0}; liabilities {1}; equity {2}; profit not yet closed {3}").format(
		_money(doc, assets), _money(doc, liabilities), _money(doc, equity), _money(doc, profit)
	)
	if difference:
		return False, _("Balance Sheet is out by {0}: {1}").format(_money(doc, difference), figures)
	return True, _("Balances: {0}").format(figures)


# ---------------------------------------------------------------------- steps 11, 12


def closing_entries_done(doc):
	if not doc.period_closing_voucher:
		return False
	status, docstatus = frappe.db.get_value(
		"Period Closing Voucher", doc.period_closing_voucher, ["gle_processing_status", "docstatus"]
	) or (None, None)
	return docstatus == 1 and status == "Completed"


def check_nominal_zeroed(doc):
	if not doc.post_closing_entries:
		return None, _("Closing entries are not posted this month")
	if not doc.period_closing_voucher:
		return False, _("Post the closing entries")
	if not closing_entries_done(doc):
		status = frappe.db.get_value(
			"Period Closing Voucher", doc.period_closing_voucher, "gle_processing_status"
		)
		return False, _("Closing entries {0} are {1}").format(
			doc.period_closing_voucher, _(status or "not posted")
		)
	from erpnext.accounts.utils import get_fiscal_year

	year_start = get_fiscal_year(doc.to_date, company=doc.company)[1]
	b = root_type_balances(doc, from_date=year_start)
	left = flt(b.get("Income", 0) + b.get("Expense", 0), 2)
	if left:
		return False, _("Income and expense accounts still net to {0}").format(_money(doc, left))
	return True, _("Revenue and expense closed to {0}").format(doc.closing_account)


def check_period_secured(doc):
	if not doc.lock_books:
		return False, _("'Lock the Month' is off: tick it, or mark this Not Applicable with a reason")
	if doc.accounting_period:
		return True, _("Locked by {0}").format(doc.accounting_period)
	return True, _("Locked at sign-off")


def steps_done(doc, steps):
	return all(t.status != "Open" for t in doc.tasks if t.step in steps)


CHECKS = {
	"schedule_set": check_schedule_set,
	"supporting_documents": check_supporting_documents,
	"draft_documents": check_draft_documents,
	"voucher_sequence": check_voucher_sequence,
	"voucher_balance": check_voucher_balance,
	"posting_references": check_posting_references,
	"tb_unadjusted": check_tb_unadjusted,
	"bank_reconciliation": check_bank_reconciliation,
	"subledger_reconciliation": check_subledger_reconciliation,
	"investment_prices": check_investment_prices,
	"depreciation": check_depreciation,
	"tb_adjusted": check_tb_adjusted,
	"review_recorded": check_review_recorded,
	"discrepancy_log": check_discrepancy_log,
	"corrections_approved": check_corrections_approved,
	"fs_cross_tie": check_fs_cross_tie,
	"nominal_zeroed": check_nominal_zeroed,
	"tb_post_closing": check_tb_post_closing,
	"period_secured": check_period_secured,
}
