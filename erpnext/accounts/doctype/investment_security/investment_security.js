// Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt

frappe.ui.form.on("Investment Security", {
	refresh(frm) {
		if (!frm.is_new()) {
			frm.add_custom_button(
				__("Transactions"),
				() => {
					frappe.set_route("List", "Investment Transaction", { security: frm.doc.name });
				},
				__("View")
			);
			frm.add_custom_button(
				__("Prices"),
				() => {
					frappe.set_route("List", "Investment Price", { security: frm.doc.name });
				},
				__("View")
			);
		}
	},
});
