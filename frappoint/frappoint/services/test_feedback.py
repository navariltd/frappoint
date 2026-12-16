"""Spa feedback requests, the portal feedback API and the published review figures."""

import unittest
from datetime import timedelta
from unittest.mock import MagicMock, patch

import frappe
from frappe.utils import now_datetime

from frappoint.frappoint.api import feedback as api
from frappoint.frappoint.services import feedback

REAL_GET_CACHED_DOC = frappe.get_cached_doc
REAL_GET_ALL = frappe.get_all


def settings(**overrides):
	return frappe._dict(
		{
			"request_feedback": 1,
			"feedback_delay_hours": 2,
			"feedback_channel": "Email and SMS",
			"feedback_link_valid_days": 14,
			"feedback_subject": "How was your visit?",
			"feedback_message": "Hi {{ customer_name }}, rate your {{ service }}: {{ feedback_url }}",
			**overrides,
		}
	)


def appointment(name, ended_hours_ago, email="a@example.com", mobile="0700000000"):
	ended = now_datetime() - timedelta(hours=ended_hours_ago)
	return frappe._dict(
		name=name,
		appointment_date=ended.date(),
		actual_end_time=ended.time().replace(microsecond=0),
		end_time=None,
		customer="C1",
		full_name="Amina Otieno",
		email=email,
		mobile_no=mobile,
		appointment_type="Massage",
		service_provider_name="Brian",
		company="Spa Co",
	)


class TestFeedbackRequests(unittest.TestCase):
	def run_job(self, config, appointments, link="https://spa.example/feedback/new?web_form_request_key=k"):
		mocks = {
			"get_cached_doc": patch.object(
				feedback.frappe,
				"get_cached_doc",
				side_effect=lambda doctype, *args, **kwargs: config
				if doctype == feedback.APPOINTMENT_SETTINGS
				else REAL_GET_CACHED_DOC(doctype, *args, **kwargs),
			),
			"get_all": patch.object(
				feedback.frappe,
				"get_all",
				side_effect=lambda doctype, *args, **kwargs: appointments
				if doctype == feedback.APPOINTMENT
				else REAL_GET_ALL(doctype, *args, **kwargs),
			),
			"link": patch.object(feedback, "feedback_link", return_value=link),
			"sendmail": patch.object(feedback.frappe, "sendmail"),
			"set_value": patch.object(feedback.frappe.db, "set_value"),
			"sms": patch("frappe.core.doctype.sms_settings.sms_settings.send_sms"),
		}
		started = {name: mock.start() for name, mock in mocks.items()}
		try:
			sent = feedback.request_appointment_feedback()
		finally:
			for mock in mocks.values():
				mock.stop()
		return sent, started

	def test_off_by_default(self):
		sent, mocks = self.run_job(settings(request_feedback=0), [appointment("A1", 5)])
		self.assertEqual(sent, 0)
		mocks["get_all"].assert_not_called()

	def test_sends_once_the_delay_has_passed_and_stamps_each_appointment(self):
		due, early, unreachable = (
			appointment("A1", 3),
			appointment("A2", 1),
			appointment("A3", 3, email=None, mobile=None),
		)
		sent, mocks = self.run_job(settings(), [due, early, unreachable])
		self.assertEqual(sent, 1)
		mocks["sendmail"].assert_called_once()
		self.assertIn(
			"rate your Massage: https://spa.example/feedback", mocks["sendmail"].call_args.kwargs["message"]
		)
		mocks["sms"].assert_called_once()
		self.assertEqual(mocks["sms"].call_args.args[0], ["0700000000"])
		# Asked once: the due and the unreachable appointment are stamped, the early one waits.
		stamped = [call.args[1] for call in mocks["set_value"].call_args_list]
		self.assertEqual(stamped, ["A1", "A3"])

	def test_no_message_when_feedback_was_already_given(self):
		sent, mocks = self.run_job(settings(), [appointment("A1", 3)], link=None)
		self.assertEqual(sent, 0)
		mocks["sendmail"].assert_not_called()


class TestPublishedReviews(unittest.TestCase):
	def test_average_in_stars_and_no_contact_details(self):
		with patch.object(feedback.frappe, "get_all", return_value=[0.8, 1, 0.6]) as query:
			self.assertEqual(feedback.published_rating(service_type="Massage"), {"average": 4.0, "count": 3})
		self.assertEqual(query.call_args.kwargs["filters"]["review_status"], "Approved")
		self.assertEqual(query.call_args.kwargs["filters"]["publish_consent"], 1)

		rows = [
			frappe._dict(
				display_name="Amina O.", overall_rating=0.9, comments="Great", visit_date="2026-12-01"
			)
		]
		with patch.object(feedback.frappe, "get_all", return_value=rows):
			review = feedback.published_reviews(service_type="Massage")[0]
		self.assertEqual(set(review), {"name", "rating", "comment", "month"})
		self.assertEqual((review["name"], review["rating"]), ("Amina O.", 4.5))

	def test_nothing_published_while_the_setting_is_off(self):
		with patch.object(feedback, "reviews_published", return_value=False):
			self.assertEqual(api.get_service_reviews("Massage"), {"enabled": False})
			self.assertEqual(api.get_provider_rating("P1"), {"enabled": False})


class TestPortalFeedback(unittest.TestCase):
	def own(self, row, user="customer@example.com", customer="C1"):
		with (
			patch.object(api.frappe, "session", MagicMock(user=user)),
			patch.object(
				api.frappe.db,
				"get_value",
				side_effect=lambda doctype, *args, **kwargs: customer if doctype == "Portal User" else row,
			),
		):
			return api._own_appointment("A1")

	def test_customers_rate_only_their_own_appointments(self):
		booked = frappe._dict(name="A1", owner="customer@example.com", customer="Walk-in", status="Completed")
		theirs = frappe._dict(name="A1", owner="desk@example.com", customer="C1", status="Completed")
		other = frappe._dict(name="A1", owner="desk@example.com", customer="C2", status="Completed")
		self.assertEqual(self.own(booked).name, "A1")
		self.assertEqual(self.own(theirs).name, "A1")
		with self.assertRaises(frappe.PermissionError):
			self.own(other)
		with self.assertRaises(frappe.PermissionError):
			self.own(booked, user="Guest")

	def test_stars_become_fractions(self):
		self.assertEqual(api._stars(4), 0.8)
		with self.assertRaises(frappe.ValidationError):
			api._stars(6)


class TestWebFormRouting(unittest.TestCase):
	def test_only_the_feedback_form_bypasses_the_payments_override(self):
		from frappoint.frappoint.api import web_form

		with (
			patch("frappe.website.doctype.web_form.web_form.accept") as frappe_accept,
			patch("payments.overrides.payment_webform.accept") as payments_accept,
		):
			web_form.accept(feedback.WEB_FORM, "{}", web_form_request_key="k")
			web_form.accept("addresses", "{}", docname="A1", for_payment="true", web_form_request_key="k")
		frappe_accept.assert_called_once_with(feedback.WEB_FORM, "{}", web_form_request_key="k")
		payments_accept.assert_called_once_with("addresses", "{}", docname="A1", for_payment="true")
