# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""The books of accounts the BIR requires, for any period, ready to export or print.

- General Ledger: every account's opening balance, entries and running balance.
- Sales Journal / Purchase Journal: one line per submitted invoice, split by VAT type.
- Cash Receipts / Cash Disbursements Journal: every voucher that moves cash or bank accounts in
  or out, with all of its ledger lines.
- General Journal: every other voucher (no cash movement, not a sales or purchase invoice).
"""

from collections import OrderedDict, defaultdict

import frappe
from frappe import _
from frappe.query_builder.functions import Coalesce, Sum
from frappe.utils import flt

from erpnext.regional.doctype.philippines_tax_settings.philippines_tax_settings import get_tax_settings
from erpnext.regional.philippines.utils import format_tin, get_party_details, get_period, validate_ph_company

BOOKS = (
	"General Journal",
	"General Ledger",
	"Sales Journal",
	"Purchase Journal",
	"Cash Receipts Journal",
	"Cash Disbursements Journal",
)
INVOICE_DOCTYPES = ("Sales Invoice", "Purchase Invoice")
CUR = {"fieldtype": "Currency", "options": "currency", "width": 130}


def execute(filters=None):
	filters = frappe._dict(filters or {})
	validate_ph_company(filters)
	if filters.get("book") not in BOOKS:
		frappe.throw(_("Choose a book"))
	from_date, to_date = get_period(filters)
	currency = frappe.get_cached_value("Company", filters.company, "default_currency")

	if filters.book == "General Ledger":
		columns, data = general_ledger(filters.company, from_date, to_date)
	elif filters.book in ("Sales Journal", "Purchase Journal"):
		doctype = "Sales Invoice" if filters.book == "Sales Journal" else "Purchase Invoice"
		columns, data = invoice_journal(doctype, filters.company, from_date, to_date)
	else:
		columns, data = voucher_journal(filters.book, filters.company, from_date, to_date)

	for row in data:
		row["currency"] = currency
	return columns, data


# ---------------------------------------------------------------------- GL based books


def get_gl_entries(company, from_date, to_date):
	gle = frappe.qb.DocType("GL Entry")
	return (
		frappe.qb.from_(gle)
		.select(
			gle.posting_date,
			gle.voucher_type,
			gle.voucher_no,
			gle.account,
			gle.party_type,
			gle.party,
			gle.debit,
			gle.credit,
			gle.remarks,
		)
		.where((gle.company == company) & (gle.is_cancelled == 0) & (gle.posting_date[from_date:to_date]))
		.orderby(gle.posting_date)
		.orderby(gle.voucher_no)
		.orderby(gle.creation)
	).run(as_dict=True)


def get_cash_accounts(company):
	return set(
		frappe.get_all(
			"Account",
			filters={"company": company, "account_type": ("in", ("Bank", "Cash")), "is_group": 0},
			pluck="name",
		)
	)


def classify_vouchers(entries, cash_accounts):
	"""{(voucher_type, voucher_no): book} for the three voucher-based journals."""
	net_cash = defaultdict(float)
	for e in entries:
		key = (e.voucher_type, e.voucher_no)
		net_cash.setdefault(key, 0.0)
		if e.account in cash_accounts:
			net_cash[key] += flt(e.debit) - flt(e.credit)

	books = {}
	for key, movement in net_cash.items():
		movement = flt(movement, 2)
		if movement > 0:
			books[key] = "Cash Receipts Journal"
		elif movement < 0:
			books[key] = "Cash Disbursements Journal"
		elif key[0] not in INVOICE_DOCTYPES:
			books[key] = "General Journal"
	return books


def voucher_journal(book, company, from_date, to_date):
	entries = get_gl_entries(company, from_date, to_date)
	books = classify_vouchers(entries, get_cash_accounts(company))
	data = []
	total_debit = total_credit = 0
	for e in entries:
		if books.get((e.voucher_type, e.voucher_no)) != book:
			continue
		data.append(
			{
				"posting_date": e.posting_date,
				"voucher_type": e.voucher_type,
				"voucher_no": e.voucher_no,
				"party": e.party,
				"account": e.account,
				"debit": flt(e.debit),
				"credit": flt(e.credit),
				"remarks": e.remarks,
			}
		)
		total_debit += flt(e.debit)
		total_credit += flt(e.credit)
	if data:
		data.append({"account": _("Total"), "debit": total_debit, "credit": total_credit, "bold": 1})
	columns = [
		{"fieldname": "posting_date", "label": _("Date"), "fieldtype": "Date", "width": 100},
		{"fieldname": "voucher_type", "label": _("Voucher Type"), "fieldtype": "Data", "width": 130},
		{
			"fieldname": "voucher_no",
			"label": _("Reference"),
			"fieldtype": "Dynamic Link",
			"options": "voucher_type",
			"width": 170,
		},
		{"fieldname": "party", "label": _("Payee / Payor"), "fieldtype": "Data", "width": 160},
		{"fieldname": "account", "label": _("Account"), "fieldtype": "Data", "width": 220},
		{"fieldname": "debit", "label": _("Debit"), **CUR},
		{"fieldname": "credit", "label": _("Credit"), **CUR},
		{"fieldname": "remarks", "label": _("Particulars"), "fieldtype": "Data", "width": 240},
	]
	return columns, data


def general_ledger(company, from_date, to_date):
	gle = frappe.qb.DocType("GL Entry")
	opening = dict(
		(
			frappe.qb.from_(gle)
			.select(gle.account, Sum(gle.debit) - Sum(gle.credit))
			.where((gle.company == company) & (gle.is_cancelled == 0) & (gle.posting_date < from_date))
			.groupby(gle.account)
		).run()
	)
	by_account = OrderedDict()
	for e in get_gl_entries(company, from_date, to_date):
		by_account.setdefault(e.account, []).append(e)
	accounts = sorted(set(by_account) | {a for a, bal in opening.items() if flt(bal, 2)})

	data = []
	for account in accounts:
		balance = flt(opening.get(account))
		data.append({"account": account, "remarks": _("Opening balance"), "balance": balance, "bold": 1})
		debit = credit = 0
		for e in by_account.get(account, []):
			balance += flt(e.debit) - flt(e.credit)
			debit += flt(e.debit)
			credit += flt(e.credit)
			data.append(
				{
					"posting_date": e.posting_date,
					"voucher_type": e.voucher_type,
					"voucher_no": e.voucher_no,
					"account": account,
					"party": e.party,
					"debit": flt(e.debit),
					"credit": flt(e.credit),
					"balance": balance,
					"remarks": e.remarks,
				}
			)
		data.append(
			{
				"account": account,
				"remarks": _("Closing balance"),
				"debit": debit,
				"credit": credit,
				"balance": balance,
				"bold": 1,
			}
		)
	columns = [
		{
			"fieldname": "account",
			"label": _("Account"),
			"fieldtype": "Link",
			"options": "Account",
			"width": 220,
		},
		{"fieldname": "posting_date", "label": _("Date"), "fieldtype": "Date", "width": 100},
		{"fieldname": "voucher_type", "label": _("Voucher Type"), "fieldtype": "Data", "width": 130},
		{
			"fieldname": "voucher_no",
			"label": _("Reference"),
			"fieldtype": "Dynamic Link",
			"options": "voucher_type",
			"width": 170,
		},
		{"fieldname": "party", "label": _("Party"), "fieldtype": "Data", "width": 140},
		{"fieldname": "debit", "label": _("Debit"), **CUR},
		{"fieldname": "credit", "label": _("Credit"), **CUR},
		{"fieldname": "balance", "label": _("Balance"), **CUR},
		{"fieldname": "remarks", "label": _("Particulars"), "fieldtype": "Data", "width": 220},
	]
	return columns, data


# ---------------------------------------------------------------------- invoice books


def invoice_journal(doctype, company, from_date, to_date):
	settings = get_tax_settings(company)
	is_sales = doctype == "Sales Invoice"
	vat_accounts = [
		d.account for d in (settings.output_vat_accounts if is_sales else settings.input_vat_accounts)
	]
	party_field = "customer" if is_sales else "supplier"
	party_doctype = "Customer" if is_sales else "Supplier"

	invoices = frappe.get_all(
		doctype,
		filters={"company": company, "docstatus": 1, "posting_date": ("between", (from_date, to_date))},
		fields=["name", "posting_date", party_field, "base_net_total", "base_grand_total", "is_return"]
		+ ([] if is_sales else ["bill_no"]),
		order_by="posting_date asc, name asc",
	)
	names = [d.name for d in invoices]
	split = get_vat_type_split(doctype, names)
	vat = get_tax_amounts(doctype, names, vat_accounts, "credit" if is_sales else "debit")
	ewt = {}
	if not is_sales and settings.ewt_payable_account:
		ewt = get_tax_amounts(doctype, names, [settings.ewt_payable_account], "credit")
	parties = get_party_details(party_doctype, {d.get(party_field) for d in invoices})

	data = []
	totals = defaultdict(float)
	for inv in invoices:
		party = parties.get(inv.get(party_field)) or frappe._dict(party_name=inv.get(party_field))
		row = {
			"posting_date": inv.posting_date,
			"invoice": inv.name,
			"bill_no": inv.get("bill_no"),
			"party": inv.get(party_field),
			"party_name": party.party_name,
			"tin": format_tin(party.tax_id, party.ph_tin_branch_code),
			"vatable": split.get((inv.name, "VATable"), 0),
			"zero_rated": split.get((inv.name, "Zero-Rated"), 0),
			"exempt": split.get((inv.name, "Exempt"), 0),
			"vat": vat.get(inv.name, 0),
			"ewt": ewt.get(inv.name, 0),
			"grand_total": flt(inv.base_grand_total),
		}
		for key in ("vatable", "zero_rated", "exempt", "vat", "ewt", "grand_total"):
			totals[key] += flt(row[key])
		data.append(row)
	if data:
		data.append({"party_name": _("Total"), "bold": 1, **totals})

	columns = [
		{"fieldname": "posting_date", "label": _("Date"), "fieldtype": "Date", "width": 100},
		{
			"fieldname": "invoice",
			"label": _("Invoice"),
			"fieldtype": "Link",
			"options": doctype,
			"width": 160,
		},
	]
	if not is_sales:
		columns.append(
			{"fieldname": "bill_no", "label": _("Supplier Invoice No"), "fieldtype": "Data", "width": 130}
		)
	columns += [
		{"fieldname": "tin", "label": _("TIN"), "fieldtype": "Data", "width": 150},
		{
			"fieldname": "party_name",
			"label": _("Customer") if is_sales else _("Supplier"),
			"fieldtype": "Data",
			"width": 200,
		},
		{"fieldname": "vatable", "label": _("VATable"), **CUR},
		{"fieldname": "zero_rated", "label": _("Zero-Rated"), **CUR},
		{"fieldname": "exempt", "label": _("Exempt"), **CUR},
		{"fieldname": "vat", "label": _("Output VAT") if is_sales else _("Input VAT"), **CUR},
	]
	if not is_sales:
		columns.append({"fieldname": "ewt", "label": _("EWT Withheld"), **CUR})
	columns.append({"fieldname": "grand_total", "label": _("Invoice Total"), **CUR})
	return columns, data


def get_vat_type_split(doctype, names):
	if not names:
		return {}
	item = frappe.qb.DocType(f"{doctype} Item")
	vat_type = Coalesce(item.ph_vat_type, "VATable")
	rows = (
		frappe.qb.from_(item)
		.select(item.parent, vat_type.as_("vat_type"), Sum(item.base_net_amount).as_("amount"))
		.where((item.parenttype == doctype) & (item.parent.isin(names)))
		.groupby(item.parent, vat_type)
	).run(as_dict=True)
	return {(r.parent, r.vat_type): flt(r.amount) for r in rows}


def get_tax_amounts(doctype, names, accounts, side):
	"""{invoice: net movement on the accounts}; `side` is the account's normal side (returns go negative)."""
	if not names or not accounts:
		return {}
	gle = frappe.qb.DocType("GL Entry")
	rows = (
		frappe.qb.from_(gle)
		.select(gle.voucher_no, Sum(gle.debit).as_("debit"), Sum(gle.credit).as_("credit"))
		.where(
			(gle.voucher_type == doctype)
			& (gle.voucher_no.isin(names))
			& (gle.account.isin(accounts))
			& (gle.is_cancelled == 0)
		)
		.groupby(gle.voucher_no)
	).run(as_dict=True)
	if side == "credit":
		return {r.voucher_no: flt(r.credit) - flt(r.debit) for r in rows}
	return {r.voucher_no: flt(r.debit) - flt(r.credit) for r in rows}
