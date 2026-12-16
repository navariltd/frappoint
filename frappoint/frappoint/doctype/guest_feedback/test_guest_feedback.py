# Copyright (c) 2026, Navari Ltd and contributors
# For license information, please see license.txt

"""Guest Feedback rules for appointments. Stay feedback is covered end to end in
`vuna_hospitality/tests/test_stay_feedback.py`."""

import unittest
from unittest.mock import patch

import frappe

from frappoint.frappoint.doctype.guest_feedback import guest_feedback
from frappoint.frappoint.doctype.guest_feedback.guest_feedback import set_review_status, short_name

APPOINTMENT = "FB-TEST-APPOINTMENT"


def context(**overrides):
	return {
		"guest_profile": None,
		"customer": None,
		"guest_name": "Amina Otieno",
		"company": None,
		"property": None,
		"service_type": None,
		"service_provider": None,
		"visit_date": "2026-12-01",
		"subject": "Your Massage on 01-12-2026",
		**overrides,
	}


class TestGuestFeedback(unittest.TestCase):
	# A plain TestCase: these tests need no fixtures, only a savepoint to roll back to.
	def setUp(self):
		frappe.db.savepoint("guest_feedback_test")
		patcher = patch.object(guest_feedback, "appointment_context", return_value=context())
		self.appointment_context = patcher.start()
		self.addCleanup(patcher.stop)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback(save_point="guest_feedback_test")

	def make(self, **values):
		doc = frappe.get_doc(
			{
				"doctype": "Guest Feedback",
				"reference_doctype": "Service Appointment",
				"reference_name": values.pop("reference_name", APPOINTMENT),
				"overall_rating": 0.8,
				**values,
			}
		)
		doc.flags.ignore_links = True
		return doc.insert(ignore_permissions=True)

	def test_context_comes_from_the_appointment_and_stay_ratings_are_dropped(self):
		doc = self.make(guest_name="Someone Else", customer="Other", room_rating=1, provider_rating=0.6)
		self.assertEqual((doc.guest_name, doc.customer), ("Amina Otieno", None))
		self.assertEqual((doc.room_rating, doc.provider_rating), (0, 0.6))
		self.assertEqual(doc.review_status, "Private")

	def test_one_feedback_per_appointment(self):
		self.make()
		with self.assertRaises(frappe.ValidationError):
			self.make()

	def test_ratings_must_be_given_and_in_range(self):
		for values in ({"overall_rating": 0}, {"overall_rating": 1.2}, {"provider_rating": -0.2}):
			with self.subTest(values=values), self.assertRaises(frappe.ValidationError):
				self.make(reference_name=f"{APPOINTMENT}-{len(str(values))}", **values)

	def test_consent_makes_it_pending_with_a_short_display_name(self):
		doc = self.make(publish_consent=1)
		self.assertEqual((doc.review_status, doc.display_name), ("Pending", "Amina O."))

	def test_only_managers_approve_and_only_consented_reviews(self):
		consented = self.make(publish_consent=1)
		private = self.make(reference_name=f"{APPOINTMENT}-2")
		with patch.object(guest_feedback.frappe, "get_roles", return_value=["Receptionist"]):
			with self.assertRaises(frappe.PermissionError):
				set_review_status([consented.name], "Approved")
		with self.assertRaises(frappe.ValidationError):
			set_review_status([private.name], "Approved")
		self.assertEqual(set_review_status([consented.name], "Approved"), 1)
		consented.reload()
		self.assertEqual((consented.review_status, consented.reviewed_by), ("Approved", "Administrator"))
		# Withdrawing consent makes the review private again.
		consented.publish_consent = 0
		consented.flags.ignore_links = True
		consented.save(ignore_permissions=True)
		self.assertEqual(consented.review_status, "Private")

	def test_short_name(self):
		self.assertEqual(short_name("Jane Wanjiku Doe"), "Jane D.")
		self.assertEqual(short_name("Jane"), "Jane")
		self.assertEqual(short_name(""), "Guest")


class TestLongDates(unittest.TestCase):
	def test_ordinals(self):
		self.assertEqual(
			[guest_feedback.ordinal(day) for day in (1, 2, 3, 4, 11, 12, 13, 21, 22, 23, 31)],
			["1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd", "23rd", "31st"],
		)

	def test_long_date_and_ranges(self):
		self.assertEqual(guest_feedback.long_date("2026-12-16"), "16th December, 2026")
		self.assertEqual(
			guest_feedback.long_date_range("2026-12-03", "2026-12-05"), "3rd to 5th December, 2026"
		)
		self.assertEqual(
			guest_feedback.long_date_range("2026-11-28", "2026-12-02"), "28th November to 2nd December, 2026"
		)
		self.assertEqual(
			guest_feedback.long_date_range("2026-12-30", "2027-01-02"),
			"30th December, 2026 to 2nd January, 2027",
		)
