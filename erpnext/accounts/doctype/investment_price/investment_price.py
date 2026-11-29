# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class InvestmentPrice(Document):
	def validate(self):
		duplicate = frappe.db.exists(
			"Investment Price",
			{"security": self.security, "price_date": self.price_date, "name": ("!=", self.name)},
		)
		if duplicate:
			frappe.throw(
				_("A price for {0} on {1} already exists: {2}").format(
					self.security, frappe.format(self.price_date, "Date"), duplicate
				),
				frappe.DuplicateEntryError,
			)


def get_latest_price(security, as_on_date):
	"""Return (price, price_date) of the latest price on or before the date, or (None, None)."""
	row = frappe.db.get_value(
		"Investment Price",
		{"security": security, "price_date": ("<=", as_on_date)},
		["price", "price_date"],
		order_by="price_date desc",
		as_dict=1,
	)
	return (row.price, row.price_date) if row else (None, None)
