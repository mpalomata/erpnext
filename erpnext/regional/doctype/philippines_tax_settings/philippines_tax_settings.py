# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from erpnext.accounts.doctype.investment_settings.investment_settings import validate_ledger_account


class PhilippinesTaxSettings(Document):
	def validate(self):
		self.validate_vat_accounts("output_vat_accounts", ("Liability",))
		self.validate_vat_accounts("input_vat_accounts", ("Asset",))
		overlap = {d.account for d in self.output_vat_accounts} & {d.account for d in self.input_vat_accounts}
		if overlap:
			frappe.throw(
				_("{0} cannot be both an output and an input VAT account").format(", ".join(overlap))
			)
		validate_ledger_account(self, "ewt_payable_account", ("Liability",))
		validate_ledger_account(self, "cwt_receivable_account", ("Asset",))

	def validate_vat_accounts(self, table, root_types):
		seen = set()
		label = self.meta.get_label(table)
		for row in self.get(table):
			if row.account in seen:
				frappe.throw(_("{0}: {1} is listed twice").format(label, row.account))
			seen.add(row.account)
			details = frappe.get_cached_value(
				"Account", row.account, ["company", "is_group", "root_type"], as_dict=1
			)
			if not details or details.company != self.company:
				frappe.throw(
					_("{0}: account {1} does not belong to {2}").format(label, row.account, self.company)
				)
			if details.is_group:
				frappe.throw(_("{0}: {1} is a group account").format(label, row.account))
			if details.root_type not in root_types:
				frappe.throw(_("{0}: {1} must be a {2} account").format(label, row.account, root_types[0]))


def get_tax_settings(company):
	if not frappe.db.exists("Philippines Tax Settings", company):
		frappe.throw(
			_("Set up {0} for {1} first").format(
				frappe.bold(_("Philippines Tax Settings")), frappe.bold(company)
			),
			title=_("Tax Settings Missing"),
		)
	return frappe.get_cached_doc("Philippines Tax Settings", company)
