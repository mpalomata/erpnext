# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# License: GNU General Public License v3. See license.txt

"""Philippines regional setup: BIR custom fields, withholding tax categories, default settings.

`setup()` runs when a company in the Philippines is created (and from the setup patch for
existing ones). Everything here is idempotent. Accounts, withholding categories and settings are
only created when the company's chart has the accounts they need; the rest is left for the
accountant to fill in.
"""

import frappe
from frappe import _
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

VAT_TYPES = "VATable\nZero-Rated\nExempt"
PURCHASE_CATEGORIES = "Goods\nCapital Goods\nServices\nImportation of Goods"

# Expanded withholding tax on payments to corporate payees (RR 2-98 as amended by RR 11-2018).
# (ATC, category name, rate %). Defaults for the accountant to confirm; edit the categories freely.
EWT_CATEGORIES = (
	("WC010", "EWT - Professional Fees (Corporate, up to P720,000)", 10),
	("WC011", "EWT - Professional Fees (Corporate, over P720,000)", 15),
	("WC100", "EWT - Rentals (Corporate)", 5),
	("WC120", "EWT - Contractors (Corporate)", 2),
	("WC158", "EWT - Goods from Top Withholding Agents", 1),
	("WC160", "EWT - Services from Top Withholding Agents", 2),
)
EWT_FROM_DATE = "2018-01-01"
EWT_TO_DATE = "2099-12-31"


def setup(company=None, patch=True):
	make_custom_fields()
	if company:
		setup_company(company)


def update_regional_tax_settings(country, company):
	setup_company(company)


def setup_company(company):
	accounts = ensure_accounts(company)
	make_tax_settings(company, accounts)
	make_withholding_categories(company, accounts.get("ewt_payable"))
	make_investment_settings(company, accounts)


def make_custom_fields(update=True):
	vat_type = dict(
		fieldname="ph_vat_type",
		label="VAT Type (BIR)",
		fieldtype="Select",
		options=VAT_TYPES,
		default="VATable",
		description="How this item is reported in the BIR VAT figures.",
	)
	purchase_category = dict(
		fieldname="ph_purchase_category",
		label="Purchase Category (BIR)",
		fieldtype="Select",
		options=PURCHASE_CATEGORIES,
		default="Goods",
	)
	# On invoice lines the value is copied from the item (see utils.set_bir_item_fields). The line
	# must start empty: a default, or a Select's first option (which Frappe uses when there is no
	# default), would stop the copy. The reports read an empty value as VATable / Goods.
	line_vat_type = {**vat_type, "options": "\n" + VAT_TYPES}
	line_vat_type.pop("default")
	line_purchase_category = {**purchase_category, "options": "\n" + PURCHASE_CATEGORIES}
	line_purchase_category.pop("default")
	branch_code = dict(
		fieldname="ph_tin_branch_code",
		label="TIN Branch Code",
		fieldtype="Data",
		length=5,
		default="00000",
		description="The digits after the 9-digit TIN; 00000 for the head office.",
	)

	custom_fields = {
		"Company": [
			{**branch_code, "insert_after": "tax_id"},
			dict(
				fieldname="ph_rdo_code",
				label="RDO Code",
				fieldtype="Data",
				length=5,
				insert_after="ph_tin_branch_code",
				description="BIR Revenue District Office where the company is registered.",
			),
		],
		"Supplier": [{**branch_code, "insert_after": "tax_id"}],
		"Customer": [{**branch_code, "insert_after": "tax_id"}],
		"Item": [
			{**vat_type, "insert_after": "taxes"},
			{**purchase_category, "insert_after": "ph_vat_type"},
		],
		"Sales Invoice Item": [
			{
				**line_vat_type,
				"insert_after": "item_tax_template",
				"fetch_from": "item_code.ph_vat_type",
				"fetch_if_empty": 1,
				"print_hide": 1,
			},
		],
		"Purchase Invoice Item": [
			{
				**line_vat_type,
				"insert_after": "item_tax_template",
				"fetch_from": "item_code.ph_vat_type",
				"fetch_if_empty": 1,
				"print_hide": 1,
			},
			{
				**line_purchase_category,
				"insert_after": "ph_vat_type",
				"fetch_from": "item_code.ph_purchase_category",
				"fetch_if_empty": 1,
				"print_hide": 1,
			},
		],
		"Tax Withholding Category": [
			dict(
				fieldname="ph_atc_code",
				label="ATC (BIR)",
				fieldtype="Data",
				insert_after="category_name",
				in_list_view=1,
				description="Alphanumeric Tax Code printed on BIR 2307 and reported in 1601-EQ.",
			),
		],
	}
	create_custom_fields(custom_fields, ignore_validate=True, update=update)


# ---------------------------------------------------------------------- accounts

# key -> (account_name, parent group account_name, root_type, account_type, create_if_missing)
ACCOUNT_SPECS = {
	"output_vat": ("VAT Output Tax", None, "Liability", "Tax", False),
	"input_vat": ("VAT Input Tax - Goods", None, "Asset", "Tax", False),
	"ewt_payable": ("Withholding Taxes Payable Expanded", None, "Liability", "Tax", False),
	"cwt_receivable": ("Creditable Withholding Tax", "Prepayments", "Asset", "Tax", True),
	"investment": ("Investment", None, "Asset", None, False),
	"bank": ("Cash in Bank - Checking Account", None, "Asset", "Bank", False),
	"fees": ("Bank Charges", None, "Expense", None, False),
	"dividend_income": ("Dividend Income", None, "Income", None, False),
	"interest_income": ("Interest Income Bank", None, "Income", None, False),
	"final_tax": ("Provision For Income Tax", None, "Expense", "Tax", False),
	"realized_gain": ("Gain or Loss on Sale of Investments", "Other Income", "Income", None, True),
	"stt": ("Stock Transaction Tax", "Other Expenses", "Expense", "Tax", True),
	"cgt": ("Capital Gains Tax", "Other Expenses", "Expense", "Tax", True),
	"cgt_payable": (
		"Capital Gains Tax Payable",
		"Payable to Government and Other Institutions",
		"Liability",
		"Tax",
		True,
	),
}


def find_ledger(company, account_name, root_type):
	return frappe.db.get_value(
		"Account",
		{"company": company, "account_name": account_name, "is_group": 0, "root_type": root_type},
	)


def ensure_accounts(company):
	"""Return {key: account} for every account found or created in the company's chart."""
	found = {}
	for key, (account_name, parent_name, root_type, account_type, create) in ACCOUNT_SPECS.items():
		account = find_ledger(company, account_name, root_type)
		if not account and create and parent_name:
			parent = frappe.db.get_value(
				"Account",
				{"company": company, "account_name": parent_name, "is_group": 1, "root_type": root_type},
			)
			if parent:
				account = (
					frappe.get_doc(
						{
							"doctype": "Account",
							"company": company,
							"account_name": account_name,
							"parent_account": parent,
							"account_type": account_type or "",
							"is_group": 0,
						}
					)
					.insert(ignore_permissions=True)
					.name
				)
		if account:
			found[key] = account
	return found


def make_tax_settings(company, accounts):
	if frappe.db.exists("Philippines Tax Settings", company):
		return
	if not (accounts.get("output_vat") and accounts.get("input_vat")):
		return
	frappe.get_doc(
		{
			"doctype": "Philippines Tax Settings",
			"company": company,
			"output_vat_accounts": [{"account": accounts["output_vat"]}],
			"input_vat_accounts": [{"account": accounts["input_vat"]}],
			"ewt_payable_account": accounts.get("ewt_payable"),
			"cwt_receivable_account": accounts.get("cwt_receivable"),
		}
	).insert(ignore_permissions=True)


def make_withholding_categories(company, ewt_account):
	if not ewt_account:
		return
	for atc, category_name, rate in EWT_CATEGORIES:
		if frappe.db.exists("Tax Withholding Category", category_name):
			category = frappe.get_doc("Tax Withholding Category", category_name)
			if any(row.company == company for row in category.accounts):
				continue
			category.append("accounts", {"company": company, "account": ewt_account})
			category.save(ignore_permissions=True)
			continue
		frappe.get_doc(
			{
				"doctype": "Tax Withholding Category",
				"name": category_name,
				"category_name": category_name,
				"ph_atc_code": atc,
				"tax_deduction_basis": "Net Total",
				"disable_cumulative_threshold": 1,
				"disable_transaction_threshold": 1,
				"rates": [{"tax_withholding_rate": rate, "from_date": EWT_FROM_DATE, "to_date": EWT_TO_DATE}],
				"accounts": [{"company": company, "account": ewt_account}],
			}
		).insert(ignore_permissions=True)


def make_investment_settings(company, accounts):
	if frappe.db.exists("Investment Settings", company):
		return
	needed = {
		"investment_account": "investment",
		"cash_account": "bank",
		"fees_account": "fees",
		"dividend_income_account": "dividend_income",
		"interest_income_account": "interest_income",
		"realized_gain_account": "realized_gain",
		"final_tax_account": "final_tax",
		"stock_transaction_tax_account": "stt",
		"capital_gains_tax_account": "cgt",
		"capital_gains_tax_payable_account": "cgt_payable",
	}
	if not all(accounts.get(key) for key in needed.values()):
		return
	doc = frappe.get_doc({"doctype": "Investment Settings", "company": company})
	for fieldname, key in needed.items():
		doc.set(fieldname, accounts[key])
	doc.insert(ignore_permissions=True)


def get_atc_codes():
	"""{Tax Withholding Category: ATC}."""
	if not frappe.get_meta("Tax Withholding Category").has_field("ph_atc_code"):
		frappe.throw(_("Philippines setup has not run on this site"))
	return dict(frappe.get_all("Tax Withholding Category", fields=["name", "ph_atc_code"], as_list=True))
