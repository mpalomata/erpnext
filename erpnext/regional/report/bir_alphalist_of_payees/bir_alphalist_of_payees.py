# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Quarterly Alphalist of Payees (QAP): every supplier withheld from in the quarter, by ATC.
Attach to BIR 1601-EQ. Export to Excel for the BIR validation module."""

from collections import OrderedDict

import frappe
from frappe import _
from frappe.utils import flt

from erpnext.regional.philippines.utils import (
	format_tin,
	get_party_details,
	get_period,
	get_withholding_rows,
	validate_ph_company,
)


def execute(filters=None):
	filters = frappe._dict(filters or {})
	validate_ph_company(filters)
	from_date, to_date = get_period(filters)
	currency = frappe.get_cached_value("Company", filters.company, "default_currency")

	entries = get_withholding_rows(filters.company, from_date, to_date, filters.get("supplier"))
	suppliers = get_party_details("Supplier", {e.supplier for e in entries})

	grouped = OrderedDict()
	for entry in entries:
		key = (entry.supplier, entry.atc or "", flt(entry.tax_rate))
		supplier = suppliers.get(entry.supplier) or frappe._dict(party_name=entry.supplier)
		row = grouped.setdefault(
			key,
			{
				"tin": format_tin(supplier.tax_id, supplier.ph_tin_branch_code),
				"supplier": entry.supplier,
				"registered_name": supplier.party_name,
				"atc": entry.atc or _("(no ATC)"),
				"category": entry.category,
				"tax_rate": flt(entry.tax_rate),
				"taxable_amount": 0,
				"withholding_amount": 0,
				"currency": currency,
			},
		)
		row["taxable_amount"] += flt(entry.taxable_amount)
		row["withholding_amount"] += flt(entry.withholding_amount)

	data = sorted(grouped.values(), key=lambda r: ((r["registered_name"] or "").lower(), r["atc"]))
	for i, row in enumerate(data, start=1):
		row["seq"] = i
	return get_columns(), data


def get_columns():
	cur = {"fieldtype": "Currency", "options": "currency", "width": 140}
	return [
		{"fieldname": "seq", "label": _("Seq No"), "fieldtype": "Int", "width": 70},
		{"fieldname": "tin", "label": _("TIN"), "fieldtype": "Data", "width": 160},
		{"fieldname": "registered_name", "label": _("Registered Name"), "fieldtype": "Data", "width": 240},
		{
			"fieldname": "supplier",
			"label": _("Supplier"),
			"fieldtype": "Link",
			"options": "Supplier",
			"width": 160,
		},
		{"fieldname": "atc", "label": _("ATC"), "fieldtype": "Data", "width": 80},
		{
			"fieldname": "category",
			"label": _("Nature of Income Payment"),
			"fieldtype": "Link",
			"options": "Tax Withholding Category",
			"width": 240,
		},
		{"fieldname": "tax_rate", "label": _("Rate %"), "fieldtype": "Percent", "width": 80},
		{"fieldname": "taxable_amount", "label": _("Amount of Income Payment"), **cur},
		{"fieldname": "withholding_amount", "label": _("Amount of Tax Withheld"), **cur},
	]
