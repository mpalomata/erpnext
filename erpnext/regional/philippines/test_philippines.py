# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# See license.txt

"""Philippines regional setup and the BIR reports, end to end on real invoices."""

import frappe
from frappe.utils import add_days, getdate

from erpnext.regional.philippines.utils import format_tin, get_quarter_dates
from erpnext.regional.report.bir_2307_certificate.bir_2307_certificate import execute as cert_2307
from erpnext.regional.report.bir_alphalist_of_payees.bir_alphalist_of_payees import execute as qap
from erpnext.regional.report.bir_books_of_accounts.bir_books_of_accounts import execute as books
from erpnext.regional.report.bir_vat_return.bir_vat_return import execute as vat_return
from erpnext.regional.report.bir_withholding_tax_summary.bir_withholding_tax_summary import (
	execute as wht_summary,
)
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Company PH"
CC = "Main - _TCPH"
OUTPUT_VAT = "2201 - VAT Output Tax - _TCPH"
INPUT_VAT = "1611 - VAT Input Tax - Goods - _TCPH"
EWT_ACCOUNT = "2221 - Withholding Taxes Payable Expanded - _TCPH"
EWT_SERVICES = "EWT - Services from Top Withholding Agents"


def ledger(account_name):
	return frappe.db.get_value("Account", {"company": COMPANY, "account_name": account_name, "is_group": 0})


def make_item(code, vat_type="VATable", purchase_category="Services"):
	if not frappe.db.exists("Item", code):
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": code,
				"item_group": "All Item Groups",
				"stock_uom": "Nos",
				"is_stock_item": 0,
				"ph_vat_type": vat_type,
				"ph_purchase_category": purchase_category,
			}
		).insert()
	return code


def make_customer():
	name = "_Test PH Customer"
	if not frappe.db.exists("Customer", name):
		frappe.get_doc(
			{"doctype": "Customer", "customer_name": name, "tax_id": "111222333", "customer_type": "Company"}
		).insert()
	return name


def make_supplier():
	name = "_Test PH Supplier"
	if not frappe.db.exists("Supplier", name):
		frappe.get_doc(
			{
				"doctype": "Supplier",
				"supplier_name": name,
				"tax_id": "444-555-666",
				"ph_tin_branch_code": "00001",
				"tax_withholding_category": EWT_SERVICES,
			}
		).insert()
	return name


def make_sales_invoice(posting_date, lines):
	"""lines: [(item_code, amount)] — VAT 12% on the whole net total."""
	si = frappe.get_doc(
		{
			"doctype": "Sales Invoice",
			"company": COMPANY,
			"customer": make_customer(),
			"posting_date": posting_date,
			"set_posting_time": 1,
			"due_date": posting_date,
			"currency": "PHP",
			"debit_to": ledger("Accounts Receivable - Trade"),
			"cost_center": CC,
			"items": [
				{
					"item_code": code,
					"qty": 1,
					"rate": amount,
					"income_account": ledger("Sales"),
					"cost_center": CC,
				}
				for code, amount in lines
			],
			"taxes": [
				{
					"charge_type": "On Net Total",
					"account_head": OUTPUT_VAT,
					"rate": 12,
					"description": "VAT",
					"cost_center": CC,
				}
			],
		}
	)
	si.insert()
	si.submit()
	return si


def make_purchase_invoice(posting_date, amount, item_code):
	pi = frappe.get_doc(
		{
			"doctype": "Purchase Invoice",
			"company": COMPANY,
			"supplier": make_supplier(),
			"posting_date": posting_date,
			"set_posting_time": 1,
			"bill_no": f"_B-{amount}",
			"due_date": posting_date,
			"currency": "PHP",
			"credit_to": ledger("Accounts Payable - Trade"),
			"cost_center": CC,
			"apply_tds": 1,
			"tax_withholding_category": EWT_SERVICES,
			"items": [
				{
					"item_code": item_code,
					"qty": 1,
					"rate": amount,
					"expense_account": ledger("Contractual Services"),
					"cost_center": CC,
				}
			],
			"taxes": [
				{
					"charge_type": "On Net Total",
					"category": "Total",
					"add_deduct_tax": "Add",
					"account_head": INPUT_VAT,
					"rate": 12,
					"description": "Input VAT",
					"cost_center": CC,
				}
			],
		}
	)
	pi.insert()
	pi.submit()
	return pi


class TestPhilippines(ERPNextTestSuite):
	def setUp(self):
		self.date = add_days(getdate(), -1)
		self.quarter = (self.date.month - 1) // 3 + 1
		self.filters = {"company": COMPANY, "year": self.date.year, "quarter": str(self.quarter)}

	def test_helpers(self):
		self.assertEqual(format_tin("123456789"), "123-456-789-00000")
		self.assertEqual(format_tin("123-456-789", "00002"), "123-456-789-00002")
		self.assertEqual(format_tin("123456789001"), "123-456-789-001")
		self.assertEqual(get_quarter_dates(2026, 4), (getdate("2026-10-01"), getdate("2026-12-31")))
		self.assertEqual(get_quarter_dates(2026, 1), (getdate("2026-01-01"), getdate("2026-03-31")))

	def test_setup_created_settings_and_fields(self):
		settings = frappe.get_doc("Philippines Tax Settings", COMPANY)
		self.assertEqual([d.account for d in settings.output_vat_accounts], [OUTPUT_VAT])
		self.assertEqual([d.account for d in settings.input_vat_accounts], [INPUT_VAT])
		self.assertEqual(settings.ewt_payable_account, EWT_ACCOUNT)
		self.assertEqual(
			frappe.db.get_value("Tax Withholding Category", EWT_SERVICES, "ph_atc_code"), "WC160"
		)
		for doctype in ("Item", "Sales Invoice Item", "Purchase Invoice Item", "Supplier", "Company"):
			self.assertTrue(
				frappe.get_meta(doctype).has_field("ph_vat_type")
				or frappe.get_meta(doctype).has_field("ph_tin_branch_code"),
				doctype,
			)

	def test_new_company_gets_vat_templates_on_its_own_accounts(self):
		company = frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": "_Test PH Setup Co",
				"abbr": "_TPSC",
				"country": "Philippines",
				"default_currency": "PHP",
				"create_chart_of_accounts_based_on": "Standard Template",
				"chart_of_accounts": "Philippines",
			}
		).insert()
		sales = frappe.get_all(
			"Sales Taxes and Charges",
			filters={"parenttype": "Sales Taxes and Charges Template", "account_head": ("like", "%_TPSC")},
			pluck="account_head",
		)
		purchase = frappe.get_all(
			"Purchase Taxes and Charges",
			filters={"parenttype": "Purchase Taxes and Charges Template", "account_head": ("like", "%_TPSC")},
			pluck="account_head",
		)
		self.assertEqual(sales, ["2201 - VAT Output Tax - _TPSC"])
		self.assertEqual(purchase, ["1611 - VAT Input Tax - Goods - _TPSC"])
		self.assertTrue(frappe.db.exists("Philippines Tax Settings", company.name))
		self.assertTrue(frappe.db.exists("Investment Settings", company.name))
		category = frappe.get_doc("Tax Withholding Category", EWT_SERVICES)
		self.assertIn(company.name, [d.company for d in category.accounts])

	def test_reports_refuse_other_countries(self):
		self.assertRaisesRegex(
			frappe.ValidationError,
			"not a company in the Philippines",
			vat_return,
			{**self.filters, "company": "_Test Company"},
		)

	def test_vat_return(self):
		vatable = make_item("_Test PH Service")
		zero = make_item("_Test PH Export", "Zero-Rated")
		exempt = make_item("_Test PH Exempt", "Exempt")
		capital = make_item("_Test PH Machine", purchase_category="Capital Goods")
		make_sales_invoice(self.date, [(vatable, 10000), (zero, 3000), (exempt, 2000)])
		make_purchase_invoice(self.date, 5000, vatable)
		make_purchase_invoice(self.date, 20000, capital)

		_columns, data = vat_return(self.filters)
		rows = {r["key"]: r for r in data if r["key"]}
		self.assertEqual(rows["vatable_sales"]["amount"], 10000)
		self.assertEqual(rows["zero_rated_sales"]["amount"], 3000)
		self.assertEqual(rows["exempt_sales"]["amount"], 2000)
		self.assertEqual(rows["total_sales"]["amount"], 15000)
		self.assertEqual(rows["output_vat"]["vat"], 1800)  # 12% of the whole net total in this test
		self.assertEqual(rows["services"]["amount"], 5000)
		self.assertEqual(rows["capital_goods"]["amount"], 20000)
		self.assertEqual(rows["input_vat"]["vat"], 3000)
		self.assertEqual(rows["net_vat"]["vat"], -1200)

	def test_withholding_reports(self):
		item = make_item("_Test PH Service")
		pi = make_purchase_invoice(self.date, 10000, item)
		self.assertTrue(pi.tax_withholding_entries, "the invoice should have withheld EWT")

		_columns, summary = wht_summary(self.filters)
		row = next(r for r in summary if r["atc"] == "WC160")
		self.assertEqual(row["tax_rate"], 2)
		self.assertEqual(row["taxable_amount"], 10000)
		self.assertEqual(row["withholding_amount"], 200)
		month = (self.date.month - 1) % 3 + 1
		self.assertEqual(row[f"month_{month}"], 200)

		_columns, payees = qap(self.filters)
		payee = next(r for r in payees if r["supplier"] == "_Test PH Supplier")
		self.assertEqual(payee["tin"], "444-555-666-00001")
		self.assertEqual(payee["withholding_amount"], 200)

		_columns, cert = cert_2307({**self.filters, "supplier": "_Test PH Supplier"})
		self.assertEqual(len(cert), 1)
		self.assertEqual(cert[0]["payee_tin"], "444-555-666-00001")
		self.assertEqual(cert[0][f"month_{month}"], 10000)
		self.assertEqual(cert[0]["withholding_amount"], 200)

		pi.cancel()
		_columns, summary = wht_summary(self.filters)
		self.assertFalse([r for r in summary if r["atc"] == "WC160"])

	def test_books_of_accounts(self):
		item = make_item("_Test PH Service")
		si = make_sales_invoice(self.date, [(item, 1000)])
		pi = make_purchase_invoice(self.date, 500, item)
		receipt = frappe.get_doc(
			{
				"doctype": "Journal Entry",
				"company": COMPANY,
				"posting_date": self.date,
				"accounts": [
					{"account": ledger("Cash on Hand"), "debit_in_account_currency": 300},
					{"account": ledger("Capital Stocks"), "credit_in_account_currency": 300},
				],
			}
		).insert()
		receipt.submit()
		accrual = frappe.get_doc(
			{
				"doctype": "Journal Entry",
				"company": COMPANY,
				"posting_date": self.date,
				"accounts": [
					{
						"account": ledger("Contractual Services"),
						"debit_in_account_currency": 50,
						"cost_center": CC,
					},
					{"account": ledger("Capital Stocks"), "credit_in_account_currency": 50},
				],
			}
		).insert()
		accrual.submit()
		base = {"company": COMPANY, "from_date": self.date, "to_date": self.date}

		_c, sales = books({**base, "book": "Sales Journal"})
		row = next(r for r in sales if r.get("invoice") == si.name)
		self.assertEqual((row["vatable"], row["vat"], row["grand_total"]), (1000, 120, 1120))
		self.assertEqual(row["tin"], "111-222-333-00000")

		_c, purchases = books({**base, "book": "Purchase Journal"})
		row = next(r for r in purchases if r.get("invoice") == pi.name)
		self.assertEqual((row["vatable"], row["vat"], row["ewt"]), (500, 60, 10))

		_c, receipts = books({**base, "book": "Cash Receipts Journal"})
		self.assertIn(receipt.name, {r.get("voucher_no") for r in receipts})
		_c, journal = books({**base, "book": "General Journal"})
		vouchers = {r.get("voucher_no") for r in journal}
		self.assertIn(accrual.name, vouchers)
		self.assertNotIn(receipt.name, vouchers)
		self.assertNotIn(si.name, vouchers)

		_c, gl = books({**base, "book": "General Ledger"})
		closing = [r for r in gl if r.get("remarks") == "Closing balance"]
		self.assertTrue(closing)
		self.assertAlmostEqual(sum(r["debit"] for r in closing), sum(r["credit"] for r in closing), places=2)
