"""Guest feedback: one-time links, spa feedback requests and published review figures.

A feedback link opens the public `/feedback` web form with a Frappe **Web Form Request** key.
The request carries the stay or appointment (and, for a stay, the guest) as `doc_values`, which
Frappe writes onto the new Guest Feedback on the server. The key works once and expires, so a
link can't be reused or pointed at someone else's visit.

Hotel links go out through the guest notification rules (`{{ feedback_url }}` in an After Stay
message). Spa links go out from `request_appointment_feedback()`, run hourly.
"""

import json
from datetime import datetime, timedelta
from urllib.parse import quote

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, flt, get_url, getdate, now_datetime, nowdate, to_timedelta

WEB_FORM = "guest-feedback"
FEEDBACK = "Guest Feedback"
STAY = "Stay Reservation"
APPOINTMENT = "Service Appointment"
APPOINTMENT_SETTINGS = "Service Appointment Settings"

# A newly switched-on request job looks back this far, so old appointments don't all get messages.
REQUEST_LOOKBACK_DAYS = 3
PUBLIC_REVIEW_LIMIT = 10


# --------------------------------------------------------------------------- links


def feedback_link(
	reference_doctype: str,
	reference_name: str,
	*,
	source: str,
	valid_days: int = 14,
	guest_profile: str | None = None,
) -> str | None:
	"""A one-time link to rate this stay (for this guest) or appointment.

	Returns None when the feedback was already given. An unused, unexpired link for the same
	visit and guest is reused, so sending a reminder doesn't create a second key.
	"""
	if has_feedback(reference_doctype, reference_name, guest_profile):
		return None

	doc_values = {"reference_doctype": reference_doctype, "reference_name": reference_name, "source": source}
	if guest_profile:
		doc_values["guest_profile"] = guest_profile
	doc_values_json = json.dumps(doc_values, sort_keys=True)

	key = frappe.db.get_value(
		"Web Form Request",
		{
			"web_form": WEB_FORM,
			"doc_values": doc_values_json,
			"first_used_on": ["is", "not set"],
			"expires_on": [">", now_datetime()],
		},
		"key",
	)
	if not key:
		request = frappe.get_doc(
			{
				"doctype": "Web Form Request",
				"web_form": WEB_FORM,
				"expires_on": add_to_date(now_datetime(), days=max(cint(valid_days), 1)),
				"doc_values": doc_values_json,
				"web_form_values": json.dumps(
					{
						"reference_doctype": reference_doctype,
						"subject": describe(reference_doctype, reference_name, guest_profile),
					}
				),
			}
		).insert(ignore_permissions=True)
		key = request.key
	return get_url(f"/feedback/new?web_form_request_key={quote(key, safe='')}")


def has_feedback(reference_doctype: str, reference_name: str, guest_profile: str | None = None) -> bool:
	filters = {"reference_doctype": reference_doctype, "reference_name": reference_name}
	if reference_doctype == STAY:
		filters["guest_profile"] = guest_profile
	return bool(frappe.db.exists(FEEDBACK, filters))


def describe(reference_doctype: str, reference_name: str, guest_profile: str | None = None) -> str:
	"""The line shown at the top of the form, such as "Your stay at Lakeside, 3 Dec to 5 Dec"."""
	from frappoint.frappoint.doctype.guest_feedback.guest_feedback import (
		appointment_context,
		stay_context,
	)

	if reference_doctype == STAY:
		return stay_context(reference_name, guest_profile)["subject"]
	return appointment_context(reference_name)["subject"]


# --------------------------------------------------------------------------- spa requests


def request_appointment_feedback() -> int:
	"""Hourly: send a feedback link for appointments completed at least the set delay ago.

	Each appointment is asked once (`feedback_requested_on`), whatever happens with the send.
	"""
	settings = frappe.get_cached_doc(APPOINTMENT_SETTINGS)
	if not settings.get("request_feedback"):
		return 0

	delay = timedelta(hours=cint(settings.feedback_delay_hours))
	now = now_datetime()
	sent = 0
	for appointment in frappe.get_all(
		APPOINTMENT,
		filters={
			"status": "Completed",
			"docstatus": 1,
			"feedback_requested_on": ["is", "not set"],
			"appointment_date": [">=", getdate(add_to_date(nowdate(), days=-REQUEST_LOOKBACK_DAYS))],
		},
		fields=[
			"name",
			"appointment_date",
			"actual_end_time",
			"end_time",
			"customer",
			"full_name",
			"email",
			"mobile_no",
			"appointment_type",
			"service_provider_name",
			"company",
		],
		order_by="appointment_date asc",
	):
		ended = _ended_at(appointment)
		if ended and now - ended < delay:
			continue
		try:
			if _send_request(appointment, settings):
				sent += 1
		except Exception:
			frappe.log_error(
				title=f"Feedback request {appointment.name}",
				reference_doctype=APPOINTMENT,
				reference_name=appointment.name,
			)
		frappe.db.set_value(
			APPOINTMENT, appointment.name, "feedback_requested_on", now, update_modified=False
		)
	return sent


def _ended_at(appointment) -> datetime | None:
	end_time = appointment.actual_end_time or appointment.end_time
	if not (appointment.appointment_date and end_time):
		return None
	return datetime.combine(getdate(appointment.appointment_date), datetime.min.time()) + to_timedelta(
		end_time
	)


def _send_request(appointment, settings) -> bool:
	channel = settings.feedback_channel or "Email"
	email = appointment.email if "Email" in channel else None
	mobile = appointment.mobile_no if "SMS" in channel else None
	if not (email or mobile):
		return False

	url = feedback_link(
		APPOINTMENT,
		appointment.name,
		source="SMS" if mobile and not email else "Email",
		valid_days=cint(settings.feedback_link_valid_days) or 14,
	)
	if not url:
		return False

	context = {
		"customer_name": appointment.full_name
		or frappe.db.get_value("Customer", appointment.customer, "customer_name"),
		"service": appointment.appointment_type,
		"provider": appointment.service_provider_name,
		"company": appointment.company,
		"appointment_date": frappe.format(appointment.appointment_date, "Date"),
		"feedback_url": url,
	}
	# The message is written by managers in Service Appointment Settings.
	message = (
		settings.feedback_message
		or frappe.get_meta(APPOINTMENT_SETTINGS).get_field("feedback_message").default
	)
	text = frappe.render_template(message, context)  # nosemgrep - template set up by managers
	if email:
		frappe.sendmail(
			recipients=[email],
			subject=settings.feedback_subject or _("How was your visit?"),
			message=text,
			reference_doctype=APPOINTMENT,
			reference_name=appointment.name,
		)
	if mobile:
		from frappe.core.doctype.sms_settings.sms_settings import send_sms

		send_sms([mobile], text)
	return True


# --------------------------------------------------------------------------- published reviews


def reviews_published() -> bool:
	return bool(cint(frappe.db.get_single_value(APPOINTMENT_SETTINGS, "show_reviews_on_portal")))


def published_rating(**filters) -> dict:
	"""Average (out of 5) and count of approved reviews matching `filters`."""
	ratings = frappe.get_all(
		FEEDBACK,
		filters={**filters, "review_status": "Approved", "publish_consent": 1},
		pluck="overall_rating",
	)
	if not ratings:
		return {"average": None, "count": 0}
	return {"average": round(sum(flt(r) for r in ratings) / len(ratings) * 5, 1), "count": len(ratings)}


def published_reviews(limit: int = PUBLIC_REVIEW_LIMIT, **filters) -> list[dict]:
	"""The latest approved reviews: display name, stars, comment and month. No contact details."""
	rows = frappe.get_all(
		FEEDBACK,
		filters={**filters, "review_status": "Approved", "publish_consent": 1},
		fields=["display_name", "overall_rating", "comments", "visit_date"],
		order_by="visit_date desc, creation desc",
		limit=limit,
	)
	return [
		{
			"name": row.display_name or _("Guest"),
			"rating": round(flt(row.overall_rating) * 5, 1),
			"comment": row.comments or "",
			"month": frappe.utils.formatdate(row.visit_date, "MMMM yyyy") if row.visit_date else "",
		}
		for row in rows
	]
