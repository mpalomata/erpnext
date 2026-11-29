// Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt

frappe.ui.form.on("Philippines Tax Settings", {
	setup(frm) {
		const ledger = (root_type) => () => ({
			filters: { company: frm.doc.company, is_group: 0, root_type: root_type },
		});
		frm.set_query("account", "output_vat_accounts", ledger("Liability"));
		frm.set_query("account", "input_vat_accounts", ledger("Asset"));
		frm.set_query("ewt_payable_account", ledger("Liability"));
		frm.set_query("cwt_receivable_account", ledger("Asset"));
	},
});
