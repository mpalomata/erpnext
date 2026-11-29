# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Every security a company holds on a date: units, average cost, latest price and market value."""

import frappe
from frappe import _
from frappe.utils import flt, getdate

from erpnext.accounts.doctype.investment_price.investment_price import get_latest_price
from erpnext.accounts.doctype.investment_transaction.investment_transaction import get_holdings


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.get("company"):
		frappe.throw(_("Company is required"))
	frappe.has_permission("Company", doc=filters.company, throw=True)
	as_on_date = getdate(filters.get("as_on_date") or None)
	currency = frappe.get_cached_value("Company", filters.company, "default_currency")

	data = []
	for security, (qty, cost) in sorted(get_holdings(filters.company, as_on_date).items()):
		details = frappe.get_cached_value(
			"Investment Security", security, ["security_name", "security_type", "maturity_date"], as_dict=1
		)
		if filters.get("security_type") and details.security_type != filters.security_type:
			continue
		price, price_date = get_latest_price(security, as_on_date)
		market_value = flt(qty * price, 2) if price is not None else None
		data.append(
			{
				"security": security,
				"security_name": details.security_name,
				"security_type": details.security_type,
				"quantity": qty,
				"average_cost": flt(cost / qty, 6) if qty else 0,
				"total_cost": flt(cost, 2),
				"price": price,
				"price_date": price_date,
				"market_value": market_value,
				"unrealized_gain": flt(market_value - cost, 2) if market_value is not None else None,
				"maturity_date": details.maturity_date,
				"currency": currency,
			}
		)
	return get_columns(), data, None, get_chart(data)


def get_columns():
	cur = {"fieldtype": "Currency", "options": "currency", "width": 140}
	return [
		{
			"fieldname": "security",
			"label": _("Security"),
			"fieldtype": "Link",
			"options": "Investment Security",
			"width": 120,
		},
		{"fieldname": "security_name", "label": _("Name"), "fieldtype": "Data", "width": 200},
		{"fieldname": "security_type", "label": _("Type"), "fieldtype": "Data", "width": 130},
		{"fieldname": "quantity", "label": _("Units"), "fieldtype": "Float", "width": 110},
		{"fieldname": "average_cost", "label": _("Average Cost"), **cur},
		{"fieldname": "total_cost", "label": _("Total Cost"), **cur},
		{"fieldname": "price", "label": _("Latest Price"), **cur},
		{"fieldname": "price_date", "label": _("Price Date"), "fieldtype": "Date", "width": 100},
		{"fieldname": "market_value", "label": _("Market Value"), **cur},
		{"fieldname": "unrealized_gain", "label": _("Unrealized Gain / Loss"), **cur},
		{"fieldname": "maturity_date", "label": _("Maturity"), "fieldtype": "Date", "width": 100},
	]


def get_chart(data):
	totals = {}
	for row in data:
		value = row["market_value"] if row["market_value"] is not None else row["total_cost"]
		totals[row["security_type"]] = totals.get(row["security_type"], 0) + flt(value)
	if not totals:
		return None
	return {
		"data": {"labels": list(totals), "datasets": [{"name": _("Value"), "values": list(totals.values())}]},
		"type": "donut",
		"fieldtype": "Currency",
	}
