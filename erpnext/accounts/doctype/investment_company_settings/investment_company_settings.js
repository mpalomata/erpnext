// Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt

frappe.ui.form.on("Investment Company Settings", {
	refresh(frm) {
		frm.add_custom_button(__("Reset to Defaults"), () =>
			frappe.confirm(__("Replace the list with the default hidden modules?"), () =>
				frm.call({ doc: frm.doc, method: "reset_to_defaults" }).then(() => frm.reload_doc())
			)
		);
	},
});
