"""Sample data: generated into its own company from the settings, and removed without a trace."""

from contextlib import ExitStack
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from frappoint.sample_data import api, hotel, removal, services, tracker
from frappoint.sample_data.company import COMPANY
from frappoint.vuna_hospitality.tests.test_folio import make_user
from frappoint.vuna_hospitality.tests.utils import hospitality_enabled

# The sample's own records, counted before and after: removal must bring each back.
FOOTPRINT = (
	("Company", {"name": COMPANY}),
	("Hotel Property", {"name": hotel.CODE}),
	("Stay Reservation", {"property": hotel.CODE}),
	("Folio Transaction", {"property": hotel.CODE}),
	("Night Audit Run", {"property": hotel.CODE}),
	("Item", {"name": ["like", "FSAMPLE-%"]}),
	("Charge Code", {"name": ["like", "FS%"]}),
	("Service Type", {"name": ["like", "Sample %"]}),
	("Service Provider", {"last_name": ["like", "%(Sample)"]}),
	("Service Appointment", {"appointment_type": ["like", "Sample %"]}),
	("Sales Invoice", {"company": COMPANY}),
	("Payment Entry", {"company": COMPANY}),
	("GL Entry", {"company": COMPANY}),
	("Account", {"company": COMPANY}),
	("Sample Data Record", {}),
	# Written outside the documents' own tables: availability counters and the search index.
	("Resource Availability Counter", {}),
)


def footprint() -> dict:
	counts = {doctype: frappe.db.count(doctype, filters) for doctype, filters in FOOTPRINT}
	counts["__global_search"] = frappe.db.sql(
		"select count(*) from __global_search where name like %s or name like %s or content like %s",
		("%Sample%", "FSAMPLE%", f"%{COMPANY}%"),
	)[0][0]
	return counts


class SampleDataTestCase(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint("sample_data_test")
		self._stack = ExitStack()
		# The generator and the desk services it calls commit and queue as a job would; here they
		# run inside the test's transaction.
		for target, name in ((frappe.db, "commit"), (frappe, "enqueue"), (frappe, "publish_realtime")):
			self._stack.enter_context(patch.object(target, name))
		# A small sample: one day of spa bookings, two days of hotel history and three ahead.
		self._stack.enter_context(patch.object(services, "BOOKING_DAYS", 1))
		self._stack.enter_context(patch.object(hotel, "HISTORY_DAYS", 2))
		self._stack.enter_context(patch.object(hotel, "FUTURE_DAYS", 3))
		self._stack.enter_context(hospitality_enabled(True))

	def tearDown(self):
		self._stack.close()
		frappe.set_user("Administrator")
		frappe.db.rollback(save_point="sample_data_test")
		frappe.clear_document_cache(tracker.STATE, tracker.STATE)


class TestSampleData(SampleDataTestCase):
	def test_the_hotel_sample_is_made_and_removed_without_a_trace(self):
		before = footprint()
		default_company = frappe.defaults.get_user_default("company")
		made = api.build(api.HOTEL)
		after = footprint()
		self.assertEqual((made["company"], made["property"]), (COMPANY, hotel.CODE))
		self.assertEqual(frappe.db.get_value("Hotel Property", hotel.CODE, "company"), COMPANY)
		# The hotel lived its days: night audit moved its date to today, guests are in house and
		# have paid and left, and every ledger entry is in the sample company.
		self.assertEqual(
			str(frappe.db.get_value("Hotel Property", hotel.CODE, "business_date")), frappe.utils.today()
		)
		self.assertEqual(made["history"]["audits"], hotel.HISTORY_DAYS)
		self.assertGreater(made["history"]["checked_in"], 0)
		self.assertTrue(frappe.db.exists("Stay Reservation", {"property": hotel.CODE, "status": "In House"}))
		self.assertGreater(after["Sales Invoice"], before["Sales Invoice"])
		self.assertGreater(after["Service Appointment"], before["Service Appointment"])
		# The desk takes a booking's company from the user's default; the sample's are its own,
		# and the user's default is left as it was.
		self.assertFalse(
			frappe.db.exists(
				"Service Appointment", {"appointment_type": ["like", "Sample %"], "company": ["!=", COMPANY]}
			)
		)
		self.assertEqual(frappe.defaults.get_user_default("company"), default_company)
		self.assertGreater(after["Sample Data Record"], 0)

		result = removal.remove(COMPANY, hotel.CODE)
		self.assertEqual(footprint(), before)
		self.assertEqual(result["kept"], [])

	def test_only_the_sample_is_logged(self):
		frappe.get_doc({"doctype": "UTM Source", "name": "Not Sample Data"}).insert(ignore_permissions=True)
		with tracker.recording():
			frappe.get_doc({"doctype": "UTM Source", "name": "Sample Data Source"}).insert(
				ignore_permissions=True
			)
		self.assertEqual(
			[row.reference_name for row in tracker.recorded("UTM Source")], ["Sample Data Source"]
		)

	def test_a_master_the_site_came_to_use_is_kept(self):
		with tracker.recording():
			services.ensure_item_group(services.ITEM_GROUP)
		item = frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": "NOT-SAMPLE-ITEM",
				"item_name": "Not sample",
				"item_group": services.ITEM_GROUP,
				"stock_uom": frappe.db.get_value("UOM", {}, "name"),
			}
		).insert(ignore_permissions=True)
		result = removal.remove(None, None)
		self.assertEqual(result["kept"], [f"Item Group {services.ITEM_GROUP}"])
		self.assertTrue(frappe.db.exists("Item", item.name))


class TestSampleDataApi(SampleDataTestCase):
	def test_only_a_system_manager_starts_it(self):
		frappe.set_user(make_user("frappoint-sample-manager@example.com", "Hospitality Manager"))
		self.assertFalse(api.get_status()["can_manage"])
		with self.assertRaises(frappe.PermissionError):
			api.generate(api.SERVICES)

	def test_one_sample_at_a_time_and_the_hotel_needs_hospitality(self):
		state = api.generate(api.SERVICES)
		self.assertEqual((state["status"], state["scope"]), (api.GENERATING, api.SERVICES))
		with self.assertRaises(frappe.ValidationError):
			api.generate(api.SERVICES)
		frappe.db.set_single_value(tracker.STATE, "status", api.READY)
		# A hotel can be added to the services sample; a second services sample can't.
		with self.assertRaises(frappe.ValidationError):
			api.generate(api.SERVICES)
		with hospitality_enabled(False):
			with self.assertRaises(frappe.ValidationError):
				api.generate(api.HOTEL)
		self.assertEqual(api.generate(api.HOTEL)["status"], api.GENERATING)

	def test_removing_needs_sample_data(self):
		with self.assertRaises(frappe.ValidationError):
			api.remove()
