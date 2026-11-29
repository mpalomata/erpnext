# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""BIR Form 2307 (Certificate of Creditable Tax Withheld at Source) for one supplier and quarter.

The screen shows the figures; Print gives a certificate laid out like Part II of the form, to
copy onto the official form or attach to it. It is not the BIR's own form.
"""

from collections import OrderedDict

import frappe
from frappe import _
from frappe.utils import flt

from erpnext.regional.philippines.utils import (
	format_tin,
	get_party_details,
	get_period,
	get_withholding_rows,
	month_in_quarter,
	validate_ph_company,
)


def execute(filters=None):
	filters = frappe._dict(filters or {})
	validate_ph_company(filters)
	if not filters.get("supplier"):
		frappe.throw(_("Choose a supplier"))
	from_date, to_date = get_period(filters)
	currency = frappe.get_cached_value("Company", filters.company, "default_currency")
	header = get_header(filters.company, filters.supplier, from_date, to_date)

	grouped = OrderedDict()
	for entry in get_withholding_rows(filters.company, from_date, to_date, filters.supplier):
		key = (entry.atc or "", flt(entry.tax_rate))
		row = grouped.setdefault(
			key,
			{
				"atc": entry.atc or _("(no ATC)"),
				"category": entry.category,
				"tax_rate": flt(entry.tax_rate),
				"month_1": 0,
				"month_2": 0,
				"month_3": 0,
				"taxable_amount": 0,
				"withholding_amount": 0,
				"currency": currency,
			},
		)
		month = month_in_quarter(entry.withholding_date, from_date)
		if month in (1, 2, 3):
			row[f"month_{month}"] += flt(entry.taxable_amount)
		row["taxable_amount"] += flt(entry.taxable_amount)
		row["withholding_amount"] += flt(entry.withholding_amount)

	data = list(grouped.values())
	for row in data:
		row.update(header)
	return get_columns(from_date), data


def get_header(company, supplier, from_date, to_date):
	"""Payee and payor details; copied onto every row so the print template can read them."""
	supplier_details = get_party_details("Supplier", [supplier]).get(supplier) or frappe._dict()
	company_details = frappe.get_cached_value(
		"Company", company, ["company_name", "tax_id", "ph_tin_branch_code"], as_dict=1
	)
	return {
		"period_from": frappe.format(from_date, "Date"),
		"period_to": frappe.format(to_date, "Date"),
		"payee_tin": format_tin(supplier_details.tax_id, supplier_details.ph_tin_branch_code),
		"payee_name": supplier_details.party_name or supplier,
		"payee_address": get_address("Supplier", supplier),
		"payor_tin": format_tin(company_details.tax_id, company_details.ph_tin_branch_code),
		"payor_name": company_details.company_name,
		"payor_address": get_address("Company", company),
	}


def get_address(link_doctype, link_name):
	from frappe.contacts.doctype.address.address import get_default_address

	name = get_default_address(link_doctype, link_name)
	if not name:
		return ""
	address = frappe.get_cached_doc("Address", name)
	parts = [address.address_line1, address.address_line2, address.city, address.state, address.pincode]
	return ", ".join(p for p in parts if p)


def get_columns(quarter_start):
	from frappe.utils import add_months, formatdate

	def month_label(i):
		return formatdate(add_months(quarter_start, i), "MMM")

	cur = {"fieldtype": "Currency", "options": "currency", "width": 130}
	return [
		{
			"fieldname": "category",
			"label": _("Income Payment"),
			"fieldtype": "Link",
			"options": "Tax Withholding Category",
			"width": 260,
		},
		{"fieldname": "atc", "label": _("ATC"), "fieldtype": "Data", "width": 80},
		{"fieldname": "month_1", "label": month_label(0), **cur},
		{"fieldname": "month_2", "label": month_label(1), **cur},
		{"fieldname": "month_3", "label": month_label(2), **cur},
		{"fieldname": "taxable_amount", "label": _("Total"), **cur},
		{"fieldname": "withholding_amount", "label": _("Tax Withheld for the Quarter"), **cur},
	]
