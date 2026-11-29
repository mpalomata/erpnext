// Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt

frappe.listview_settings["Month End Close"] = {
	add_fields: ["status"],
	get_indicator(doc) {
		const colors = {
			"In Progress": "orange",
			"Ready for Review": "blue",
			Corrections: "red",
			Closing: "purple",
			"Ready to Sign Off": "green",
			Closed: "green",
			Cancelled: "gray",
		};
		return [__(doc.status), colors[doc.status] || "gray", `status,=,${doc.status}`];
	},
};
