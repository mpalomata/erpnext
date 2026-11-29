# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# See license.txt

import frappe

from erpnext.accounts.doctype.investment_company_settings.investment_company_settings import (
	DEFAULT_HIDDEN_MODULES,
	MODULE_PROFILE,
	apply_after_migrate,
	set_unused_analytics,
)
from erpnext.tests.utils import ERPNextTestSuite

USER = "test_inv_company_user@example.com"


def blocked(user):
	return {d.module for d in frappe.get_doc("User", user).block_modules}


class TestInvestmentCompanySettings(ERPNextTestSuite):
	def setUp(self):
		apply_after_migrate()

	def test_new_users_get_the_profile_and_admin_is_untouched(self):
		if frappe.db.exists("User", USER):
			frappe.delete_doc("User", USER)
		user = frappe.get_doc(
			{"doctype": "User", "email": USER, "first_name": "Inv", "send_welcome_email": 0}
		).insert()
		self.assertFalse(frappe.db.get_value("User", USER, "module_profile"), "a Website User is left alone")
		user.add_roles("Accounts User")  # becomes a System User
		user.save()  # the caller's copy is still current (no TimestampMismatchError)
		self.assertEqual(frappe.db.get_value("User", USER, "module_profile"), MODULE_PROFILE)
		self.assertEqual(blocked(USER), set(DEFAULT_HIDDEN_MODULES))
		self.assertNotIn("Accounts", blocked(USER))
		self.assertFalse(frappe.db.get_value("User", "Administrator", "module_profile"))

	def test_untick_shows_everything_and_tick_hides_again(self):
		make_user()
		settings = frappe.get_doc("Investment Company Settings")
		settings.hide_unused_features = 0
		settings.save()
		self.assertEqual(blocked(USER), set())

		settings.hide_unused_features = 1
		settings.hidden_modules = []
		settings.append("hidden_modules", {"module": "Manufacturing"})
		settings.save()
		self.assertEqual(blocked(USER), {"Manufacturing"})

		settings.reset_to_defaults()
		self.assertEqual(blocked(USER), set(DEFAULT_HIDDEN_MODULES))

	def test_required_modules_cannot_be_hidden(self):
		settings = frappe.get_doc("Investment Company Settings")
		settings.append("hidden_modules", {"module": "Accounts"})
		self.assertRaisesRegex(frappe.ValidationError, "needed", settings.save)

	def test_migrate_reapplies_and_keeps_a_users_own_profile(self):
		frappe.get_doc({"doctype": "Module Profile", "module_profile_name": "_Test Own Profile"}).insert()
		own = "test_inv_own_profile@example.com"
		if not frappe.db.exists("User", own):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": own,
					"first_name": "Own",
					"send_welcome_email": 0,
					"module_profile": "_Test Own Profile",
				}
			).insert()
		apply_after_migrate()
		self.assertEqual(frappe.db.get_value("User", own, "module_profile"), "_Test Own Profile")


def report_disabled(name):
	return frappe.db.get_value("Report", name, "disabled")


class TestInvestmentCompanyAnalytics(ERPNextTestSuite):
	def setUp(self):
		apply_after_migrate()

	def test_unused_analytics_are_disabled_and_core_reports_stay(self):
		for report in (
			"Production Analytics",
			"Stock Balance",
			"Sales Analytics",
			"Gross Profit",
			"UAE VAT 201",
		):
			self.assertEqual(report_disabled(report), 1, report)
		for report in (
			"Trial Balance",
			"General Ledger",
			"Balance Sheet",
			"Investment Holdings",
			"BIR VAT Return",
			"Profitability Analysis",
			"Asset Depreciation Ledger",
		):
			self.assertEqual(report_disabled(report), 0, report)
		from frappe.desk.query_report import run

		self.assertRaisesRegex(frappe.ValidationError, "disabled", run, "Production Analytics")

	def test_untick_re_enables_only_what_the_settings_disabled(self):
		# a report someone disabled by hand before the settings ran stays disabled
		set_unused_analytics(0)
		frappe.db.set_value("Report", "Stock Ageing", "disabled", 1)
		set_unused_analytics(1)
		self.assertEqual(report_disabled("Stock Ageing"), 1)
		set_unused_analytics(0)
		self.assertEqual(report_disabled("Production Analytics"), 0)
		self.assertEqual(report_disabled("Gross Profit"), 0)
		self.assertEqual(report_disabled("Stock Ageing"), 1, "disabled by hand, not by the settings")

	def test_keep_list_and_protected_reports(self):
		settings = frappe.get_doc("Investment Company Settings")
		settings.append("kept_reports", {"report": "Stock Balance"})
		settings.save()
		self.assertEqual(report_disabled("Stock Balance"), 0)
		settings.append("other_disabled_reports", {"report": "Trial Balance"})
		self.assertRaisesRegex(frappe.ValidationError, "cannot be disabled", settings.save)


def make_user():
	if not frappe.db.exists("User", USER):
		frappe.get_doc(
			{
				"doctype": "User",
				"email": USER,
				"first_name": "Inv",
				"send_welcome_email": 0,
				"roles": [{"role": "Accounts User"}],
			}
		).insert()
