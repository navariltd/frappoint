# Copyright (c) 2026, Navari Ltd and contributors
# For license information, please see license.txt

"""A guest's rating of a hotel stay, or a customer's rating of a spa appointment.

Feedback arrives from three places: the public `/feedback` web form (opened from a one-time link
sent after the stay or the appointment), and the customer portal. Whatever the source, the
controller works out what the feedback is about from the stay or appointment itself, so a guest
can only ever rate the visit their link or login was for.

Reviews are private unless the guest agrees to publishing. A manager then approves or rejects
them; only approved reviews can appear on the portal (Service Appointment Settings > Show Reviews
on Portal).
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, formatdate, getdate, now_datetime

STAY = "Stay Reservation"
APPOINTMENT = "Service Appointment"

PRIVATE = "Private"
PENDING = "Pending"
APPROVED = "Approved"
REJECTED = "Rejected"

MODERATOR_ROLES = ("System Manager", "Service Manager", "Operations Manager", "Hospitality Manager")

STAY_RATINGS = ("room_rating", "cleanliness_rating", "staff_rating", "value_rating")
APPOINTMENT_RATINGS = ("provider_rating", "treatment_rating")
RATING_FIELDS = ("overall_rating", *STAY_RATINGS, *APPOINTMENT_RATINGS)


class GuestFeedback(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		cleanliness_rating: DF.Rating
		comments: DF.SmallText | None
		company: DF.Link | None
		customer: DF.Link | None
		display_name: DF.Data | None
		guest_name: DF.Data | None
		guest_profile: DF.Link | None
		naming_series: DF.Literal["FB-.YYYY.-.#####"]
		overall_rating: DF.Rating
		property: DF.Link | None
		provider_rating: DF.Rating
		publish_consent: DF.Check
		reference_doctype: DF.Literal["Stay Reservation", "Service Appointment"]
		reference_name: DF.DynamicLink
		review_status: DF.Literal["Private", "Pending", "Approved", "Rejected"]
		reviewed_by: DF.Link | None
		reviewed_on: DF.Datetime | None
		room_rating: DF.Rating
		service_provider: DF.Link | None
		service_type: DF.Link | None
		source: DF.Literal["Email", "SMS", "Portal"]
		staff_rating: DF.Rating
		subject: DF.Data | None
		treatment_rating: DF.Rating
		value_rating: DF.Rating
		visit_date: DF.Date | None
	# end: auto-generated types

	def validate(self):
		self.set_context()
		self.validate_ratings()
		self.validate_unique()
		self.set_display_name()
		if self.is_new():
			self.review_status = PENDING if self.publish_consent else PRIVATE
		elif not self.publish_consent:
			self.review_status = PRIVATE

	def set_context(self):
		"""Fill what the feedback is about from the reference, never from the submitted values."""
		if self.reference_doctype == STAY:
			context = stay_context(self.reference_name, self.guest_profile)
		elif self.reference_doctype == APPOINTMENT:
			context = appointment_context(self.reference_name)
		else:
			frappe.throw(_("Feedback can only be given on a hotel stay or a service appointment."))
		self.update(context)

	def validate_ratings(self):
		for fieldname in RATING_FIELDS:
			value = flt(self.get(fieldname))
			if value < 0 or value > 1:
				frappe.throw(
					_("{0} must be between 0 and 5 stars.").format(_(self.meta.get_label(fieldname)))
				)
		if not flt(self.overall_rating):
			frappe.throw(_("Please give an overall rating."))
		# Keep only the ratings that belong to this kind of visit.
		unused = APPOINTMENT_RATINGS if self.reference_doctype == STAY else STAY_RATINGS
		for fieldname in unused:
			self.set(fieldname, 0)

	def validate_unique(self):
		filters = {
			"reference_doctype": self.reference_doctype,
			"reference_name": self.reference_name,
			"name": ["!=", self.name or ""],
		}
		if self.reference_doctype == STAY:
			filters["guest_profile"] = self.guest_profile
		if frappe.db.exists("Guest Feedback", filters):
			frappe.throw(_("Feedback for this visit has already been given. Thank you."))

	def set_display_name(self):
		if self.publish_consent and not (self.display_name or "").strip():
			self.display_name = short_name(self.guest_name)

	@frappe.whitelist()
	def approve(self):
		set_review_status([self.name], APPROVED)
		self.reload()

	@frappe.whitelist()
	def reject(self):
		set_review_status([self.name], REJECTED)
		self.reload()


def stay_context(stay_name: str, guest_profile: str | None) -> dict:
	stay = frappe.db.get_value(
		STAY,
		stay_name,
		["name", "status", "property", "lead_guest", "arrival_date", "departure_date"],
		as_dict=True,
	)
	if not stay:
		frappe.throw(_("Stay {0} was not found.").format(stay_name))
	if stay.status != "Checked Out":
		frappe.throw(_("Feedback can be given once the stay has checked out."))

	guest_profile = guest_profile or stay.lead_guest
	if guest_profile != stay.lead_guest and not frappe.db.exists(
		"Stay Guest", {"stay_reservation": stay.name, "guest_profile": guest_profile}
	):
		frappe.throw(_("This guest was not on the stay."))

	prop = (
		frappe.db.get_value("Hotel Property", stay.property, ["property_name", "company"], as_dict=True) or {}
	)
	profile = (
		frappe.db.get_value("Guest Profile", guest_profile, ["full_name", "customer"], as_dict=True) or {}
	)
	property_name = prop.get("property_name") or stay.property
	return {
		"guest_profile": guest_profile,
		"customer": profile.get("customer"),
		"guest_name": profile.get("full_name"),
		"company": prop.get("company"),
		"property": stay.property,
		"service_type": None,
		"service_provider": None,
		"visit_date": stay.departure_date,
		"subject": _("Your stay at {0}, {1}").format(
			property_name, long_date_range(stay.arrival_date, stay.departure_date)
		),
	}


def appointment_context(appointment_name: str) -> dict:
	appointment = frappe.db.get_value(
		APPOINTMENT,
		appointment_name,
		[
			"name",
			"status",
			"docstatus",
			"company",
			"customer",
			"full_name",
			"appointment_type",
			"appointment_provider",
			"appointment_date",
		],
		as_dict=True,
	)
	if not appointment:
		frappe.throw(_("Appointment {0} was not found.").format(appointment_name))
	if appointment.status != "Completed":
		frappe.throw(_("Feedback can be given once the appointment is completed."))

	guest_name = appointment.full_name or frappe.db.get_value(
		"Customer", appointment.customer, "customer_name"
	)
	return {
		"guest_profile": None,
		"customer": appointment.customer,
		"guest_name": guest_name,
		"company": appointment.company,
		"property": None,
		"service_type": appointment.appointment_type,
		"service_provider": appointment.appointment_provider,
		"visit_date": appointment.appointment_date,
		"subject": _("Your {0} on {1}").format(
			appointment.appointment_type, long_date(appointment.appointment_date)
		),
	}


def ordinal(day: int) -> str:
	"""1 -> '1st', 2 -> '2nd', 11 -> '11th', 23 -> '23rd'."""
	if 11 <= day % 100 <= 13:
		return f"{day}th"
	return f"{day}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(day % 10, 'th')}"


def long_date(value, with_year: bool = True) -> str:
	"""'16th December, 2026', with the month name in the site's language."""
	date = getdate(value)
	text = f"{ordinal(date.day)} {formatdate(date, 'MMMM')}"
	return f"{text}, {date.year}" if with_year else text


def long_date_range(start, end) -> str:
	"""A stay's dates, without repeating what both ends share:
	'3rd to 5th December, 2026', '28th November to 2nd December, 2026', or both dates in full."""
	start, end = getdate(start), getdate(end)
	if (start.year, start.month) == (end.year, end.month):
		return _("{0} to {1}").format(ordinal(start.day), long_date(end))
	if start.year == end.year:
		return _("{0} to {1}").format(long_date(start, with_year=False), long_date(end))
	return _("{0} to {1}").format(long_date(start), long_date(end))


def short_name(full_name: str | None) -> str:
	"""'Jane Wanjiku Doe' -> 'Jane D.'; a single name stays as it is."""
	parts = (full_name or "").split()
	if not parts:
		return _("Guest")
	if len(parts) == 1:
		return parts[0]
	return f"{parts[0]} {parts[-1][0]}."


@frappe.whitelist()
def set_review_status(names: str | list[str], status: str) -> int:
	"""Approve or reject reviews. Only reviews the guest agreed to publish can be approved."""
	if status not in (APPROVED, REJECTED):
		frappe.throw(_("A review can only be approved or rejected."))
	if not set(MODERATOR_ROLES) & set(frappe.get_roles()):
		frappe.throw(_("Only managers can approve or reject reviews."), frappe.PermissionError)

	names = frappe.parse_json(names) if isinstance(names, str) else names
	changed = 0
	for name in names or []:
		doc = frappe.get_doc("Guest Feedback", name)
		doc.check_permission("write")
		if status == APPROVED and not doc.publish_consent:
			frappe.throw(_("{0}: the guest did not agree to publishing this review.").format(name))
		if doc.review_status == status:
			continue
		# Only the moderation fields change; the guest's answers and the visit stay as they are.
		doc.db_set(
			{"review_status": status, "reviewed_by": frappe.session.user, "reviewed_on": now_datetime()}
		)
		changed += 1
	return changed
