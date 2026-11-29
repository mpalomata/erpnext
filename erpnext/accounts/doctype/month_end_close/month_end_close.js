// Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt

// Reports and lists each step works from, opened with the close's company and month.
const MONTH_END_LINKS = [
	["3", __("Cash Receipts Journal"), "BIR Books of Accounts", { book: "Cash Receipts Journal" }],
	["3", __("Cash Disbursements Journal"), "BIR Books of Accounts", { book: "Cash Disbursements Journal" }],
	["3", __("Sales Journal"), "BIR Books of Accounts", { book: "Sales Journal" }],
	["3", __("Purchase Journal"), "BIR Books of Accounts", { book: "Purchase Journal" }],
	["3", __("General Journal"), "BIR Books of Accounts", { book: "General Journal" }],
	["4", __("General Ledger"), "BIR Books of Accounts", { book: "General Ledger" }],
	["5", __("Trial Balance"), "Trial Balance", {}],
	["6", __("Accounts Receivable"), "Accounts Receivable", {}],
	["6", __("Accounts Payable"), "Accounts Payable", {}],
	["6", __("Investment Holdings"), "Investment Holdings", {}],
	["10", __("Balance Sheet"), "Balance Sheet", {}],
	["10", __("Income Statement"), "Profit and Loss Statement", {}],
	["10", __("Cash Flow"), "Cash Flow", {}],
];

frappe.ui.form.on("Month End Close", {
	setup(frm) {
		frm.set_query("closing_account", () => ({
			filters: { company: frm.doc.company, root_type: "Equity", is_group: 0 },
		}));
		frm.set_query("reviewer", () => ({ query: "frappe.core.doctype.user.user.user_query" }));
		frm.set_query("correcting_entry", "discrepancies", () => ({
			filters: { company: frm.doc.company, docstatus: 1 },
		}));
	},

	refresh(frm) {
		frm.events.set_indicator(frm);
		frm.events.add_report_links(frm);
		if (frm.doc.docstatus !== 0 || frm.is_new()) return;

		const user = frappe.session.user;
		const is_reviewer =
			frappe.user.has_role("Accounts Manager") &&
			user !== frm.doc.prepared_by &&
			(!frm.doc.reviewer || frm.doc.reviewer === user);
		const call = (method, args) =>
			frm.call({ doc: frm.doc, method, args, freeze: true }).then((r) => {
				frm.reload_doc();
				return r;
			});

		frm.add_custom_button(__("Run Checks"), () =>
			call("run_checks").then((r) => {
				const failed = r.message || 0;
				frappe.show_alert({
					message: failed
						? __("{0} automatic checks need attention", [failed])
						: __("All automatic checks passed"),
					indicator: failed ? "orange" : "green",
				});
			})
		);

		if (
			is_reviewer &&
			["Ready for Review", "In Progress"].includes(frm.doc.status) &&
			!frm.doc.review_outcome
		) {
			frm.add_custom_button(
				__("Record Review"),
				() =>
					frappe.prompt(
						[
							{
								fieldname: "outcome",
								fieldtype: "Select",
								label: __("Outcome"),
								options: "No Errors Found\nErrors Found",
								reqd: 1,
							},
							{ fieldname: "notes", fieldtype: "Small Text", label: __("Review Notes") },
						],
						(v) => call("record_review", v),
						__("Supervisory Review (Step 8)"),
						__("Record")
					),
				__("Reviewer")
			);
		}

		if (is_reviewer && (frm.doc.discrepancies || []).some((d) => d.status === "Corrected")) {
			frm.add_custom_button(
				__("Approve Corrections"),
				() => call("approve_corrections"),
				__("Reviewer")
			);
		}

		if (frm.doc.post_closing_entries && frm.doc.review_outcome && !frm.doc.period_closing_voucher) {
			frm.add_custom_button(__("Post Closing Entries"), () =>
				frappe.confirm(
					__("Post a Period Closing Voucher moving {0}'s revenue and expense to {1}?", [
						frm.doc.period_name,
						frm.doc.closing_account,
					]),
					() => call("make_closing_entries")
				)
			);
		}
	},

	set_indicator(frm) {
		const colors = {
			"In Progress": "orange",
			"Ready for Review": "blue",
			Corrections: "red",
			Closing: "purple",
			"Ready to Sign Off": "green",
			Closed: "green",
			Cancelled: "gray",
		};
		if (frm.doc.status) frm.page.set_indicator(__(frm.doc.status), colors[frm.doc.status] || "gray");
	},

	add_report_links(frm) {
		if (!frm.doc.company || !frm.doc.from_date || frm.is_new()) return;
		const base = {
			company: frm.doc.company,
			from_date: frm.doc.from_date,
			to_date: frm.doc.to_date,
			period_start_date: frm.doc.from_date,
			period_end_date: frm.doc.to_date,
			report_date: frm.doc.to_date,
		};
		MONTH_END_LINKS.forEach(([step, label, report, extra]) => {
			frm.add_custom_button(
				`${step}. ${label}`,
				() => {
					frappe.route_options = { ...base, ...extra };
					frappe.set_route("query-report", report);
				},
				__("Books & Reports")
			);
		});
	},
});
