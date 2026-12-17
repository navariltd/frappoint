// Copyright (c) 2026, Navari Ltd and contributors
// For license information, please see license.txt

const STATUS_COLORS = { Private: "gray", Pending: "orange", Approved: "green", Rejected: "red" };
const MODERATOR_ROLES = [
	"System Manager",
	"Service Manager",
	"Operations Manager",
	"Hospitality Manager",
];

frappe.listview_settings["Guest Feedback"] = {
	add_fields: ["review_status"],
	get_indicator(doc) {
		return [
			__(doc.review_status),
			STATUS_COLORS[doc.review_status] || "gray",
			`review_status,=,${doc.review_status}`,
		];
	},
	onload(listview) {
		if (!MODERATOR_ROLES.some((role) => frappe.user.has_role(role))) return;
		const moderate = (status) => {
			const names = listview.get_checked_items(true);
			if (!names.length) return;
			frappe
				.xcall(
					"frappoint.frappoint.doctype.guest_feedback.guest_feedback.set_review_status",
					{
						names,
						status,
					}
				)
				.then(() => listview.refresh());
		};
		listview.page.add_actions_menu_item(__("Approve"), () => moderate("Approved"), false);
		listview.page.add_actions_menu_item(__("Reject"), () => moderate("Rejected"), false);
	},
};
