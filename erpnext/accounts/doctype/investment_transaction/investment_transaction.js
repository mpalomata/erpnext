// Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt

frappe.ui.form.on("Investment Transaction", {
	setup(frm) {
		frm.set_query("cash_account", () => ({
			filters: { company: frm.doc.company, is_group: 0, account_type: ["in", ["Bank", "Cash"]] },
		}));
		frm.set_query("cost_center", () => ({ filters: { company: frm.doc.company, is_group: 0 } }));
		frm.set_query("security", () => ({ filters: { disabled: 0 } }));
	},

	refresh(frm) {
		if (frm.doc.docstatus > 0) {
			frm.add_custom_button(
				__("Ledger"),
				() => {
					frappe.route_options = {
						voucher_no: frm.doc.name,
						from_date: frm.doc.posting_date,
						to_date: frm.doc.posting_date,
						company: frm.doc.company,
						group_by: "Group by Voucher (Consolidated)",
					};
					frappe.set_route("query-report", "General Ledger");
				},
				__("View")
			);
		}
		frm.add_custom_button(
			__("Holdings"),
			() => {
				frappe.route_options = { company: frm.doc.company };
				frappe.set_route("query-report", "Investment Holdings");
			},
			__("View")
		);
	},
});
