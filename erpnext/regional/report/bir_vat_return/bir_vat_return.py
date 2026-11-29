# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Figures for the quarterly VAT return (BIR 2550Q).

Sales and purchases come from submitted invoice lines, split by each line's VAT Type and
Purchase Category. Output and input VAT come from the ledger balances of the VAT accounts in
Philippines Tax Settings, so VAT posted by journal entries is included.
"""

import frappe
from frappe import _
from frappe.query_builder.functions import Coalesce, Sum
from frappe.utils import flt

from erpnext.regional.doctype.philippines_tax_settings.philippines_tax_settings import get_tax_settings
from erpnext.regional.philippines.utils import get_period, validate_ph_company


def execute(filters=None):
	filters = frappe._dict(filters or {})
	validate_ph_company(filters)
	from_date, to_date = get_period(filters)
	settings = get_tax_settings(filters.company)
	currency = frappe.get_cached_value("Company", filters.company, "default_currency")

	sales = get_invoice_totals("Sales Invoice", filters.company, from_date, to_date)
	purchases = get_invoice_totals("Purchase Invoice", filters.company, from_date, to_date)
	output_vat = get_vat_balance(
		[d.account for d in settings.output_vat_accounts], filters.company, from_date, to_date, "credit"
	)
	input_vat = get_vat_balance(
		[d.account for d in settings.input_vat_accounts], filters.company, from_date, to_date, "debit"
	)

	def amount(totals, vat_type, category=None):
		return flt(
			sum(v for (t, c), v in totals.items() if t == vat_type and (category is None or c == category)), 2
		)

	vatable_sales = amount(sales, "VATable")
	zero_rated_sales = amount(sales, "Zero-Rated")
	exempt_sales = amount(sales, "Exempt")
	vatable_purchases = {
		category: amount(purchases, "VATable", category)
		for category in ("Capital Goods", "Goods", "Services", "Importation of Goods")
	}
	non_vat_purchases = amount(purchases, "Zero-Rated") + amount(purchases, "Exempt")

	data = [
		heading(_("Sales")),
		row("vatable_sales", _("VATable sales"), vatable_sales, output_vat),
		row("zero_rated_sales", _("Zero-rated sales"), zero_rated_sales),
		row("exempt_sales", _("Exempt sales"), exempt_sales),
		row(
			"total_sales",
			_("Total sales and output tax"),
			vatable_sales + zero_rated_sales + exempt_sales,
			output_vat,
			bold=1,
		),
		heading(_("Purchases")),
		row("capital_goods", _("Purchases of capital goods"), vatable_purchases["Capital Goods"]),
		row("goods", _("Domestic purchases of goods other than capital goods"), vatable_purchases["Goods"]),
		row("importation", _("Importation of goods"), vatable_purchases["Importation of Goods"]),
		row("services", _("Domestic purchases of services"), vatable_purchases["Services"]),
		row(
			"non_vat_purchases", _("Purchases not subject to VAT (zero-rated and exempt)"), non_vat_purchases
		),
		row(
			"total_purchases",
			_("Total purchases and input tax"),
			sum(vatable_purchases.values()) + non_vat_purchases,
			input_vat,
			bold=1,
		),
		heading(_("VAT Due")),
		row("output_vat", _("Output tax"), None, output_vat),
		row("input_vat", _("Less: allowable input tax"), None, input_vat),
		row(
			"net_vat",
			_("Net VAT payable (excess input tax if negative)"),
			None,
			flt(output_vat - input_vat, 2),
			bold=1,
		),
	]
	for d in data:
		d["currency"] = currency
	return get_columns(), data


def heading(label):
	return {"key": "", "description": label, "amount": None, "vat": None, "bold": 1, "indent": 0}


def row(key, label, amount=None, vat=None, bold=0):
	return {"key": key, "description": label, "amount": amount, "vat": vat, "bold": bold, "indent": 1}


def get_columns():
	return [
		{"fieldname": "description", "label": _("Description"), "fieldtype": "Data", "width": 420},
		{
			"fieldname": "amount",
			"label": _("Amount"),
			"fieldtype": "Currency",
			"options": "currency",
			"width": 180,
		},
		{"fieldname": "vat", "label": _("VAT"), "fieldtype": "Currency", "options": "currency", "width": 160},
		{"fieldname": "key", "label": _("Key"), "fieldtype": "Data", "hidden": 1},
	]


def get_invoice_totals(doctype, company, from_date, to_date):
	"""{(vat_type, purchase_category): base net amount} over submitted invoices, returns included."""
	parent = frappe.qb.DocType(doctype)
	item = frappe.qb.DocType(f"{doctype} Item")
	vat_type = Coalesce(item.ph_vat_type, "VATable")
	category = Coalesce(item.ph_purchase_category, "Goods") if doctype == "Purchase Invoice" else None
	select = [vat_type.as_("vat_type"), Sum(item.base_net_amount).as_("amount")]
	group = [vat_type]
	if category is not None:
		select.append(category.as_("category"))
		group.append(category)
	rows = (
		frappe.qb.from_(item)
		.join(parent)
		.on(parent.name == item.parent)
		.select(*select)
		.where(
			(parent.company == company) & (parent.docstatus == 1) & (parent.posting_date[from_date:to_date])
		)
		.groupby(*group)
	).run(as_dict=True)
	return {(r.vat_type or "VATable", r.get("category")): flt(r.amount) for r in rows}


def get_vat_balance(accounts, company, from_date, to_date, side):
	if not accounts:
		return 0
	gle = frappe.qb.DocType("GL Entry")
	totals = (
		frappe.qb.from_(gle)
		.select(Sum(gle.debit).as_("debit"), Sum(gle.credit).as_("credit"))
		.where(
			(gle.company == company)
			& (gle.account.isin(accounts))
			& (gle.is_cancelled == 0)
			& (gle.posting_date[from_date:to_date])
		)
	).run(as_dict=True)[0]
	debit, credit = flt(totals.debit), flt(totals.credit)
	return flt(credit - debit if side == "credit" else debit - credit, 2)
