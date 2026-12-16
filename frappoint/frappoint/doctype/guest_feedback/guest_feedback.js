// Copyright (c) 2026, Navari Ltd and contributors
// For license information, please see license.txt

const MODERATORS = [
	"System Manager",
	"Service Manager",
	"Operations Manager",
	"Hospitality Manager",
];

frappe.ui.form.on("Guest Feedback", {
	refresh(frm) {
		const canModerate = MODERATORS.some((role) => frappe.user.has_role(role));
		if (!canModerate || frm.is_new()) return;

		if (frm.doc.publish_consent && frm.doc.review_status !== "Approved") {
			frm.add_custom_button(__("Approve"), () =>
				frm.call("approve").then(() => frm.reload_doc())
			);
		}
		if (frm.doc.review_status !== "Rejected" && frm.doc.review_status !== "Private") {
			frm.add_custom_button(__("Reject"), () =>
				frm.call("reject").then(() => frm.reload_doc())
			);
		}
		if (!frm.doc.publish_consent) {
			frm.set_intro(
				__("The guest did not agree to publishing this review, so it stays private.")
			);
		}
	},
});
