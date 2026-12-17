"""Stay feedback: the After Stay link, the one-time web form, and what the feedback records."""

import json
from urllib.parse import parse_qs, urlparse

import frappe
from frappe.utils import add_to_date, now_datetime
from frappe.website.doctype.web_form.web_form import accept

from frappoint.frappoint.doctype.guest_feedback.guest_feedback import short_name
from frappoint.frappoint.services import feedback
from frappoint.vuna_hospitality.services import notifications
from frappoint.vuna_hospitality.services.front_desk import check_out
from frappoint.vuna_hospitality.tests.test_guest_communication_security import GuestCareTestCase

TEMPLATE = "HSP Test Stay Feedback"


def feedback_template() -> str:
	if not frappe.db.exists("Email Template", TEMPLATE):
		frappe.get_doc(
			{
				"doctype": "Email Template",
				"name": TEMPLATE,
				"subject": "How was {{ property.property_name }}?",
				"response": "Rate your stay: {{ feedback_url }}",
			}
		).insert(ignore_permissions=True)
	return TEMPLATE


def key_of(url: str) -> str:
	return parse_qs(urlparse(url).query)["web_form_request_key"][0]


def submit(key: str, **values) -> None:
	"""Submit the public form as a guest who isn't logged in."""
	frappe.set_user("Guest")
	try:
		accept(feedback.WEB_FORM, json.dumps({"overall_rating": 0.8, **values}), web_form_request_key=key)
	finally:
		frappe.set_user("Administrator")


class StayFeedbackTestCase(GuestCareTestCase):
	CODE = "SFB"

	def setUp(self):
		super().setUp()
		frappe.db.set_single_value("Hospitality Settings", "collect_stay_feedback", 1)
		frappe.db.set_single_value("Hospitality Settings", "stay_feedback_link_valid_days", 14)

	def checked_out_stay(self):
		stay = self.in_house_stay()
		check_out(stay.name, override_reason="Paid at the desk")
		return frappe.get_doc("Stay Reservation", stay.name)

	def after_stay_link(self, stay) -> str:
		rule = frappe._dict(channel="Email", email_template=feedback_template(), sms_message=None)
		recipient = notifications._profile_recipient(self.guest.name)
		return notifications.message_context(recipient, notifications._stay(stay.name), None, None, rule)[
			"feedback_url"
		]


class TestStayFeedbackLinks(StayFeedbackTestCase):
	def test_after_stay_messages_carry_a_link_only_when_asked_and_on(self):
		stay = self.checked_out_stay()
		url = self.after_stay_link(stay)
		self.assertIn("/feedback/new?web_form_request_key=", url)
		# The same guest gets the same unused link again.
		self.assertEqual(self.after_stay_link(stay), url)

		# A rule that doesn't use the link never creates one.
		plain = frappe._dict(channel="SMS", email_template=None, sms_message="Thanks {{ guest.first_name }}")
		recipient = notifications._profile_recipient(self.guest.name)
		context = notifications.message_context(recipient, notifications._stay(stay.name), None, None, plain)
		self.assertEqual(context["feedback_url"], "")

		frappe.db.set_single_value("Hospitality Settings", "collect_stay_feedback", 0)
		self.assertEqual(self.after_stay_link(stay), "")

	def test_no_link_before_check_out(self):
		stay = self.in_house_stay()
		self.assertEqual(self.after_stay_link(stay), "")

	def test_the_after_stay_email_includes_the_link(self):
		stay = self.checked_out_stay()
		rule = self.rule(notifications.AFTER_STAY, email_template=feedback_template())
		notifications.dispatch(notifications.AFTER_STAY, stay=stay.name, rule=rule)
		log = self.logs(rule=rule)[0]
		self.assertEqual(log.status, "Sent")
		content = frappe.db.get_value("Communication", log.communication, "content")
		self.assertIn("/feedback/new?web_form_request_key=", content)


class TestStayFeedbackForm(StayFeedbackTestCase):
	def test_the_form_records_the_stay_from_the_key_and_works_once(self):
		stay = self.checked_out_stay()
		key = key_of(self.after_stay_link(stay))
		other = self.confirmed_stay()

		# Values the guest could tamper with are replaced by the key's and the stay's.
		submit(
			key,
			reference_name=other.name,
			subject="Something else",
			room_rating=0.6,
			provider_rating=1,
			comments="Lovely view",
			publish_consent=1,
		)
		row = frappe.get_all(
			"Guest Feedback",
			filters={"reference_name": ["in", (stay.name, other.name)]},
			fields=["*"],
		)
		self.assertEqual(len(row), 1)
		row = row[0]
		self.assertEqual((row.reference_doctype, row.reference_name), ("Stay Reservation", stay.name))
		self.assertEqual(
			(row.guest_profile, row.property, row.source), (self.guest.name, self.prop.name, "Email")
		)
		self.assertEqual(row.visit_date, stay.departure_date)
		self.assertNotEqual(row.subject, "Something else")
		self.assertEqual((row.overall_rating, row.room_rating, row.provider_rating), (0.8, 0.6, 0))
		self.assertEqual((row.review_status, row.display_name), ("Pending", short_name(row.guest_name)))
		self.assertTrue(row.display_name.startswith("Wanjiku"))

		# The key is spent, and no new link is offered once the guest has answered.
		with self.assertRaises(frappe.exceptions.LinkExpired):
			submit(key)
		self.assertEqual(self.after_stay_link(stay), "")

	def test_an_expired_or_missing_key_is_refused(self):
		stay = self.checked_out_stay()
		key = key_of(self.after_stay_link(stay))
		frappe.db.set_value(
			"Web Form Request", {"key": key}, "expires_on", add_to_date(now_datetime(), days=-1)
		)
		with self.assertRaises(frappe.exceptions.LinkExpired):
			submit(key)
		with self.assertRaises(frappe.PermissionError):
			submit(None)
		self.assertFalse(frappe.db.exists("Guest Feedback", {"reference_name": stay.name}))

	def test_private_unless_the_guest_agrees_and_only_consented_reviews_are_approved(self):
		from frappoint.frappoint.doctype.guest_feedback.guest_feedback import set_review_status

		stay = self.checked_out_stay()
		submit(key_of(self.after_stay_link(stay)))
		name = frappe.db.get_value("Guest Feedback", {"reference_name": stay.name})
		self.assertEqual(frappe.db.get_value("Guest Feedback", name, "review_status"), "Private")
		with self.assertRaises(frappe.ValidationError):
			set_review_status([name], "Approved")

	def test_feedback_needs_a_checked_out_stay(self):
		stay = self.in_house_stay()
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc(
				{
					"doctype": "Guest Feedback",
					"reference_doctype": "Stay Reservation",
					"reference_name": stay.name,
					"overall_rating": 1,
				}
			).insert(ignore_permissions=True)
