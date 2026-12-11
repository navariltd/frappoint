// Copyright (c) 2026, Navari LTD and contributors
// For license information, please see license.txt

frappe.ui.form.on("Hospitality Settings", {
	refresh(frm) {
		// A sample hotel (and spa) to try the desks with (public/js/sample_data.js).
		frappoint.sample_data?.setup(frm, "Hotel and Services");
	},
});
