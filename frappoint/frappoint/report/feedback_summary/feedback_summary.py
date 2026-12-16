# Copyright (c) 2026, Navari Ltd and contributors
# For license information, please see license.txt

"""Guest and customer feedback, grouped by month, property, service or service provider.

Averages are of the ratings guests actually gave: a rating left empty doesn't count as zero.
Ratings are shown as stars; Rating fields store them as fractions (0.8 = 4 of 5 stars).
"""

import frappe
from frappe import _
from frappe.utils import flt, getdate

GROUPS = {
	"Month": ("month", "Data", None),
	"Property": ("property", "Link", "Hotel Property"),
	"Service": ("service_type", "Link", "Service Type"),
	"Service Provider": ("service_provider", "Link", "Service Provider"),
}
RATINGS = (
	("overall_rating", "Overall"),
	("room_rating", "Room"),
	("cleanliness_rating", "Cleanliness"),
	("staff_rating", "Staff"),
	("value_rating", "Value for Money"),
	("provider_rating", "Service Provider"),
	("treatment_rating", "Treatment"),
)
# 4 stars and up, as a fraction.
SATISFIED = 0.8


def execute(filters: dict | None = None):
	filters = frappe._dict(filters or {})
	validate_filters(filters)
	return get_columns(filters), get_data(filters)


def validate_filters(filters):
	for field, label in (("from_date", "From Date"), ("to_date", "To Date")):
		if not filters.get(field):
			frappe.throw(_("{0} is required").format(_(label)))
		filters[field] = getdate(filters[field])
	if filters.from_date > filters.to_date:
		frappe.throw(_("From Date cannot be after To Date"))
	filters.group_by = filters.get("group_by") or "Month"
	if filters.group_by not in GROUPS:
		frappe.throw(_("Group By must be one of {0}").format(", ".join(GROUPS)))


def get_columns(filters) -> list[dict]:
	fieldname, fieldtype, options = GROUPS[filters.group_by]
	columns = [
		{
			"label": _(filters.group_by),
			"fieldname": fieldname,
			"fieldtype": fieldtype,
			"options": options,
			"width": 180,
		},
		{"label": _("Feedback"), "fieldname": "feedback_count", "fieldtype": "Int", "width": 100},
	]
	columns += [
		{"label": _(label), "fieldname": fieldname, "fieldtype": "Rating", "width": 130}
		for fieldname, label in RATINGS
		if fieldname_applies(fieldname, filters.get("feedback_on"))
	]
	columns += [
		{
			"label": _("4 Stars and Up"),
			"fieldname": "satisfied_percent",
			"fieldtype": "Percent",
			"width": 130,
		},
		{"label": _("Awaiting Review"), "fieldname": "pending_reviews", "fieldtype": "Int", "width": 130},
	]
	return columns


def fieldname_applies(fieldname: str, feedback_on: str | None) -> bool:
	stay_only = {"room_rating", "cleanliness_rating", "staff_rating", "value_rating"}
	appointment_only = {"provider_rating", "treatment_rating"}
	if feedback_on == "Stay Reservation":
		return fieldname not in appointment_only
	if feedback_on == "Service Appointment":
		return fieldname not in stay_only
	return True


def get_data(filters) -> list[dict]:
	conditions = {"visit_date": ["between", [filters.from_date, filters.to_date]]}
	for field in ("company", "property"):
		if filters.get(field):
			conditions[field] = filters[field]
	if filters.get("feedback_on"):
		conditions["reference_doctype"] = filters.feedback_on

	group_field = GROUPS[filters.group_by][0]
	if group_field != "month":
		conditions[group_field] = ["is", "set"]

	rows: dict[str, dict] = {}
	for feedback in frappe.get_list(
		"Guest Feedback",
		filters=conditions,
		fields=["visit_date", "property", "service_type", "service_provider", "review_status"]
		+ [fieldname for fieldname, _label in RATINGS],
		order_by="visit_date asc",
		limit_page_length=0,
	):
		key = (
			getdate(feedback.visit_date).strftime("%Y-%m")
			if group_field == "month"
			else feedback[group_field]
		)
		row = rows.setdefault(
			key, {group_field: key, "feedback_count": 0, "pending_reviews": 0, "_satisfied": 0, "_sums": {}}
		)
		row["feedback_count"] += 1
		row["pending_reviews"] += feedback.review_status == "Pending"
		row["_satisfied"] += flt(feedback.overall_rating) >= SATISFIED
		for fieldname, _label in RATINGS:
			value = flt(feedback.get(fieldname))
			if value:
				total, count = row["_sums"].get(fieldname, (0.0, 0))
				row["_sums"][fieldname] = (total + value, count + 1)

	data = []
	for row in rows.values():
		for fieldname, (total, count) in row.pop("_sums").items():
			row[fieldname] = total / count
		row["satisfied_percent"] = 100 * row.pop("_satisfied") / row["feedback_count"]
		data.append(row)
	return data
