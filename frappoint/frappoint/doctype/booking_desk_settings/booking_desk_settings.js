// Copyright (c) 2026, Navari LTD and contributors
// For license information, please see license.txt

frappe.ui.form.on("Booking Desk Settings", {
	refresh(frm) {
		// Sample services to try the desk with (public/js/sample_data.js).
		frappoint.sample_data?.setup(frm, "Services");
	},
});
