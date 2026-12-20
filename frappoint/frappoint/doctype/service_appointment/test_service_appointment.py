# Copyright (c) 2025, Navari LTD and Contributors
# See license.txt

from datetime import date, datetime, time
from types import MethodType, SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

import frappe

from frappoint.frappoint.doctype.service_appointment.service_appointment import (
	ServiceAppointment,
	cancel_appointment,
)
from frappoint.frappoint.doctype.service_provider_appointment_slot import (
	service_provider_appointment_slot as slot_module,
)

SERVICE_APPOINTMENT_MODULE = "frappoint.frappoint.doctype.service_appointment.service_appointment"


class TestServiceAppointment(TestCase):
	def test_direct_submit_of_couple_member_is_rejected(self):
		appointment = SimpleNamespace(
			couple_appointment_id="APT-SECONDARY",
			flags=SimpleNamespace(),
		)
		with (
			patch(
				"frappoint.frappoint.doctype.service_appointment.service_appointment._",
				side_effect=lambda message: message,
			),
			patch.object(frappe, "throw", side_effect=frappe.ValidationError),
		):
			with self.assertRaises(frappe.ValidationError):
				ServiceAppointment.before_submit(appointment)

	def test_couple_confirmation_savepoint_precedes_first_submit(self):
		events = []

		def submit_primary():
			events.append("primary_submit")
			raise RuntimeError("linked submit failed")

		primary = SimpleNamespace(
			name="APT-PRIMARY",
			couple_appointment_id="APT-SECONDARY",
			is_primary_in_couple=1,
			docstatus=0,
			status="Open",
			flags=SimpleNamespace(),
			submit=submit_primary,
		)
		secondary = SimpleNamespace(
			name="APT-SECONDARY",
			couple_appointment_id="APT-PRIMARY",
			is_primary_in_couple=0,
			docstatus=0,
			status="Open",
			flags=SimpleNamespace(),
		)
		caller = SimpleNamespace(name=primary.name, couple_appointment_id=secondary.name)
		database = SimpleNamespace(
			savepoint=lambda name: events.append(("savepoint", name)),
			sql=lambda *args, **kwargs: events.append("appointment_locks"),
			rollback=MagicMock(),
		)

		with (
			patch.object(frappe, "db", database),
			patch.object(
				frappe,
				"get_doc",
				side_effect=lambda doctype, name: {
					primary.name: primary,
					secondary.name: secondary,
				}[name],
			),
		):
			with self.assertRaisesRegex(RuntimeError, "linked submit failed"):
				ServiceAppointment._confirm_couple_appointments(caller, savepoint="outer_pair_submit")

		self.assertEqual(
			events[:3],
			[("savepoint", "outer_pair_submit"), "appointment_locks", "primary_submit"],
		)
		database.rollback.assert_called_once_with(save_point="outer_pair_submit")

	def test_pair_insert_can_defer_calendar_and_resource_side_effects(self):
		appointment = SimpleNamespace(
			flags=SimpleNamespace(skip_calendar_event=True, skip_resource_allocation=True),
			insert_calendar_event=MagicMock(),
			sync_resource_allocations=MagicMock(),
		)

		ServiceAppointment.after_insert(appointment)

		appointment.insert_calendar_event.assert_not_called()
		appointment.sync_resource_allocations.assert_not_called()

	def test_couple_configuration_allows_same_unit_with_individual_end_times_and_providers(
		self,
	):
		appointment = SimpleNamespace(
			name="APT-PRIMARY",
			booking_id="BOOKING-1",
			appointment_date=date(2026, 8, 10),
			start_time=time(9),
			end_time=time(9, 45),
			appointment_provider="PROVIDER-1",
			service_unit="ROOM-1",
			couple_appointment_id="APT-SECONDARY",
			is_primary_in_couple=1,
			flags=SimpleNamespace(skip_couple_validation=False),
		)
		linked = frappe._dict(
			name="APT-SECONDARY",
			booking_id="BOOKING-1",
			appointment_date=date(2026, 8, 10),
			start_time=time(9),
			appointment_provider="PROVIDER-2",
			service_unit="ROOM-1",
			couple_appointment_id="APT-PRIMARY",
			is_primary_in_couple=0,
			docstatus=0,
		)

		with (
			patch.object(
				frappe,
				"db",
				SimpleNamespace(
					get_value=lambda doctype, *args, **kwargs: linked
					if doctype == "Service Appointment"
					else frappe._dict(allow_overlap=1, capacity=2)
				),
			),
		):
			ServiceAppointment.validate_couple_configuration(appointment)

	def test_couple_configuration_rejects_non_overlapping_shared_unit(self):
		appointment = SimpleNamespace(
			name="APT-PRIMARY",
			booking_id="BOOKING-1",
			appointment_date=date(2026, 8, 10),
			start_time=time(9),
			appointment_provider="PROVIDER-1",
			service_unit="ROOM-1",
			couple_appointment_id="APT-SECONDARY",
			is_primary_in_couple=1,
			flags=SimpleNamespace(skip_couple_validation=False),
		)
		linked = frappe._dict(
			name="APT-SECONDARY",
			booking_id="BOOKING-1",
			appointment_date=date(2026, 8, 10),
			start_time=time(9),
			appointment_provider="PROVIDER-2",
			service_unit="ROOM-1",
			couple_appointment_id="APT-PRIMARY",
			is_primary_in_couple=0,
			docstatus=0,
		)

		def get_value(doctype, *args, **kwargs):
			if doctype == "Service Appointment":
				return linked
			return frappe._dict(allow_overlap=0, capacity=2)

		with (
			patch.object(frappe, "db", SimpleNamespace(get_value=get_value)),
			patch(
				"frappoint.frappoint.doctype.service_appointment.service_appointment._",
				side_effect=lambda message: message,
			),
			patch.object(frappe, "throw", side_effect=frappe.ValidationError),
		):
			with self.assertRaises(frappe.ValidationError):
				ServiceAppointment.validate_couple_configuration(appointment)

	def test_allocation_payload_reserves_each_services_buffer_envelope(self):
		appointment = SimpleNamespace(
			appointment_provider="PROVIDER-1",
			appointment_date=date(2026, 8, 10),
			start_time=time(9, 10),
			end_time=time(9, 55),
			service_unit="ROOM-1",
			couple_appointment_id=None,
		)
		appointment._get_buffer_minutes = lambda: (10, 5)

		with patch(f"{SERVICE_APPOINTMENT_MODULE}.get_solo_unit_consumption", return_value=1.0):
			allocations = ServiceAppointment._build_allocation_payloads(appointment)

		self.assertEqual(len(allocations), 2)
		for allocation in allocations:
			self.assertEqual(allocation["start_time"], "09:00:00")
			self.assertEqual(allocation["end_time"], "10:00:00")
			self.assertEqual(allocation["appointment_start_time"], time(9, 10))
			self.assertEqual(allocation["appointment_end_time"], time(9, 55))

	def _allocation_appointment(self, couple_appointment_id=None):
		appointment = SimpleNamespace(
			appointment_provider="PROVIDER-1",
			appointment_date=date(2026, 8, 10),
			start_time=time(10),
			end_time=time(12),
			service_unit="MAISHA",
			couple_appointment_id=couple_appointment_id,
		)
		appointment._get_buffer_minutes = lambda: (0, 0)
		return appointment

	def _consumed_by_resource(self, allocations):
		return {row["resource_type"]: row["capacity_consumed"] for row in allocations}

	def test_solo_appointment_reserves_whole_couples_only_unit(self):
		appointment = self._allocation_appointment()

		with patch(
			f"{SERVICE_APPOINTMENT_MODULE}.get_solo_unit_consumption", return_value=2.0
		) as consumption:
			allocations = ServiceAppointment._build_allocation_payloads(appointment)

		consumption.assert_called_once_with("MAISHA")
		self.assertEqual(
			self._consumed_by_resource(allocations),
			{"Service Provider": 1.0, "Service Unit": 2.0},
		)

	def test_couple_leg_reserves_one_place_in_couples_only_unit(self):
		appointment = self._allocation_appointment(couple_appointment_id="APT-PARTNER")

		with patch(
			f"{SERVICE_APPOINTMENT_MODULE}.get_solo_unit_consumption", return_value=2.0
		) as consumption:
			allocations = ServiceAppointment._build_allocation_payloads(appointment)

		consumption.assert_not_called()
		self.assertEqual(
			self._consumed_by_resource(allocations),
			{"Service Provider": 1.0, "Service Unit": 1.0},
		)

	def _check_unit_capacity(self, unit, existing_count, **kwargs):
		db = SimpleNamespace(
			get_value=MagicMock(return_value=frappe._dict(unit)),
			count=MagicMock(return_value=existing_count),
		)
		with (
			patch.object(slot_module.frappe, "db", db),
			patch.object(slot_module.frappe, "get_doc") as get_doc,
		):
			result = slot_module.check_service_unit_capacity(
				"MAISHA",
				date(2026, 11, 8),
				time(10),
				time(12),
				"Siyara Spa Ritual",
				1,
				**kwargs,
			)
		# Capacity must come from the Service Unit only, never from Service Type rows.
		get_doc.assert_not_called()
		return result

	def test_unit_capacity_check_uses_service_unit_capacity_when_overlap_allowed(self):
		unit = {"capacity": 2, "allow_overlap": 1}
		self.assertTrue(self._check_unit_capacity(unit, existing_count=1))
		self.assertFalse(self._check_unit_capacity(unit, existing_count=2))

	def test_unit_capacity_check_is_single_occupancy_without_overlap(self):
		unit = {"capacity": 2, "allow_overlap": 0}
		self.assertTrue(self._check_unit_capacity(unit, existing_count=0))
		self.assertFalse(self._check_unit_capacity(unit, existing_count=1))

	def test_exclusive_unit_capacity_check_requires_empty_unit(self):
		unit = {"capacity": 2, "allow_overlap": 1}
		self.assertTrue(self._check_unit_capacity(unit, existing_count=0, exclusive=True))
		self.assertFalse(self._check_unit_capacity(unit, existing_count=1, exclusive=True))

	def test_cancelling_appointment_with_submitted_payment_shows_actionable_message(
		self,
	):
		appointment = SimpleNamespace(name="TEST-APPOINTMENT", docstatus=1, status="Confirmed")

		with (
			patch.object(frappe, "get_doc", return_value=appointment),
			patch.object(frappe, "db", SimpleNamespace(exists=lambda *args, **kwargs: "PAY-0001")),
			patch(
				"frappoint.frappoint.doctype.service_appointment.service_appointment._",
				side_effect=lambda message: message,
			),
			patch.object(frappe, "throw", side_effect=frappe.ValidationError) as throw,
		):
			with self.assertRaises(frappe.ValidationError):
				cancel_appointment("TEST-APPOINTMENT")

		throw.assert_called_once_with(
			"This appointment has a submitted payment and cannot be cancelled. "
			"Cancel the linked payment from the Desk first, then cancel the appointment."
		)

	def _validate_schedule(
		self, appointment, allow_past_booking, max_past_days=0, now=None, website_user=False
	):
		"""Run the date check, with "now" at 2025-01-01 00:00 by default; return the frappe.throw mock."""
		with (
			patch.object(
				frappe,
				"get_cached_doc",
				return_value=SimpleNamespace(
					allow_past_booking=allow_past_booking, max_past_days=max_past_days
				),
			),
			patch(
				f"{SERVICE_APPOINTMENT_MODULE}.now_datetime",
				return_value=now or datetime(2025, 1, 1),
			),
			patch(f"{SERVICE_APPOINTMENT_MODULE}._", side_effect=lambda message: message),
			patch(f"{SERVICE_APPOINTMENT_MODULE}.formatdate", side_effect=str),
			patch(f"{SERVICE_APPOINTMENT_MODULE}.is_website_user", return_value=website_user),
			patch.object(frappe, "throw", side_effect=frappe.ValidationError) as throw,
		):
			try:
				ServiceAppointment.validate_appointment_date_and_times(appointment)
			except frappe.ValidationError:
				pass
		return throw

	def _new_appointment(self, appointment_date, start_time=time(9)):
		return SimpleNamespace(
			appointment_date=appointment_date,
			start_time=start_time,
			end_time=time(start_time.hour + 1),
			is_new=lambda: True,
		)

	def _saved_appointment(self, appointment_date, saved_date, start_time=time(9), saved_start=time(9)):
		before = SimpleNamespace(appointment_date=saved_date, start_time=saved_start)
		return SimpleNamespace(
			appointment_date=appointment_date,
			start_time=start_time,
			end_time=time(start_time.hour + 1),
			is_new=lambda: False,
			get_doc_before_save=lambda: before,
		)

	def test_past_appointment_is_allowed_when_enabled_in_settings(self):
		throw = self._validate_schedule(
			self._new_appointment(date(2024, 12, 30)), allow_past_booking=1, max_past_days=7
		)

		throw.assert_not_called()

	def test_past_appointment_is_rejected_when_disabled_in_settings(self):
		throw = self._validate_schedule(self._new_appointment(date(2020, 1, 1)), allow_past_booking=0)

		throw.assert_called_once_with("You cannot schedule an appointment in the past")

	def test_past_appointment_on_the_earliest_allowed_date_is_accepted(self):
		throw = self._validate_schedule(
			self._new_appointment(date(2024, 12, 25)), allow_past_booking=1, max_past_days=7
		)

		throw.assert_not_called()

	def test_past_appointment_before_the_max_past_days_window_is_rejected(self):
		throw = self._validate_schedule(
			self._new_appointment(date(2024, 12, 24)), allow_past_booking=1, max_past_days=7
		)

		throw.assert_called_once_with(
			"You cannot schedule an appointment more than 7 days in the past. "
			"The earliest date allowed is 2024-12-25."
		)

	def test_zero_max_past_days_allows_only_earlier_today(self):
		noon = datetime(2025, 1, 1, 12)
		earlier_today = self._new_appointment(date(2025, 1, 1), start_time=time(9))
		yesterday = self._new_appointment(date(2024, 12, 31))

		today_throw = self._validate_schedule(earlier_today, allow_past_booking=1, max_past_days=0, now=noon)
		yesterday_throw = self._validate_schedule(yesterday, allow_past_booking=1, max_past_days=0, now=noon)

		today_throw.assert_not_called()
		yesterday_throw.assert_called_once()

	def test_moving_a_saved_appointment_before_the_window_is_rejected(self):
		appointment = self._saved_appointment(date(2024, 12, 1), saved_date=date(2024, 12, 30))

		throw = self._validate_schedule(appointment, allow_past_booking=1, max_past_days=7)

		throw.assert_called_once()

	def test_editing_an_appointment_that_aged_past_the_window_is_allowed(self):
		appointment = self._saved_appointment(date(2024, 12, 1), saved_date=date(2024, 12, 1))

		throw = self._validate_schedule(appointment, allow_past_booking=1, max_past_days=7)

		throw.assert_not_called()

	def test_changing_only_the_start_time_counts_as_a_move(self):
		appointment = self._saved_appointment(
			date(2024, 12, 1), saved_date=date(2024, 12, 1), start_time=time(10)
		)

		throw = self._validate_schedule(appointment, allow_past_booking=1, max_past_days=7)

		throw.assert_called_once()

	def test_portal_user_cannot_book_in_the_past_even_when_enabled(self):
		throw = self._validate_schedule(
			self._new_appointment(date(2024, 12, 30)),
			allow_past_booking=1,
			max_past_days=7,
			website_user=True,
		)

		throw.assert_called_once_with("You cannot schedule an appointment in the past")

	def test_editing_an_appointment_whose_time_has_passed_is_allowed_when_disabled(self):
		appointment = self._saved_appointment(date(2024, 12, 30), saved_date=date(2024, 12, 30))

		throw = self._validate_schedule(appointment, allow_past_booking=0)

		throw.assert_not_called()

	def test_moving_an_appointment_into_the_past_is_rejected_when_disabled(self):
		appointment = self._saved_appointment(date(2024, 12, 30), saved_date=date(2025, 1, 5))

		throw = self._validate_schedule(appointment, allow_past_booking=0)

		throw.assert_called_once_with("You cannot schedule an appointment in the past")

	def test_recalculate_outstanding_subtracts_payments_and_appointment_discount(self):
		appointment = SimpleNamespace(
			name="TEST-APPOINTMENT",
			booking_id=None,
			total_amount=100,
			discount_amount=10,
		)
		appointment.get_discount_amount_for_outstanding = MethodType(
			ServiceAppointment.get_discount_amount_for_outstanding, appointment
		)

		def get_value(doctype, *args, **kwargs):
			return 30 if doctype == "Service Appointment Payment Reference" else 20

		with patch.object(frappe, "db", SimpleNamespace(get_value=get_value)):
			ServiceAppointment.recalculate_outstanding_from_payments(appointment)

		self.assertEqual(appointment.outstanding_amount, 40)

	def test_recalculate_outstanding_includes_booking_coupon_share(self):
		appointment = SimpleNamespace(
			name="TEST-APPOINTMENT",
			booking_id="TEST-BOOKING",
			total_amount=100,
			discount_amount=0,
		)
		appointment.get_discount_amount_for_outstanding = MethodType(
			ServiceAppointment.get_discount_amount_for_outstanding, appointment
		)

		def get_value(doctype, *args, **kwargs):
			if doctype == "Service Appointment Payment Reference":
				return 40
			if doctype == "Service Appointment Payment":
				return 0
			if doctype == "Service Booking":
				return frappe._dict(
					booking_discount_amount=40,
					subtotal=200,
					appointment_discount_total=0,
				)
			return None

		with patch.object(frappe, "db", SimpleNamespace(get_value=get_value)):
			ServiceAppointment.recalculate_outstanding_from_payments(appointment)

		self.assertEqual(appointment.outstanding_amount, 40)

	def test_recalculate_outstanding_includes_payment_being_submitted(self):
		appointment = SimpleNamespace(
			name="TEST-APPOINTMENT",
			booking_id="TEST-BOOKING",
			total_amount=10000,
			discount_amount=0,
		)
		appointment.get_discount_amount_for_outstanding = MethodType(
			ServiceAppointment.get_discount_amount_for_outstanding, appointment
		)

		def get_value(doctype, *args, **kwargs):
			if doctype in {
				"Service Appointment Payment Reference",
				"Service Appointment Payment",
			}:
				return 0
			if doctype == "Service Booking":
				return frappe._dict(
					booking_discount_amount=7500,
					subtotal=10000,
					appointment_discount_total=0,
				)
			return None

		with patch.object(frappe, "db", SimpleNamespace(get_value=get_value)):
			ServiceAppointment.recalculate_outstanding_from_payments(
				appointment,
				current_payment_name="TEST-PAYMENT",
				current_paid_amount=2500,
			)

		self.assertEqual(appointment.outstanding_amount, 0)
