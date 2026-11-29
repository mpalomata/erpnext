// Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt

const INVESTMENT_ACCOUNT_ROOTS = {
	investment_account: ["Asset"],
	cash_account: ["Asset"],
	fees_account: ["Expense"],
	dividend_income_account: ["Income"],
	interest_income_account: ["Income"],
	realized_gain_account: ["Income", "Expense"],
	final_tax_account: ["Expense"],
	stock_transaction_tax_account: ["Expense"],
	capital_gains_tax_account: ["Expense"],
	capital_gains_tax_payable_account: ["Liability"],
};

frappe.ui.form.on("Investment Settings", {
	setup(frm) {
		Object.entries(INVESTMENT_ACCOUNT_ROOTS).forEach(([fieldname, roots]) => {
			frm.set_query(fieldname, () => {
				const filters = { company: frm.doc.company, is_group: 0, root_type: ["in", roots] };
				if (fieldname === "cash_account") filters.account_type = ["in", ["Bank", "Cash"]];
				return { filters };
			});
		});
		frm.set_query("cost_center", () => ({ filters: { company: frm.doc.company, is_group: 0 } }));
	},
});
