// Copyright (c) 2026, Navari LTD and contributors
// For license information, please see license.txt

frappe.query_reports["Group Block Pickup"] = {
	// Per block and room type: pickup against the allotment, the wash, and rooms still held.
	formatter(value, row, column, data, default_formatter) {
		let formatted = default_formatter(value, row, column, data);
		if (data && column.fieldname === "unpicked" && data.past_cutoff === __("Yes") && value) {
			formatted = `<span style="color: var(--red-600)">${formatted}</span>`;
		}
		return formatted;
	},
	filters: [
		{
			fieldname: "property",
			label: __("Property"),
			fieldtype: "Link",
			options: "Hotel Property",
			reqd: 1,
			get_query: () => ({ filters: { is_active: 1 } }),
		},
		{ fieldname: "from_date", label: __("From"), fieldtype: "Date" },
		{ fieldname: "to_date", label: __("To"), fieldtype: "Date" },
		{
			fieldname: "status",
			label: __("Status"),
			fieldtype: "Select",
			options: [
				"",
				"Inquiry",
				"Tentative",
				"Definite",
				"Released",
				"Actualized",
				"Cancelled",
			],
		},
		{
			fieldname: "past_cutoff_only",
			label: __("Past cutoff with rooms still held"),
			fieldtype: "Check",
		},
	],
};
