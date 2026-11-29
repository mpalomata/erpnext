# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Dividends, interest and sales of investments in a period, with the taxes on each: the figures
for passive income subject to final tax, stock transaction tax and capital gains tax."""

import frappe
from frappe import _
from frappe.utils import flt


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.get("company"):
		frappe.throw(_("Company is required"))
	frappe.has_permission("Company", doc=filters.company, throw=True)
	if not (filters.get("from_date") and filters.get("to_date")):
		frappe.throw(_("Choose a period"))
	currency = frappe.get_cached_value("Company", filters.company, "default_currency")

	conditions = {
		"company": filters.company,
		"docstatus": 1,
		"posting_date": ("between", (filters.from_date, filters.to_date)),
		"transaction_type": ("in", ("Sell", "Dividend", "Interest")),
	}
	if filters.get("transaction_type"):
		conditions["transaction_type"] = filters.transaction_type
	if filters.get("security"):
		conditions["security"] = filters.security

	rows = frappe.get_all(
		"Investment Transaction",
		filters=conditions,
		fields=[
			"name",
			"posting_date",
			"transaction_type",
			"security",
			"security_type",
			"quantity",
			"gross_amount",
			"income_amount",
			"final_tax_amount",
			"cost_of_units_sold",
			"realized_gain",
			"fees",
			"stock_transaction_tax",
			"capital_gains_tax",
			"net_cash_amount",
		],
		order_by="posting_date asc, creation asc",
	)
	data = []
	for r in rows:
		is_sale = r.transaction_type == "Sell"
		data.append(
			{
				"posting_date": r.posting_date,
				"name": r.name,
				"transaction_type": r.transaction_type,
				"security": r.security,
				"security_type": r.security_type,
				"quantity": r.quantity if is_sale else None,
				"gross": flt(r.gross_amount if is_sale else r.income_amount),
				"cost_of_units_sold": flt(r.cost_of_units_sold),
				"realized_gain": flt(r.realized_gain),
				"fees": flt(r.fees),
				"final_tax": flt(r.final_tax_amount),
				"stock_transaction_tax": flt(r.stock_transaction_tax),
				"capital_gains_tax": flt(r.capital_gains_tax),
				"net_cash_amount": flt(r.net_cash_amount),
				"currency": currency,
			}
		)
	return get_columns(), data


def get_columns():
	cur = {"fieldtype": "Currency", "options": "currency", "width": 130}
	return [
		{"fieldname": "posting_date", "label": _("Date"), "fieldtype": "Date", "width": 100},
		{
			"fieldname": "name",
			"label": _("Transaction"),
			"fieldtype": "Link",
			"options": "Investment Transaction",
			"width": 160,
		},
		{"fieldname": "transaction_type", "label": _("Type"), "fieldtype": "Data", "width": 90},
		{
			"fieldname": "security",
			"label": _("Security"),
			"fieldtype": "Link",
			"options": "Investment Security",
			"width": 120,
		},
		{"fieldname": "security_type", "label": _("Security Type"), "fieldtype": "Data", "width": 120},
		{"fieldname": "quantity", "label": _("Units Sold"), "fieldtype": "Float", "width": 100},
		{"fieldname": "gross", "label": _("Gross Proceeds / Income"), **cur},
		{"fieldname": "cost_of_units_sold", "label": _("Cost of Units Sold"), **cur},
		{"fieldname": "realized_gain", "label": _("Gain / Loss on Sale"), **cur},
		{"fieldname": "fees", "label": _("Fees"), **cur},
		{"fieldname": "final_tax", "label": _("Final Tax Withheld"), **cur},
		{"fieldname": "stock_transaction_tax", "label": _("Stock Transaction Tax"), **cur},
		{"fieldname": "capital_gains_tax", "label": _("Capital Gains Tax"), **cur},
		{"fieldname": "net_cash_amount", "label": _("Net Cash"), **cur},
	]
