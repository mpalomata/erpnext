// Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt

frappe.ui.form.on("Month End Close", {
	refresh(frm) {
		if (frm.doc.docstatus !== 0 || frm.is_new()) return;

		frm.add_custom_button(__("Run Checks"), () => {
			frm.call({ doc: frm.doc, method: "run_checks", freeze: true }).then((r) => {
				frm.reload_doc();
				const failed = r.message || 0;
				frappe.show_alert({
					message: failed
						? __("{0} automatic checks need attention", [failed])
						: __("All automatic checks passed"),
					indicator: failed ? "orange" : "green",
				});
			});
		});

		if (!frm.doc.reviewed_by && frm.doc.prepared_by !== frappe.session.user) {
			frm.add_custom_button(__("Mark Reviewed"), () => {
				frappe.prompt(
					{ fieldname: "notes", fieldtype: "Small Text", label: __("Review Notes") },
					(values) =>
						frm
							.call({ doc: frm.doc, method: "mark_reviewed", args: { notes: values.notes } })
							.then(() => frm.reload_doc()),
					__("Review Month-End Close"),
					__("Mark Reviewed")
				);
			});
		}
	},
});
