from datetime import date
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import frappe

from frappoint import utils


class TestPurgeOldSlots(TestCase):
	def _purge(self, allow_past_booking, max_past_days=0):
		settings = SimpleNamespace(allow_past_booking=allow_past_booking, max_past_days=max_past_days)
		with (
			patch.object(frappe, "get_cached_doc", return_value=settings),
			patch.object(utils, "getdate", return_value=date(2025, 1, 10)),
			patch.object(frappe.db, "delete") as delete,
			patch.object(frappe.db, "commit"),
			patch.object(utils, "purge_slot_cache_before_date") as purge_cache,
		):
			utils.purge_old_slots()
		return delete, purge_cache

	def test_keeps_slots_inside_the_max_past_days_window(self):
		delete, purge_cache = self._purge(allow_past_booking=1, max_past_days=7)

		delete.assert_called_once_with(
			"Service Provider Appointment Slot", {"posting_date": ["<", date(2025, 1, 3)]}
		)
		purge_cache.assert_called_once_with(date(2025, 1, 3))

	def test_purges_everything_before_today_when_past_booking_is_disabled(self):
		delete, purge_cache = self._purge(allow_past_booking=0, max_past_days=7)

		delete.assert_called_once_with(
			"Service Provider Appointment Slot", {"posting_date": ["<", date(2025, 1, 10)]}
		)
		purge_cache.assert_called_once_with(date(2025, 1, 10))
