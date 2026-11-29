# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Investment Transaction: a buy, sale, dividend or interest receipt on an Investment Security.

Holdings use the weighted-average cost method. The position of a security is rebuilt from the
company's submitted Buy and Sell transactions in date order, so a Buy or Sell may only be
submitted or cancelled when no later Buy or Sell of the same security exists for the company.
"""

import frappe
from frappe import _
from frappe.utils import flt

from erpnext.accounts.doctype.investment_settings.investment_settings import (
	get_investment_settings,
	validate_cash_account,
	validate_ledger_account,
)
from erpnext.accounts.general_ledger import make_gl_entries, make_reverse_gl_entries
from erpnext.controllers.accounts_controller import AccountsController

TRADE_TYPES = ("Buy", "Sell")
INCOME_TYPES = ("Dividend", "Interest")
# Leftover units or cost below this are rounding, not a holding.
QTY_EPSILON = 1e-9


class InvestmentTransaction(AccountsController):
	def validate(self):
		self.inv_settings = get_investment_settings(self.company)
		self.security_doc = frappe.get_cached_doc("Investment Security", self.security)
		if self.security_doc.disabled and self.transaction_type == "Buy":
			frappe.throw(_("Security {0} is disabled").format(self.security))

		self.set_defaults()
		self.validate_date_with_fiscal_year()
		validate_ledger_account(self, "cash_account", ("Asset",))
		validate_cash_account(self.cash_account, self.meta.get_label("cash_account"))
		self.validate_cost_center()
		self.clear_unused_fields()

		if self.transaction_type in TRADE_TYPES:
			self.calculate_trade()
		else:
			self.calculate_income()

		if not self.remarks:
			self.remarks = self.get_default_remarks()

	def before_submit(self):
		if self.transaction_type in TRADE_TYPES:
			self.validate_no_later_trades(_("submit"))

	def on_submit(self):
		self.make_gl_entries()

	def before_cancel(self):
		if self.transaction_type in TRADE_TYPES:
			self.validate_no_later_trades(_("cancel"))

	def on_cancel(self):
		self.ignore_linked_doctypes = ("GL Entry", "Payment Ledger Entry")
		make_reverse_gl_entries(voucher_type=self.doctype, voucher_no=self.name)

	# ------------------------------------------------------------------ helpers

	def set_defaults(self):
		self.security_type = self.security_doc.security_type
		if not self.cash_account:
			self.cash_account = self.inv_settings.cash_account
		if not self.cost_center:
			self.cost_center = self.inv_settings.cost_center or frappe.get_cached_value(
				"Company", self.company, "cost_center"
			)

	def validate_cost_center(self):
		if (
			self.cost_center
			and frappe.get_cached_value("Cost Center", self.cost_center, "company") != self.company
		):
			frappe.throw(_("Cost Center {0} does not belong to {1}").format(self.cost_center, self.company))

	def clear_unused_fields(self):
		if self.transaction_type in TRADE_TYPES:
			self.income_amount = self.final_tax_rate = self.final_tax_amount = 0
		else:
			self.quantity = self.price = self.gross_amount = self.fees = 0
			self.quantity_after = self.average_cost_after = 0
		if self.transaction_type != "Sell":
			self.stock_transaction_tax = self.capital_gains_tax = 0
			self.cost_of_units_sold = self.realized_gain = 0

	def get_rate(self, fieldname, settings_fieldname=None):
		if self.security_doc.override_tax_rates:
			return flt(self.security_doc.get(fieldname))
		return flt(self.inv_settings.get(settings_fieldname or fieldname))

	def calculate_trade(self):
		if flt(self.quantity) <= 0:
			frappe.throw(_("Quantity must be more than zero"))
		if flt(self.price) < 0 or flt(self.fees) < 0:
			frappe.throw(_("Price and fees cannot be negative"))

		self.gross_amount = flt(flt(self.quantity) * flt(self.price), self.precision("gross_amount"))
		held_qty, held_cost = get_position(self.company, self.security, before=self)

		if self.transaction_type == "Buy":
			self.net_cash_amount = flt(self.gross_amount + flt(self.fees), self.precision("net_cash_amount"))
			held_qty += flt(self.quantity)
			held_cost += self.get_cost_added()
		else:
			if flt(self.quantity) - held_qty > QTY_EPSILON:
				frappe.throw(
					_("Cannot sell {0} units of {1}: only {2} held on {3}").format(
						flt(self.quantity), self.security, held_qty, frappe.format(self.posting_date, "Date")
					),
					title=_("Not Enough Units"),
				)
			self.cost_of_units_sold = flt(
				get_cost_of_units(held_qty, held_cost, flt(self.quantity)),
				self.precision("cost_of_units_sold"),
			)
			self.realized_gain = flt(
				self.gross_amount - self.cost_of_units_sold, self.precision("realized_gain")
			)

			self.stock_transaction_tax = 0
			self.capital_gains_tax = 0
			if self.security_type == "Listed Stock":
				self.stock_transaction_tax = flt(
					self.gross_amount * self.get_rate("stock_transaction_tax_rate") / 100,
					self.precision("stock_transaction_tax"),
				)
			elif self.security_type == "Unlisted Stock":
				taxable_gain = self.gross_amount - flt(self.fees) - self.cost_of_units_sold
				self.capital_gains_tax = flt(
					max(taxable_gain, 0) * self.get_rate("capital_gains_tax_rate") / 100,
					self.precision("capital_gains_tax"),
				)

			self.net_cash_amount = flt(
				self.gross_amount - flt(self.fees) - self.stock_transaction_tax,
				self.precision("net_cash_amount"),
			)
			held_cost -= self.cost_of_units_sold
			held_qty -= flt(self.quantity)

		if held_qty <= QTY_EPSILON:
			held_qty, held_cost = 0, 0
		self.quantity_after = held_qty
		self.average_cost_after = (
			flt(held_cost / held_qty, self.precision("average_cost_after")) if held_qty else 0
		)

	def get_cost_added(self):
		if self.inv_settings.capitalize_purchase_fees:
			return flt(self.gross_amount + flt(self.fees))
		return flt(self.gross_amount)

	def calculate_income(self):
		if flt(self.income_amount) <= 0:
			frappe.throw(_("Gross Income must be more than zero"))
		settings_field = (
			"interest_final_tax_rate" if self.transaction_type == "Interest" else "dividend_final_tax_rate"
		)
		self.final_tax_rate = self.get_rate("final_tax_rate", settings_field)
		self.final_tax_amount = flt(
			flt(self.income_amount) * self.final_tax_rate / 100, self.precision("final_tax_amount")
		)
		self.net_cash_amount = flt(
			flt(self.income_amount) - self.final_tax_amount, self.precision("net_cash_amount")
		)

	def get_default_remarks(self):
		if self.transaction_type in TRADE_TYPES:
			return _("{0} {1} units of {2} at {3}").format(
				_(self.transaction_type), flt(self.quantity), self.security, flt(self.price)
			)
		return _("{0} on {1}").format(_(self.transaction_type), self.security)

	def validate_no_later_trades(self, action):
		later = get_later_trades(self)
		if later:
			frappe.throw(
				_(
					"Cannot {0} this transaction: {1} has later purchases or sales recorded ({2}). "
					"Average cost depends on the order of trades, so cancel the later ones first "
					"or enter trades in date order."
				).format(action, self.security, ", ".join(later[:5])),
				title=_("Later Trades Exist"),
			)

	# ------------------------------------------------------------------ ledger

	def make_gl_entries(self):
		s = self.inv_settings
		gl = []

		def add(account, debit=0, credit=0, against=None):
			if not flt(debit) and not flt(credit):
				return
			gl.append(
				self.get_gl_dict(
					{
						"account": account,
						"debit": flt(debit),
						"credit": flt(credit),
						"debit_in_account_currency": flt(debit),
						"credit_in_account_currency": flt(credit),
						"against": against,
						"cost_center": self.cost_center,
						"remarks": self.remarks,
					}
				)
			)

		if self.transaction_type == "Buy":
			add(s.investment_account, debit=self.get_cost_added(), against=self.cash_account)
			if not s.capitalize_purchase_fees:
				add(s.fees_account, debit=self.fees, against=self.cash_account)
			add(self.cash_account, credit=self.net_cash_amount, against=s.investment_account)

		elif self.transaction_type == "Sell":
			add(self.cash_account, debit=self.net_cash_amount, against=s.investment_account)
			add(s.fees_account, debit=self.fees, against=s.investment_account)
			add(
				s.stock_transaction_tax_account,
				debit=self.stock_transaction_tax,
				against=s.investment_account,
			)
			add(s.investment_account, credit=self.cost_of_units_sold, against=self.cash_account)
			if self.realized_gain > 0:
				add(s.realized_gain_account, credit=self.realized_gain, against=s.investment_account)
			else:
				add(s.realized_gain_account, debit=-self.realized_gain, against=s.investment_account)
			if self.capital_gains_tax:
				add(
					s.capital_gains_tax_account,
					debit=self.capital_gains_tax,
					against=s.capital_gains_tax_payable_account,
				)
				add(
					s.capital_gains_tax_payable_account,
					credit=self.capital_gains_tax,
					against=s.capital_gains_tax_account,
				)

		else:
			income_account = (
				s.interest_income_account
				if self.transaction_type == "Interest"
				else s.dividend_income_account
			)
			add(self.cash_account, debit=self.net_cash_amount, against=income_account)
			add(s.final_tax_account, debit=self.final_tax_amount, against=income_account)
			add(income_account, credit=self.income_amount, against=self.cash_account)

		make_gl_entries(gl, cancel=False, update_outstanding="No", merge_entries=False)


# ---------------------------------------------------------------------- position


def get_cost_of_units(held_qty, held_cost, qty):
	"""Weighted-average cost of `qty` units; selling everything takes the whole remaining cost."""
	if abs(held_qty - qty) <= QTY_EPSILON:
		return held_cost
	return held_cost / held_qty * qty if held_qty else 0


def _trades_query(company, security):
	it = frappe.qb.DocType("Investment Transaction")
	return (
		frappe.qb.from_(it)
		.select(it.name, it.transaction_type, it.quantity, it.gross_amount, it.fees, it.cost_of_units_sold)
		.where(
			(it.company == company)
			& (it.security == security)
			& (it.docstatus == 1)
			& (it.transaction_type.isin(TRADE_TYPES))
		)
		.orderby(it.posting_date)
		.orderby(it.creation)
	), it


def get_position(company, security, before=None, as_on_date=None):
	"""Return (quantity, total cost) held from submitted trades.

	`before`: a transaction; only trades ordered before it count (same date: earlier creation).
	`as_on_date`: only trades dated on or before it count.
	"""
	query, it = _trades_query(company, security)
	if before is not None:
		cond = it.posting_date < before.posting_date
		if before.get("creation"):
			cond = cond | ((it.posting_date == before.posting_date) & (it.creation < before.creation))
		else:
			cond = it.posting_date <= before.posting_date
		query = query.where(cond)
		if before.name:
			query = query.where(it.name != before.name)
	if as_on_date:
		query = query.where(it.posting_date <= as_on_date)

	capitalize = None
	qty, cost = 0.0, 0.0
	for row in query.run(as_dict=True):
		if row.transaction_type == "Buy":
			if capitalize is None:
				capitalize = frappe.get_cached_value(
					"Investment Settings", company, "capitalize_purchase_fees"
				)
			qty += flt(row.quantity)
			cost += flt(row.gross_amount) + (flt(row.fees) if capitalize else 0)
		else:
			qty -= flt(row.quantity)
			cost -= flt(row.cost_of_units_sold)
		if qty <= QTY_EPSILON:
			qty, cost = 0.0, 0.0
	return qty, cost


def get_later_trades(doc):
	it = frappe.qb.DocType("Investment Transaction")
	later = it.posting_date > doc.posting_date
	if doc.get("creation"):
		later = later | ((it.posting_date == doc.posting_date) & (it.creation > doc.creation))
	rows = (
		frappe.qb.from_(it)
		.select(it.name)
		.where(
			(it.company == doc.company)
			& (it.security == doc.security)
			& (it.docstatus == 1)
			& (it.name != doc.name)
			& (it.transaction_type.isin(TRADE_TYPES))
			& later
		)
		.orderby(it.posting_date)
	).run(pluck=True)
	return rows


def get_holdings(company, as_on_date):
	"""Return {security: (quantity, cost)} for every security with units held on the date."""
	securities = frappe.get_all(
		"Investment Transaction",
		filters={
			"company": company,
			"docstatus": 1,
			"transaction_type": ("in", TRADE_TYPES),
			"posting_date": ("<=", as_on_date),
		},
		pluck="security",
		distinct=True,
	)
	holdings = {}
	for security in securities:
		qty, cost = get_position(company, security, as_on_date=as_on_date)
		if qty > QTY_EPSILON:
			holdings[security] = (qty, cost)
	return holdings
