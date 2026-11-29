# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate

from erpnext.accounts.doctype.investment_settings.investment_settings import validate_rates


class InvestmentSecurity(Document):
	def validate(self):
		if self.issue_date and self.maturity_date and getdate(self.maturity_date) < getdate(self.issue_date):
			frappe.throw(_("Maturity Date cannot be before Issue Date"))
		if self.override_tax_rates:
			validate_rates(self, ("final_tax_rate", "stock_transaction_tax_rate", "capital_gains_tax_rate"))
