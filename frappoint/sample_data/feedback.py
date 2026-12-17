"""Sample guest feedback: ratings for some of the sample hotel's past stays and the spa's completed
appointments, a few of them approved for the portal. Seeded, so the same site gets the same
feedback. Every record is logged by the tracker, so Remove Sample Data deletes it."""

import random

import frappe
from frappe.utils import now_datetime

SEED = 20261214
STAY_COUNT = 8
APPOINTMENT_COUNT = 6

COMMENTS = (
	"Lovely room and very friendly staff.",
	"Breakfast was excellent. The room was a little noisy.",
	"Check-in was quick and the view was beautiful.",
	"Comfortable stay, we'll be back.",
	"Clean and quiet. The Wi-Fi was slow.",
	"",
)
SPA_COMMENTS = (
	"Very relaxing, exactly what I needed.",
	"Great therapist, firm pressure as I asked.",
	"Calm room and on time.",
	"",
)
NAMES = ("Sample A.", "Sample B.", "Sample C.", "Sample D.")


def _stars(rng, low=3, high=5) -> float:
	return rng.randint(low, high) / 5


def _approve(name: str) -> None:
	frappe.db.set_value(
		"Guest Feedback",
		name,
		{"review_status": "Approved", "reviewed_by": frappe.session.user, "reviewed_on": now_datetime()},
	)


def for_stays(property_name: str) -> int:
	rng = random.Random(SEED)
	stays = frappe.get_all(
		"Stay Reservation",
		filters={"property": property_name, "status": "Checked Out"},
		fields=["name", "lead_guest"],
		order_by="departure_date asc, name asc",
		limit=STAY_COUNT,
	)
	made = 0
	for index, stay in enumerate(stays):
		if not stay.lead_guest:
			continue
		consent = index % 2 == 0
		doc = frappe.get_doc(
			{
				"doctype": "Guest Feedback",
				"reference_doctype": "Stay Reservation",
				"reference_name": stay.name,
				"guest_profile": stay.lead_guest,
				"source": "Email",
				"overall_rating": _stars(rng, 2 if index == 3 else 3),
				"room_rating": _stars(rng),
				"cleanliness_rating": _stars(rng),
				"staff_rating": _stars(rng, 4),
				"value_rating": _stars(rng),
				"comments": rng.choice(COMMENTS),
				"publish_consent": consent,
			}
		).insert(ignore_permissions=True)
		if consent and index % 4 == 0:
			_approve(doc.name)
		made += 1
	return made


def for_appointments(company: str) -> int:
	rng = random.Random(SEED + 1)
	appointments = frappe.get_all(
		"Service Appointment",
		filters={"company": company, "status": "Completed", "docstatus": 1},
		pluck="name",
		order_by="appointment_date asc, name asc",
		limit=APPOINTMENT_COUNT,
	)
	made = 0
	for index, appointment in enumerate(appointments):
		consent = index != 2
		doc = frappe.get_doc(
			{
				"doctype": "Guest Feedback",
				"reference_doctype": "Service Appointment",
				"reference_name": appointment,
				"source": "Portal",
				"overall_rating": _stars(rng, 4),
				"provider_rating": _stars(rng, 4),
				"treatment_rating": _stars(rng),
				"comments": rng.choice(SPA_COMMENTS),
				"publish_consent": consent,
				"display_name": NAMES[index % len(NAMES)] if consent else None,
			}
		).insert(ignore_permissions=True)
		if consent and index < 3:
			_approve(doc.name)
		made += 1
	return made
