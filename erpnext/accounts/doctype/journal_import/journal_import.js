// Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt

frappe.ui.form.on("Journal Import", {
	refresh(frm) {
		frm.add_custom_button(__("Download Template"), () => {
			window.open(
				"/api/method/erpnext.accounts.doctype.journal_import.journal_import.download_template"
			);
		});

		if (frm.is_new() || frm.doc.status === "Imported") {
			if (frm.doc.status === "Imported") {
				frm.add_custom_button(
					__("Journal Entries"),
					() => {
						const names = [...new Set(frm.doc.rows.map((r) => r.journal_entry).filter(Boolean))];
						frappe.set_route("List", "Journal Entry", { name: ["in", names] });
					},
					__("View")
				);
			}
			return;
		}

		if (frm.doc.import_file) {
			frm.add_custom_button(__("Check File"), () => {
				frm.call({
					doc: frm.doc,
					method: "check_file",
					freeze: true,
					freeze_message: __("Checking..."),
				}).then((r) => {
					frm.reload_doc();
					const problems = r.message || 0;
					frappe.show_alert({
						message: problems
							? __("{0} lines have problems", [problems])
							: __("No problems found. Ready to import."),
						indicator: problems ? "red" : "green",
					});
				});
			}).addClass(frm.doc.status === "Ready" ? "" : "btn-primary");
		}

		if (frm.doc.status === "Ready") {
			frm.add_custom_button(__("Import"), () => {
				frappe.confirm(
					__("Create {0} Journal Entries from {1} lines?", [
						frm.doc.entry_count,
						frm.doc.line_count,
					]),
					() =>
						frm
							.call({
								doc: frm.doc,
								method: "import_entries",
								freeze: true,
								freeze_message: __("Importing..."),
							})
							.then(() => frm.reload_doc())
				);
			}).addClass("btn-primary");
		}
	},

	import_file(frm) {
		if (frm.doc.import_file && !frm.is_new()) frm.save();
	},
});
