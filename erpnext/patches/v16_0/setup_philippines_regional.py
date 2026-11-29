import frappe

from erpnext.regional.philippines.setup import make_custom_fields, setup_company


def execute():
	companies = frappe.get_all("Company", filters={"country": "Philippines"}, pluck="name")
	if not companies:
		return
	make_custom_fields()
	for company in companies:
		setup_company(company)
