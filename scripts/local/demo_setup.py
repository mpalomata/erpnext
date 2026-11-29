"""Local-only demo setup: Philippine site defaults, a demo company in pesos, and two logins.

Run by scripts/local_test.sh --serve from the bench's sites directory. Idempotent.

- Site: country Philippines, currency PHP (₱), time zone Asia/Manila.
- Company: "Demo Investment Co." (PHP, Philippines chart of accounts). Creating it runs the
  Philippines regional setup: BIR fields, Philippines Tax Settings, EWT categories and
  Investment Settings.
- Users: a bookkeeper and a reviewer for the two-person month-end close, defaulting to the
  demo company.
"""

import frappe
from frappe.utils.password import update_password

SITE = "test.local"
PASSWORD = "demo1234"
COMPANY = "Demo Investment Co."
ABBR = "DIC"
USERS = (
	("bookkeeper@example.com", "Bookkeeper", ("Accounts User",)),
	("reviewer@example.com", "Reviewer", ("Accounts User", "Accounts Manager")),
)


def site_defaults():
	system = frappe.get_single("System Settings")
	system.country = "Philippines"
	system.time_zone = "Asia/Manila"
	system.currency = "PHP"
	system.flags.ignore_mandatory = True
	system.save()
	frappe.db.set_value("Currency", "PHP", "enabled", 1)


def company():
	if not frappe.db.exists("Company", COMPANY):
		frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": COMPANY,
				"abbr": ABBR,
				"country": "Philippines",
				"default_currency": "PHP",
				"create_chart_of_accounts_based_on": "Standard Template",
				"chart_of_accounts": "Philippines",
			}
		).insert()
	defaults = frappe.get_single("Global Defaults")
	defaults.default_company = COMPANY
	defaults.default_currency = "PHP"
	defaults.country = "Philippines"
	defaults.save()


def users():
	for email, first_name, roles in USERS:
		if not frappe.db.exists("User", email):
			frappe.get_doc(
				{"doctype": "User", "email": email, "first_name": first_name, "send_welcome_email": 0}
			).insert(ignore_permissions=True)
		user = frappe.get_doc("User", email)
		missing = [r for r in roles if r not in {d.role for d in user.roles}]
		if missing:
			user.add_roles(*missing)
		update_password(email, PASSWORD)
	for user in (*[u[0] for u in USERS], "Administrator"):
		frappe.defaults.set_user_default("company", COMPANY, user)
		frappe.defaults.set_user_default("currency", "PHP", user)


frappe.init(site=SITE, sites_path=".")
frappe.connect()
frappe.set_user("Administrator")
try:
	site_defaults()
	company()
	users()
	frappe.db.commit()
	frappe.clear_cache()
	print(f"demo company: {COMPANY} (PHP); users: " + ", ".join(u[0] for u in USERS) + f" / {PASSWORD}")
finally:
	frappe.destroy()
