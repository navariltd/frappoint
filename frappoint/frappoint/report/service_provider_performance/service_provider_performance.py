# Copyright (c) 2026, Navari LTD and contributors
# For license information, please see license.txt

from decimal import Decimal

import frappe
from frappe import _
from frappe.utils import getdate


def execute(filters: dict | None = None):
	filters = frappe._dict(filters or {})
	validate_filters(filters)
	return get_columns(), get_data(filters)


def validate_filters(filters):
	for field, label in (("from_date", "From Date"), ("to_date", "To Date")):
		if not filters.get(field):
			frappe.throw(_("{0} is required").format(_(label)))
		filters[field] = getdate(filters[field])
	if filters.from_date > filters.to_date:
		frappe.throw(_("From Date cannot be after To Date"))


def get_columns() -> list[dict]:
	return [
		{
			"label": _("Service Provider"),
			"fieldname": "service_provider",
			"fieldtype": "Link",
			"options": "Service Provider",
			"width": 180,
		},
		{
			"label": _("Provider Name"),
			"fieldname": "provider_name",
			"fieldtype": "Data",
			"width": 200,
		},
		{
			"label": _("Confirmed Appointments"),
			"fieldname": "confirmed_appointments",
			"fieldtype": "Int",
			"width": 180,
		},
		{
			"label": _("Completed Appointments"),
			"fieldname": "completed_appointments",
			"fieldtype": "Int",
			"width": 180,
		},
		{
			"label": _("Currency"),
			"fieldname": "currency",
			"fieldtype": "Link",
			"options": "Currency",
			"width": 90,
		},
		{
			"label": _("Total Revenue"),
			"fieldname": "total_revenue",
			"fieldtype": "Currency",
			"options": "currency",
			"width": 180,
		},
		{
			"label": _("Average Rating"),
			"fieldname": "average_rating",
			"fieldtype": "Rating",
			"width": 140,
		},
		{
			"label": _("Ratings"),
			"fieldname": "ratings",
			"fieldtype": "Int",
			"width": 90,
		},
	]


def get_data(filters) -> list[dict]:
	"""Accrued revenue is discounted grand total, counted once per completed appointment.

	Use appointment dates and respect appointment permissions. Keep currencies separate
	and omit appointments without an assigned provider.
	"""
	conditions = {
		"status": ["in", ["Confirmed", "Completed"]],
		"docstatus": ["<", 2],
		"appointment_date": ["between", [filters.from_date, filters.to_date]],
		"appointment_provider": ["is", "set"],
	}
	if filters.get("company"):
		conditions["company"] = filters.company
	if filters.get("service_provider"):
		conditions["appointment_provider"] = filters.service_provider
	appointments = frappe.get_list(
		"Service Appointment",
		filters=conditions,
		fields=["appointment_provider", "service_provider_name", "status", "currency", "grand_total"],
		limit_page_length=0,
		order_by="appointment_provider asc, currency asc",
	)
	rows = {}
	for appointment in appointments:
		key = (appointment.appointment_provider, appointment.currency)
		if key not in rows:
			rows[key] = {
				"service_provider": key[0],
				"provider_name": appointment.service_provider_name or "",
				"currency": key[1],
				"confirmed_appointments": 0,
				"completed_appointments": 0,
				"total_revenue": Decimal("0"),
			}
		row = rows[key]
		if appointment.status == "Confirmed":
			row["confirmed_appointments"] += 1
		elif appointment.status == "Completed":
			row["completed_appointments"] += 1
			row["total_revenue"] += Decimal(str(appointment.grand_total or 0))
		if not row["provider_name"]:
			row["provider_name"] = appointment.service_provider_name or ""
	ratings = get_ratings(filters)
	for row in rows.values():
		row["total_revenue"] = float(row["total_revenue"])
		average, count = ratings.get(row["service_provider"], (0, 0))
		row["average_rating"] = average
		row["ratings"] = count
	return list(rows.values())


def get_ratings(filters) -> dict[str, tuple[float, int]]:
	"""Average overall rating (a 0-1 fraction, as Rating fields store it) and count per provider,
	from customers' feedback on appointments in the date range. Empty for users who can't read
	feedback."""
	if not frappe.has_permission("Guest Feedback", "read"):
		return {}
	conditions = {
		"reference_doctype": "Service Appointment",
		"visit_date": ["between", [filters.from_date, filters.to_date]],
		"service_provider": ["is", "set"],
	}
	if filters.get("company"):
		conditions["company"] = filters.company
	if filters.get("service_provider"):
		conditions["service_provider"] = filters.service_provider
	totals: dict[str, list[float]] = {}
	for feedback in frappe.get_list(
		"Guest Feedback",
		filters=conditions,
		fields=["service_provider", "overall_rating"],
		limit_page_length=0,
	):
		totals.setdefault(feedback.service_provider, []).append(float(feedback.overall_rating or 0))
	return {provider: (sum(values) / len(values), len(values)) for provider, values in totals.items()}
