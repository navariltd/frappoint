"""Customer portal feedback.

Logged-in customers rate their own completed appointments here. Anyone may read the published
figures (approved reviews the customer agreed to publish), and only while Service Appointment
Settings > Show Reviews on Portal is on.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt

from frappoint.frappoint.services import feedback

APPOINTMENT = "Service Appointment"


def _own_appointment(appointment: str) -> frappe._dict:
	"""The appointment, if the logged-in portal user booked it or is its customer."""
	if frappe.session.user == "Guest":
		raise frappe.PermissionError(_("Please log in to rate your appointment."))
	row = frappe.db.get_value(APPOINTMENT, appointment, ["name", "owner", "customer", "status"], as_dict=True)
	if row and row.owner == frappe.session.user:
		return row
	# The customer the portal user belongs to (as `api.user.get_logged_in_customer` finds it, without the
	# contact details, which a portal user may not be allowed to read).
	customer = frappe.db.get_value("Portal User", {"user": frappe.session.user}, "parent")
	if not row or not customer or row.customer != customer:
		raise frappe.PermissionError(_("You can only rate your own appointments."))
	return row


def _stars(value) -> float:
	"""Stars (0 to 5) as the fraction a Rating field stores."""
	stars = flt(value)
	if stars < 0 or stars > 5:
		frappe.throw(_("Ratings are from 1 to 5 stars."))
	return stars / 5


@frappe.whitelist(methods=["POST"])
def submit_appointment_feedback(
	appointment: str,
	overall: float,
	provider: float | None = None,
	treatment: float | None = None,
	comments: str | None = None,
	publish_consent: int = 0,
	display_name: str | None = None,
) -> dict:
	row = _own_appointment(appointment)
	doc = frappe.get_doc(
		{
			"doctype": feedback.FEEDBACK,
			"reference_doctype": APPOINTMENT,
			"reference_name": row.name,
			"source": "Portal",
			"overall_rating": _stars(overall),
			"provider_rating": _stars(provider) if provider else 0,
			"treatment_rating": _stars(treatment) if treatment else 0,
			"comments": (comments or "").strip()[:2000],
			"publish_consent": 1 if cint(publish_consent) else 0,
			"display_name": (display_name or "").strip()[:60],
		}
	)
	doc.insert(ignore_permissions=True)
	return _summary(doc)


@frappe.whitelist()
def get_my_feedback(appointment: str) -> dict | None:
	row = _own_appointment(appointment)
	name = frappe.db.get_value(
		feedback.FEEDBACK, {"reference_doctype": APPOINTMENT, "reference_name": row.name}, "name"
	)
	return _summary(frappe.get_doc(feedback.FEEDBACK, name)) if name else None


def _summary(doc) -> dict:
	return {
		"overall": round(flt(doc.overall_rating) * 5, 1),
		"provider": round(flt(doc.provider_rating) * 5, 1),
		"treatment": round(flt(doc.treatment_rating) * 5, 1),
		"comments": doc.comments or "",
		"publish_consent": cint(doc.publish_consent),
		"review_status": doc.review_status,
		"submitted_on": doc.creation,
	}


# Public on purpose: the portal's service pages show reviews to visitors who aren't logged in.
# Read-only, and only approved reviews the guest agreed to publish, without contact details.
@frappe.whitelist(allow_guest=True)  # nosemgrep: guest-whitelisted-method
def get_service_reviews(service_type: str) -> dict:
	"""Published rating and latest reviews for a service, for its portal page."""
	if not feedback.reviews_published():
		return {"enabled": False}
	return {
		"enabled": True,
		**feedback.published_rating(service_type=service_type),
		"reviews": feedback.published_reviews(service_type=service_type),
	}


# Public on purpose, like get_service_reviews: an average and a count of approved reviews.
@frappe.whitelist(allow_guest=True)  # nosemgrep: guest-whitelisted-method
def get_provider_rating(provider: str) -> dict:
	"""Published average rating for a service provider."""
	if not feedback.reviews_published():
		return {"enabled": False}
	return {"enabled": True, **feedback.published_rating(service_provider=provider)}
