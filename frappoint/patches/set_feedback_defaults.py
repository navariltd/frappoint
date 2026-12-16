"""Give the new feedback settings their defaults on sites whose settings were already saved."""

import frappe

DEFAULTS = {
	"Service Appointment Settings": (
		"feedback_delay_hours",
		"feedback_channel",
		"feedback_link_valid_days",
		"feedback_subject",
		"feedback_message",
	),
	"Hospitality Settings": ("stay_feedback_link_valid_days",),
}


def execute():
	for doctype, fieldnames in DEFAULTS.items():
		meta = frappe.get_meta(doctype)
		for fieldname in fieldnames:
			field = meta.get_field(fieldname)
			if field and field.default and not frappe.db.get_single_value(doctype, fieldname):
				frappe.db.set_single_value(doctype, fieldname, field.default)
