# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Hide the ERPNext modules, and disable the analytics, an investment company does not use.

The listed modules are blocked through the "Investment Company" Module Profile, which is given to
every System User without a module profile of their own, now and whenever a user becomes one.
Administrator is left alone so the site can always be managed.

Blocking a module is navigation only: its dock entry and sidebar disappear, while permissions and
data are untouched and documents stay reachable through links. Customer, Supplier and Item belong
to blocked modules (Selling, Buying, Stock) but are still needed for invoices, so the Investments
sidebar links to them.

Analytics: every standard report of a hidden module, plus the trading and other-country reports
in `other_disabled_reports`, gets Report.disabled set, so it cannot be opened (even by
Administrator) and its sidebar links drop out. `kept_reports` are exceptions. Only reports these
settings disabled are recorded (`disabled_by_settings`), so unticking re-enables exactly those and
leaves any report someone disabled by hand alone. Core statements, the investment reports and the
BIR reports can never be disabled here.

The settings are on by default and applied on every migrate (which re-syncs standard reports and
can switch them back on). Unticking shows everything again.
"""

import json

import frappe
from frappe import _
from frappe.model.document import Document

MODULE_PROFILE = "Investment Company"

DEFAULT_HIDDEN_MODULES = (
	"Selling",
	"Buying",
	"Stock",
	"Manufacturing",
	"Projects",
	"Quality Management",
	"CRM",
	"Support",
	"Portal",
	"Maintenance",
	"Subcontracting",
	"Telephony",
	"EDI",
)
# The modules this work lives in, and Setup (companies, users, settings).
REQUIRED_MODULES = ("Accounts", "Setup", "Regional", "Assets")

# Reports in visible modules that are about trading, inventory, retail or other countries.
DEFAULT_OTHER_DISABLED_REPORTS = (
	"Billed Items To Be Received",
	"Delivered Items To Be Billed",
	"Received Items To Be Billed",
	"Gross Profit",
	"Inactive Sales Items",
	"Item-wise Purchase Register",
	"Item-wise Sales Register",
	"POS Register",
	"Purchase Invoice Trends",
	"Sales Invoice Trends",
	"Sales Partners Commission",
	"Sales Payment Summary",
	"Calculated Discount Mismatch",
	"TDS Computation Summary",
	"UAE VAT 201",
	"IRS 1099",
	"VAT Audit Report",
	"Electronic Invoice Register",
)
# Never disabled: the month-end close and the investment and BIR work depend on them.
PROTECTED_REPORTS = (
	"General Ledger",
	"Trial Balance",
	"Balance Sheet",
	"Profit and Loss Statement",
	"Cash Flow",
	"Accounts Receivable",
	"Accounts Payable",
	"Investment Holdings",
	"Investment Income Register",
	"BIR VAT Return",
	"BIR Withholding Tax Summary",
	"BIR Alphalist of Payees",
	"BIR 2307 Certificate",
	"BIR Books of Accounts",
)


class InvestmentCompanySettings(Document):
	def validate(self):
		seen = set()
		for row in self.hidden_modules:
			if row.module in seen:
				frappe.throw(_("Row {0}: {1} is listed twice").format(row.idx, row.module))
			seen.add(row.module)
			if row.module in REQUIRED_MODULES:
				frappe.throw(
					_("Row {0}: the {1} module is needed and cannot be hidden").format(row.idx, row.module)
				)
		for table in ("other_disabled_reports", "kept_reports"):
			seen = set()
			for row in self.get(table):
				if row.report in seen:
					frappe.throw(_("{0}: {1} is listed twice").format(self.meta.get_label(table), row.report))
				seen.add(row.report)
		protected = [r.report for r in self.other_disabled_reports if r.report in PROTECTED_REPORTS]
		if protected:
			frappe.throw(
				_("{0} cannot be disabled: the month-end close and BIR work use it").format(
					", ".join(protected)
				)
			)

	def on_update(self):
		apply(self)
		apply_analytics(self)

	def set_defaults(self):
		self.hide_unused_features = 1
		self.set("hidden_modules", [])
		for module in DEFAULT_HIDDEN_MODULES:
			if frappe.db.exists("Module Def", module):
				self.append("hidden_modules", {"module": module})
		self.set_analytics_defaults()

	def set_analytics_defaults(self):
		self.disable_unused_analytics = 1
		self.set("other_disabled_reports", [])
		for report in DEFAULT_OTHER_DISABLED_REPORTS:
			if frappe.db.exists("Report", report):
				self.append("other_disabled_reports", {"report": report})

	@frappe.whitelist()
	def reset_to_defaults(self):
		self.check_permission("write")
		self.set_defaults()
		self.save()


def apply(doc):
	modules = []
	if doc.hide_unused_features:
		modules = [r.module for r in doc.hidden_modules if frappe.db.exists("Module Def", r.module)]

	set_profile_modules(modules)

	if doc.hide_unused_features:
		for user in frappe.get_all(
			"User",
			filters={
				"enabled": 1,
				"user_type": "System User",
				"name": ("not in", ("Administrator", "Guest")),
				"module_profile": ("in", ("", None)),
			},
			pluck="name",
		):
			assign_profile(user)
	frappe.clear_cache()


def reports_to_disable(doc):
	if not doc.disable_unused_analytics:
		return set()
	modules = [r.module for r in doc.hidden_modules] if doc.hide_unused_features else []
	reports = set(
		frappe.get_all(
			"Report", filters={"is_standard": "Yes", "module": ("in", modules or [""])}, pluck="name"
		)
	)
	reports |= {r.report for r in doc.other_disabled_reports}
	reports -= {r.report for r in doc.kept_reports}
	reports -= set(PROTECTED_REPORTS)
	return {r for r in reports if frappe.db.exists("Report", r)}


def apply_analytics(doc):
	"""Disable the unused reports; re-enable the ones these settings disabled but no longer list."""
	previous = set(json.loads(doc.disabled_by_settings or "[]"))
	wanted = reports_to_disable(doc)
	currently_off = set(frappe.get_all("Report", filters={"disabled": 1}, pluck="name"))

	for report in previous - wanted:
		if frappe.db.exists("Report", report):
			frappe.db.set_value("Report", report, "disabled", 0, update_modified=False)
	ours = (previous & wanted) | (wanted - currently_off)
	for report in wanted - currently_off:
		# set_value, not save: saving a standard report in developer mode rewrites the app's JSON.
		frappe.db.set_value("Report", report, "disabled", 1, update_modified=False)
	# Without touching `modified`, so the form (or caller) holding this document can save again.
	doc.disabled_by_settings = json.dumps(sorted(ours))
	frappe.db.set_single_value(
		doc.doctype, "disabled_by_settings", doc.disabled_by_settings, update_modified=False
	)
	frappe.clear_cache()


@frappe.whitelist()
def set_unused_analytics(disable: int | str = 1):
	"""Switch the analytics part on or off, e.g. off while running ERPNext's own test suite:
	bench --site <site> execute erpnext.accounts.doctype.investment_company_settings.investment_company_settings.set_unused_analytics --args "[0]"
	"""
	frappe.only_for("System Manager")
	doc = get_settings()
	doc.disable_unused_analytics = int(disable)
	doc.flags.ignore_permissions = True
	doc.save()
	return len(json.loads(frappe.db.get_single_value(doc.doctype, "disabled_by_settings") or "[]"))


def set_profile_modules(modules):
	"""Write the profile's block list and copy it to its users, in this request.

	Module Profile.save() would hand the users' update to a background job and lock the profile
	until a worker runs it, so a second change (or a migrate on a bench without workers) fails.
	"""
	if not frappe.db.exists("Module Profile", MODULE_PROFILE):
		frappe.get_doc({"doctype": "Module Profile", "module_profile_name": MODULE_PROFILE}).db_insert()
	write_block_modules("Module Profile", MODULE_PROFILE, modules)
	for user in frappe.get_all("User", filters={"module_profile": MODULE_PROFILE}, pluck="name"):
		write_block_modules("User", user, modules)


def write_block_modules(parenttype, parent, modules):
	"""Replace the Block Module rows of a User or Module Profile, without saving the parent (a
	save would bump `modified` under a form or caller that holds the document)."""
	current = set(
		frappe.get_all("Block Module", filters={"parenttype": parenttype, "parent": parent}, pluck="module")
	)
	if current == set(modules):
		return
	frappe.db.delete("Block Module", {"parenttype": parenttype, "parent": parent})
	for idx, module in enumerate(modules, start=1):
		frappe.get_doc(
			{
				"doctype": "Block Module",
				"parenttype": parenttype,
				"parentfield": "block_modules",
				"parent": parent,
				"idx": idx,
				"module": module,
			}
		).db_insert()
	if parenttype == "User":
		frappe.clear_cache(user=parent)


def assign_profile(user, doc=None):
	"""Give `user` the profile. Pass `doc` (the User being saved) so a later save of that same
	object keeps the profile instead of writing back its old value."""
	frappe.db.set_value("User", user, "module_profile", MODULE_PROFILE, update_modified=False)
	modules = frappe.get_all(
		"Block Module", filters={"parenttype": "Module Profile", "parent": MODULE_PROFILE}, pluck="module"
	)
	write_block_modules("User", user, modules)
	if doc is not None:
		doc.module_profile = MODULE_PROFILE
		doc.set("block_modules", [{"module": m} for m in modules])


def get_settings():
	"""The settings, filled with the defaults when switched on with nothing listed (first run)."""
	doc = frappe.get_single("Investment Company Settings")
	never_saved = not frappe.db.exists(
		"Singles", {"doctype": "Investment Company Settings", "field": "hide_unused_features"}
	)
	if never_saved or (doc.hide_unused_features and not doc.hidden_modules):
		doc.set_defaults()
	elif not frappe.db.exists(
		"Singles", {"doctype": "Investment Company Settings", "field": "disable_unused_analytics"}
	):
		doc.set_analytics_defaults()  # a site set up before the analytics part existed
	return doc


def apply_after_migrate():
	doc = get_settings()
	doc.flags.ignore_permissions = True
	doc.save()


def on_user_update(user, method=None):
	"""Give the profile to a user who has just become a System User (new users start as Website
	Users and become System Users when they get a desk role)."""
	if user.user_type != "System User" or user.module_profile or user.name in ("Administrator", "Guest"):
		return
	if not (user.flags.in_insert or user.has_value_changed("user_type")):
		return
	if not frappe.db.get_single_value("Investment Company Settings", "hide_unused_features"):
		return
	if frappe.db.exists("Module Profile", MODULE_PROFILE):
		assign_profile(user.name, doc=user)
