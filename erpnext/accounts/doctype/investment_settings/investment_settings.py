# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

# fieldname -> root types it may belong to (None = any)
ACCOUNT_RULES = {
	"investment_account": ("Asset",),
	"cash_account": ("Asset",),
	"fees_account": ("Expense",),
	"dividend_income_account": ("Income",),
	"interest_income_account": ("Income",),
	"realized_gain_account": ("Income", "Expense"),
	"final_tax_account": ("Expense",),
	"stock_transaction_tax_account": ("Expense",),
	"capital_gains_tax_account": ("Expense",),
	"capital_gains_tax_payable_account": ("Liability",),
}

RATE_FIELDS = (
	"interest_final_tax_rate",
	"dividend_final_tax_rate",
	"stock_transaction_tax_rate",
	"capital_gains_tax_rate",
)


class InvestmentSettings(Document):
	def validate(self):
		for fieldname, root_types in ACCOUNT_RULES.items():
			validate_ledger_account(self, fieldname, root_types)
		if self.cash_account:
			validate_cash_account(self.cash_account, self.meta.get_label("cash_account"))
		if self.cost_center:
			cc_company = frappe.get_cached_value("Cost Center", self.cost_center, "company")
			if cc_company != self.company:
				frappe.throw(
					_("Cost Center {0} does not belong to {1}").format(self.cost_center, self.company)
				)
		validate_rates(self, RATE_FIELDS)


def validate_ledger_account(doc, fieldname, root_types=None):
	account = doc.get(fieldname)
	if not account:
		return
	label = doc.meta.get_label(fieldname)
	details = frappe.get_cached_value(
		"Account", account, ["company", "is_group", "root_type", "disabled"], as_dict=1
	)
	if not details:
		frappe.throw(_("{0}: account {1} does not exist").format(label, account))
	if details.company != doc.company:
		frappe.throw(_("{0}: account {1} does not belong to {2}").format(label, account, doc.company))
	if details.is_group:
		frappe.throw(_("{0}: {1} is a group account; choose a ledger account").format(label, account))
	if details.disabled:
		frappe.throw(_("{0}: account {1} is disabled").format(label, account))
	if root_types and details.root_type not in root_types:
		frappe.throw(
			_("{0}: account {1} must be an {2} account").format(label, account, _(" or ").join(root_types))
		)


def validate_cash_account(account, label):
	if frappe.get_cached_value("Account", account, "account_type") not in ("Bank", "Cash"):
		frappe.throw(_("{0}: {1} must be a Bank or Cash account").format(label, account))


def validate_rates(doc, fieldnames):
	for fieldname in fieldnames:
		value = doc.get(fieldname) or 0
		if value < 0 or value > 100:
			frappe.throw(_("{0} must be between 0 and 100").format(doc.meta.get_label(fieldname)))


def get_investment_settings(company):
	if not frappe.db.exists("Investment Settings", company):
		frappe.throw(
			_("Set up {0} for {1} before recording investment transactions").format(
				frappe.bold(_("Investment Settings")), frappe.bold(company)
			),
			title=_("Investment Settings Missing"),
		)
	return frappe.get_cached_doc("Investment Settings", company)
