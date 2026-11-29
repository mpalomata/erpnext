# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# See license.txt

import frappe
from frappe.utils import add_days, getdate

from erpnext.accounts.report.investment_holdings.investment_holdings import execute as holdings_report
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Company PH"


def make_security(code, security_type="Listed Stock", **kwargs):
	if not frappe.db.exists("Investment Security", code):
		frappe.get_doc(
			{
				"doctype": "Investment Security",
				"security_code": code,
				"security_name": f"{code} Corp",
				"security_type": security_type,
				**kwargs,
			}
		).insert()
	return code


def make_txn(transaction_type, security, posting_date=None, submit=True, **kwargs):
	doc = frappe.get_doc(
		{
			"doctype": "Investment Transaction",
			"company": COMPANY,
			"posting_date": posting_date or getdate(),
			"transaction_type": transaction_type,
			"security": security,
			**kwargs,
		}
	)
	doc.insert()
	if submit:
		doc.submit()
	return doc


def gl_of(doc):
	return {
		(r.account, r.debit, r.credit)
		for r in frappe.get_all(
			"GL Entry",
			filters={"voucher_type": doc.doctype, "voucher_no": doc.name, "is_cancelled": 0},
			fields=["account", "debit", "credit"],
		)
	}


def assert_balanced(test, doc):
	rows = frappe.get_all(
		"GL Entry", filters={"voucher_no": doc.name, "is_cancelled": 0}, fields=["debit", "credit"]
	)
	test.assertTrue(rows)
	test.assertAlmostEqual(sum(r.debit for r in rows), sum(r.credit for r in rows), places=2)


class TestInvestmentTransaction(ERPNextTestSuite):
	def setUp(self):
		self.settings = frappe.get_doc("Investment Settings", COMPANY)
		self.today = getdate()

	def test_regional_setup_creates_settings(self):
		self.assertEqual(self.settings.interest_final_tax_rate, 20)
		self.assertTrue(self.settings.capitalize_purchase_fees)

	def test_weighted_average_cost_and_listed_sale(self):
		sec = make_security("_TPH1")
		d0 = add_days(self.today, -10)
		buy1 = make_txn("Buy", sec, d0, quantity=100, price=10, fees=20)
		self.assertEqual(buy1.net_cash_amount, 1020)
		self.assertEqual(buy1.average_cost_after, 10.2)
		assert_balanced(self, buy1)

		make_txn("Buy", sec, add_days(d0, 1), quantity=100, price=14)
		sale = make_txn("Sell", sec, add_days(d0, 2), quantity=50, price=20, fees=10)

		# average cost (1020 + 1400) / 200 = 12.10; 50 units cost 605
		self.assertEqual(sale.cost_of_units_sold, 605)
		self.assertEqual(sale.realized_gain, 1000 - 605)
		self.assertEqual(sale.stock_transaction_tax, 6)  # 0.6% of 1000
		self.assertEqual(sale.capital_gains_tax, 0)
		self.assertEqual(sale.net_cash_amount, 1000 - 10 - 6)
		self.assertEqual(sale.quantity_after, 150)
		self.assertEqual(sale.average_cost_after, 12.1)
		assert_balanced(self, sale)
		gl = gl_of(sale)
		self.assertIn((self.settings.investment_account, 0, 605), gl)
		self.assertIn((self.settings.realized_gain_account, 0, 395), gl)
		self.assertIn((self.settings.stock_transaction_tax_account, 6, 0), gl)

		columns, data, *_ = holdings_report({"company": COMPANY, "as_on_date": self.today})
		row = next(r for r in data if r["security"] == sec)
		self.assertEqual(row["quantity"], 150)
		self.assertAlmostEqual(row["total_cost"], 1815, places=2)

	def test_selling_everything_clears_the_cost(self):
		sec = make_security("_TPH2")
		d0 = add_days(self.today, -5)
		make_txn("Buy", sec, d0, quantity=3, price=10)
		make_txn("Buy", sec, d0, quantity=3, price=11)
		sale = make_txn("Sell", sec, add_days(d0, 1), quantity=6, price=9)
		self.assertEqual(sale.cost_of_units_sold, 63)
		self.assertEqual(sale.realized_gain, -9)
		self.assertEqual(sale.quantity_after, 0)
		self.assertIn((self.settings.realized_gain_account, 9, 0), gl_of(sale))

	def test_cannot_sell_more_than_held(self):
		sec = make_security("_TPH3")
		make_txn("Buy", sec, add_days(self.today, -3), quantity=10, price=1)
		self.assertRaisesRegex(
			frappe.ValidationError, "only 10", make_txn, "Sell", sec, self.today, quantity=11, price=1
		)

	def test_backdated_trade_is_blocked_by_later_trades(self):
		sec = make_security("_TPH4")
		make_txn("Buy", sec, add_days(self.today, -3), quantity=10, price=1)
		later = make_txn("Sell", sec, add_days(self.today, -1), quantity=5, price=2)
		backdated = make_txn("Buy", sec, add_days(self.today, -2), submit=False, quantity=10, price=1)
		self.assertRaisesRegex(frappe.ValidationError, "later purchases or sales", backdated.submit)

		first = frappe.get_last_doc(
			"Investment Transaction", {"security": sec, "transaction_type": "Buy", "docstatus": 1}
		)
		self.assertRaisesRegex(frappe.ValidationError, "later purchases or sales", first.cancel)

		later.cancel()
		self.assertFalse(gl_of(later))
		backdated.reload()
		backdated.submit()

	def test_dividend_and_interest_final_tax(self):
		sec = make_security("_TPH5")
		dividend = make_txn("Dividend", sec, income_amount=1000)
		self.assertEqual(dividend.final_tax_rate, 0)  # domestic dividend to a domestic corporation
		self.assertEqual(dividend.net_cash_amount, 1000)

		bond = make_security("_TPH6", "Bond", face_value=100000, coupon_rate=6)
		interest = make_txn("Interest", bond, income_amount=3000)
		self.assertEqual(interest.final_tax_rate, 20)
		self.assertEqual(interest.final_tax_amount, 600)
		self.assertEqual(interest.net_cash_amount, 2400)
		gl = gl_of(interest)
		self.assertIn((self.settings.final_tax_account, 600, 0), gl)
		self.assertIn((self.settings.interest_income_account, 0, 3000), gl)
		assert_balanced(self, interest)

	def test_security_rates_override_settings(self):
		sec = make_security("_TPH7", "Bond", override_tax_rates=1, final_tax_rate=25)
		interest = make_txn("Interest", sec, income_amount=1000)
		self.assertEqual(interest.final_tax_amount, 250)

	def test_unlisted_sale_capital_gains_tax(self):
		sec = make_security("_TPH8", "Unlisted Stock")
		make_txn("Buy", sec, add_days(self.today, -2), quantity=100, price=10)
		sale = make_txn("Sell", sec, add_days(self.today, -1), quantity=100, price=20, fees=100)
		# taxable gain 2000 - 100 - 1000 = 900; 15% = 135
		self.assertEqual(sale.capital_gains_tax, 135)
		self.assertEqual(sale.stock_transaction_tax, 0)
		gl = gl_of(sale)
		self.assertIn((self.settings.capital_gains_tax_payable_account, 0, 135), gl)
		assert_balanced(self, sale)

	def test_expensed_purchase_fees(self):
		self.settings.capitalize_purchase_fees = 0
		self.settings.save()
		frappe.clear_document_cache("Investment Settings", COMPANY)
		sec = make_security("_TPH9")
		buy = make_txn("Buy", sec, quantity=10, price=10, fees=5)
		self.assertEqual(buy.average_cost_after, 10)
		self.assertIn((self.settings.fees_account, 5, 0), gl_of(buy))
		self.assertIn((self.settings.investment_account, 100, 0), gl_of(buy))

	def test_closed_period_blocks_transaction(self):
		start = add_days(self.today, -40)
		end = add_days(self.today, -30)
		frappe.get_doc(
			{
				"doctype": "Accounting Period",
				"period_name": "_Test PH Lock",
				"company": COMPANY,
				"start_date": start,
				"end_date": end,
			}
		).insert()
		sec = make_security("_TPH10")
		self.assertRaises(
			frappe.ValidationError, make_txn, "Buy", sec, add_days(start, 1), quantity=1, price=1
		)
