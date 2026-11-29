# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Expanded withholding tax by ATC for a quarter: the figures for BIR 1601-EQ, with each month's
tax for the monthly remittances (0619-E for the first two months)."""

from collections import OrderedDict

import frappe
from frappe import _
from frappe.utils import flt

from erpnext.regional.philippines.utils import (
	get_period,
	get_withholding_rows,
	month_in_quarter,
	validate_ph_company,
)


def execute(filters=None):
	filters = frappe._dict(filters or {})
	validate_ph_company(filters)
	from_date, to_date = get_period(filters)
	currency = frappe.get_cached_value("Company", filters.company, "default_currency")

	grouped = OrderedDict()
	for entry in get_withholding_rows(filters.company, from_date, to_date):
		key = (entry.atc or "", entry.category, flt(entry.tax_rate))
		row = grouped.setdefault(
			key,
			{
				"atc": entry.atc or _("(no ATC)"),
				"category": entry.category,
				"tax_rate": flt(entry.tax_rate),
				"taxable_amount": 0,
				"month_1": 0,
				"month_2": 0,
				"month_3": 0,
				"withholding_amount": 0,
				"currency": currency,
			},
		)
		row["taxable_amount"] += flt(entry.taxable_amount)
		row["withholding_amount"] += flt(entry.withholding_amount)
		month = month_in_quarter(entry.withholding_date, from_date)
		if month in (1, 2, 3):
			row[f"month_{month}"] += flt(entry.withholding_amount)

	data = sorted(grouped.values(), key=lambda r: (r["atc"], r["tax_rate"]))
	return get_columns(from_date), data


def get_columns(quarter_start):
	from frappe.utils import add_months, formatdate

	def month_label(i):
		return formatdate(add_months(quarter_start, i), "MMM")

	cur = {"fieldtype": "Currency", "options": "currency", "width": 140}
	return [
		{"fieldname": "atc", "label": _("ATC"), "fieldtype": "Data", "width": 90},
		{
			"fieldname": "category",
			"label": _("Nature of Income Payment"),
			"fieldtype": "Link",
			"options": "Tax Withholding Category",
			"width": 280,
		},
		{"fieldname": "tax_rate", "label": _("Rate %"), "fieldtype": "Percent", "width": 80},
		{"fieldname": "taxable_amount", "label": _("Tax Base"), **cur},
		{"fieldname": "month_1", "label": _("Tax Withheld {0}").format(month_label(0)), **cur},
		{"fieldname": "month_2", "label": _("Tax Withheld {0}").format(month_label(1)), **cur},
		{"fieldname": "month_3", "label": _("Tax Withheld {0}").format(month_label(2)), **cur},
		{"fieldname": "withholding_amount", "label": _("Tax Withheld for the Quarter"), **cur},
	]
