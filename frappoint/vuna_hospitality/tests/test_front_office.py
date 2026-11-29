"""Front office extras: wake-up calls, lost and found, incidents, overbooking and relocation (R2-6)."""

from datetime import timedelta

import frappe
from frappe.utils import flt, get_datetime, getdate

from frappoint.vuna_hospitality.services import (
	house_accounts,
	incidents,
	lost_and_found,
	relocations,
	settlement,
	wake_up_calls,
)
from frappoint.vuna_hospitality.services.inventory import InventoryUnavailableError
from frappoint.vuna_hospitality.services.quote import quote
from frappoint.vuna_hospitality.services.reservations import confirm, hold
from frappoint.vuna_hospitality.tests.test_folio import make_code, make_item, make_user
from frappoint.vuna_hospitality.tests.test_reservations import stay_request
from frappoint.vuna_hospitality.tests.test_settlement import FACIAL, SettlementTestCase
from frappoint.vuna_hospitality.tests.utils import hospitality_enabled

AGENT = "frappoint-fo-agent@example.com"
MANAGER = "frappoint-fo-manager@example.com"
ATTENDANT = "frappoint-fo-attendant@example.com"


class FrontOfficeTestCase(SettlementTestCase):
	CODE = "FOX"

	def setUp(self):
		super().setUp()
		# The stay's doc event (ending a stay cancels its calls) is a hospitality command; CI's site
		# has the module off.
		self._hospitality = hospitality_enabled(True)
		self._hospitality.__enter__()
		self.agent = make_user(AGENT, "Front Desk Agent")
		self.manager = make_user(MANAGER, "Front Desk Manager")
		self.attendant = make_user(ATTENDANT, "Housekeeping Attendant")

	def tearDown(self):
		self._hospitality.__exit__(None, None, None)
		super().tearDown()

	def at(self, days, time="07:00:00"):
		return get_datetime(f"{self.today + timedelta(days=days)} {time}")


class TestWakeUpCalls(FrontOfficeTestCase):
	def test_an_unanswered_call_is_tried_again_then_given_up(self):
		frappe.set_user(self.agent)
		call = wake_up_calls.schedule(self.stay.name, self.at(1))
		row = frappe.db.get_value("Wake-up Call", call, ["guest_name", "room_number", "status"], as_dict=True)
		self.assertEqual((row.room_number, row.status), ("101", "Scheduled"))
		self.assertTrue(row.guest_name)
		for attempt in range(1, wake_up_calls.MAX_ATTEMPTS):
			result = wake_up_calls.record(call, answered=False)
			self.assertEqual((result["status"], result["attempts"]), ("Scheduled", attempt))
		result = wake_up_calls.record(call, answered=False, notes="Sent the porter up")
		self.assertEqual((result["status"], result["attempts"]), ("No Answer", wake_up_calls.MAX_ATTEMPTS))
		with self.assertRaises(wake_up_calls.WakeUpCallError):
			wake_up_calls.record(call, answered=True)

	def test_a_daily_call_repeats_until_departure(self):
		first = wake_up_calls.schedule(self.stay.name, self.at(1, "06:30:00"), wake_up_calls.DAILY)
		second = wake_up_calls.record(first, answered=True)["next_call"]
		self.assertEqual(frappe.db.get_value("Wake-up Call", second, "call_at"), self.at(2, "06:30:00"))
		self.assertEqual(frappe.db.get_value("Wake-up Call", first, "next_call"), second)
		# Departure morning is the last one.
		self.assertIsNone(wake_up_calls.record(second, answered=True)["next_call"])

	def test_calls_are_inside_the_stay_and_in_the_future(self):
		with self.assertRaises(wake_up_calls.WakeUpCallError):
			wake_up_calls.schedule(self.stay.name, self.at(-1))
		with self.assertRaises(wake_up_calls.WakeUpCallError):
			wake_up_calls.schedule(self.stay.name, self.at(3))
		frappe.set_user(self.attendant)
		with self.assertRaises(frappe.PermissionError):
			wake_up_calls.schedule(self.stay.name, self.at(1))

	def test_checking_out_cancels_the_calls_left(self):
		call = wake_up_calls.schedule(self.stay.name, self.at(2))
		self.check_out()
		self.assertEqual(frappe.db.get_value("Wake-up Call", call, "status"), "Cancelled")
		listed = wake_up_calls.list_calls(self.CODE)
		self.assertNotIn(call, [row.name for row in listed["scheduled"]])


class TestLostAndFound(FrontOfficeTestCase):
	def log(self, **kwargs):
		return lost_and_found.log_item(
			self.CODE, kwargs.pop("description", "Black phone in a blue case"), "Front office store", **kwargs
		)

	def test_an_item_left_by_a_stay_is_logged_and_kept(self):
		frappe.set_user(self.attendant)
		item = frappe.get_doc(
			"Lost and Found Item",
			self.log(stay=self.stay.name, category="Electronics", found_location="Room 101"),
		)
		self.assertEqual(item.status, "Stored")
		self.assertEqual(item.stay_reservation, self.stay.name)
		self.assertTrue(item.guest_name)
		self.assertEqual(getdate(item.retain_until), self.today + timedelta(days=90))
		self.assertEqual([row.to_location for row in item.custody], ["Front office store"])
		# Cash is always high value.
		cash = self.log(description="An envelope of cash", category="Cash", value_class="Ordinary")
		self.assertEqual(frappe.db.get_value("Lost and Found Item", cash, "value_class"), "High Value")

	def test_a_high_value_item_moves_only_with_a_supervisor(self):
		item = self.log(description="Gold watch", category="Jewellery and Watches")
		frappe.set_user(self.agent)
		with self.assertRaises(frappe.PermissionError):
			lost_and_found.move(item, "Safe")
		frappe.set_user(self.manager)
		lost_and_found.move(item, "Safe")
		doc = frappe.get_doc("Lost and Found Item", item)
		self.assertEqual(
			(doc.storage_location, doc.custody[-1].from_location, doc.custody[-1].confirmed_by),
			("Safe", "Front office store", self.manager),
		)

	def test_an_item_goes_back_to_its_owner_once_claimed(self):
		item = self.log()
		frappe.set_user(self.agent)
		with self.assertRaises(lost_and_found.LostAndFoundError):
			lost_and_found.hand_back(item, "Returned", "Wanjiku")  # no claim yet
		with self.assertRaises(lost_and_found.LostAndFoundError):
			lost_and_found.claim(item, "Wanjiku", "")  # how did they prove it?
		lost_and_found.claim(item, "Wanjiku", "Unlocked the phone")
		with self.assertRaises(lost_and_found.LostAndFoundError):
			lost_and_found.hand_back(item, "Shipped", "Wanjiku")  # needs the tracking number
		lost_and_found.hand_back(item, "Shipped", shipping_reference="G4S 123456")
		doc = frappe.get_doc("Lost and Found Item", item)
		self.assertEqual(
			(doc.status, doc.returned_to, doc.shipping_reference), ("Shipped", "Wanjiku", "G4S 123456")
		)
		self.assertEqual(len(doc.custody), 3)

	def test_unclaimed_items_are_disposed_of_after_retention_by_a_supervisor(self):
		item = self.log(description="Grey hoodie", category="Clothing")
		with self.assertRaises(lost_and_found.LostAndFoundError):
			lost_and_found.dispose(item, "Donated", "Children's home")  # still kept
		frappe.db.set_value("Hotel Property", self.CODE, "business_date", self.today + timedelta(days=91))
		self.assertEqual([row.name for row in lost_and_found.list_items(self.CODE, "Due")["items"]], [item])
		frappe.set_user(self.agent)
		with self.assertRaises(frappe.PermissionError):
			lost_and_found.dispose(item, "Donated", "Children's home")
		frappe.set_user(self.manager)
		lost_and_found.dispose(item, "Donated", "Children's home")
		self.assertEqual(
			frappe.db.get_value("Lost and Found Item", item, ["status", "approved_by"]),
			("Donated", self.manager),
		)


class TestIncidents(FrontOfficeTestCase):
	def setUp(self):
		super().setUp()
		self.compensation = make_code(
			"TCOMP", item_group="All Item Groups", transaction_type="Allowance", print_group="Compensation"
		).name
		frappe.db.set_value("Hotel Property", self.CODE, "compensation_charge_code", self.compensation)

	def test_injuries_are_restricted_to_managers(self):
		frappe.set_user(self.agent)
		injury = incidents.report(self.CODE, "Slipped by the pool", "Injury", stay=self.stay.name)
		complaint = incidents.report(self.CODE, "Noisy neighbours", "Complaint", stay=self.stay.name)
		listed = [row.name for row in incidents.list_incidents(self.CODE)["incidents"]]
		self.assertEqual(listed, [complaint])
		self.assertNotIn(injury, frappe.get_list("Guest Incident", pluck="name"))
		self.assertFalse(frappe.has_permission("Guest Incident", doc=injury))
		with self.assertRaises(frappe.PermissionError):
			incidents.incident_details(injury)
		frappe.set_user(self.manager)
		self.assertIn(injury, frappe.get_list("Guest Incident", pluck="name"))
		self.assertTrue(frappe.has_permission("Guest Incident", doc=injury))

	def test_compensation_credits_the_charge_it_makes_up_for(self):
		incident = incidents.report(self.CODE, "Cold treatment room", "Service Failure", stay=self.stay.name)
		line = self.facial(rate=1000)  # taxed: 16% VAT and a 2% levy, inclusive
		before = flt(self.balance())
		frappe.set_user(self.agent)
		with self.assertRaises(frappe.PermissionError):
			incidents.compensate(incident, line, 400, "Room was cold")
		frappe.set_user(self.manager)
		with self.assertRaises(incidents.IncidentError):
			incidents.compensate(incident, line, 1500, "More than the charge")
		credit = incidents.compensate(incident, line, 400, "Room was cold")["transaction"]
		fields = [
			"direction",
			"item",
			"print_group",
			"gross_amount",
			"tax_amount",
			"source_name",
			"source_line",
		]
		row = frappe.db.get_value("Folio Transaction", credit, fields, as_dict=True)
		charge = frappe.db.get_value("Folio Transaction", line, fields, as_dict=True)
		self.assertEqual(
			(
				row.direction,
				row.item,
				row.print_group,
				flt(row.gross_amount),
				row.source_name,
				row.source_line,
			),
			("Credit", charge.item, charge.print_group, 400, incident, line),
		)
		# Its share of the charge's own tax comes off with it.
		self.assertAlmostEqual(flt(row.tax_amount), round(flt(charge.tax_amount) * 0.4, 2), delta=0.01)
		self.assertEqual(flt(self.balance()), before - 400)
		self.assertEqual(flt(frappe.db.get_value("Guest Incident", incident, "compensation_total")), 400)
		# The rest, exactly: the credits' tax adds up to the charge's.
		rest = incidents.compensate(incident, line, 600, "Second complaint")["transaction"]
		self.assertAlmostEqual(
			flt(row.tax_amount) + flt(frappe.db.get_value("Folio Transaction", rest, "tax_amount")),
			flt(charge.tax_amount),
			places=2,
		)
		# Both net against the charge on the invoice, which bills no tax for it.
		lines = settlement.invoice_lines(settlement.billable_lines(self.folio, self.currency), self.currency)
		self.assertEqual(lines["gross"], round((before - 1000) * 100))
		self.assertEqual(lines["tax"], 0)
		self.assertNotIn(line, [row.name for row in incidents.incident_details(incident)["charges"]])

	def test_damage_is_charged_to_the_guest(self):
		incident = incidents.report(self.CODE, "Broken lamp", "Damage by Guest", stay=self.stay.name)
		before = flt(self.balance())
		result = incidents.charge_damage(incident, FACIAL, 2000, "Bedside lamp")
		self.assertEqual(result["folio"], self.folio)
		self.assertEqual(flt(self.balance()), before + 2000)
		self.assertEqual(
			frappe.db.get_value("Folio Transaction", result["transaction"], "source_name"), incident
		)
		self.assertEqual(flt(frappe.db.get_value("Guest Incident", incident, "damage_total")), 2000)
		complaint = incidents.report(self.CODE, "Slow breakfast", "Complaint", stay=self.stay.name)
		with self.assertRaises(incidents.IncidentError):
			incidents.charge_damage(complaint, FACIAL, 500)

	def test_resolving_and_reopening(self):
		incident = incidents.report(self.CODE, "Late towels", "Service Failure")
		incidents.add_update(incident, "Towels sent up")
		with self.assertRaises(incidents.IncidentError):
			incidents.resolve(incident, "")
		incidents.resolve(incident, "Apologised, towels delivered")
		with self.assertRaises(incidents.IncidentError):
			incidents.reopen(incident, "")
		incidents.reopen(incident, "Guest complained again")
		doc = frappe.get_doc("Guest Incident", incident)
		self.assertEqual(doc.status, "Open")
		self.assertIn("Towels sent up", doc.actions_taken)
		self.assertIn("Guest complained again", doc.actions_taken)


class TestOverbookingAndRelocation(FrontOfficeTestCase):
	def setUp(self):
		super().setUp()
		self.arrival = self.today + timedelta(days=5)
		self.room_type = f"{self.CODE}-STD"
		for _index in range(2):  # both rooms sold for the night
			self.book()

	def book(self, **extra):
		stay = hold(
			self.CODE,
			[stay_request(self.CODE, self.plan, self.guest, self.arrival, 1, **extra)],
			booking_details={"booking_source": "Phone Calls"},
		)["stays"][0]["name"]
		confirm(stay)
		return stay

	def allow_overbooking(self, limit=1):
		room_type = frappe.get_doc("Room Type", self.room_type)
		room_type.overbooking_limit = limit
		room_type.save()

	def quote(self):
		return quote(
			self.CODE, self.arrival, self.arrival + timedelta(days=1), self.room_type, self.plan.name
		)

	def test_a_manager_overbooks_into_the_limit_with_a_reason(self):
		self.assertFalse(self.quote().overbookable)  # no overbooking limit
		self.allow_overbooking()
		option = self.quote()
		self.assertEqual((option.offered, option.overbookable), (False, True))
		with self.assertRaises(InventoryUnavailableError):
			self.book()
		frappe.set_user(self.agent)
		with self.assertRaises(frappe.PermissionError):
			self.book(overbooking_reason="Regular guest")
		frappe.set_user(self.manager)
		stay = self.book(overbooking_reason="Regular guest, expect a no-show")
		self.assertEqual(
			frappe.db.get_value("Stay Reservation", stay, ["overbooking_reason", "overbooked_by"]),
			("Regular guest, expect a no-show", self.manager),
		)
		over = relocations.overbooked_nights(self.CODE)
		self.assertEqual([(row["night"], row["over"]) for row in over], [(self.arrival, 1)])
		self.assertIn(stay, [arrival.name for arrival in over[0]["arrivals"]])
		# The limit is used up.
		with self.assertRaises(InventoryUnavailableError):
			self.book(overbooking_reason="One more")

	def test_a_relocated_guest_costs_the_hotel_not_the_guest(self):
		self.allow_overbooking()
		stay = self.book(overbooking_reason="Expect a no-show")
		account = house_accounts.create(self.CODE, "Guest relocation costs")
		item = make_item("HSP-TEST-RELOCATION", "All Item Groups")
		code = make_code("TRELOC", item=item, transaction_type="Paid-out", print_group="Relocation").name
		prop = frappe.get_doc("Hotel Property", self.CODE)
		prop.relocation_house_account = account
		prop.relocation_charge_code = code
		prop.save()

		frappe.set_user(self.agent)
		with self.assertRaises(frappe.PermissionError):
			relocations.relocate(stay, "Lake View Hotel")
		frappe.set_user(self.manager)
		result = relocations.relocate(
			stay,
			"Lake View Hotel",
			partner_confirmation="LV-889",
			room_cost=8000,
			transport_cost=1500,
			transport="Hotel car",
			guest_communication="Apologised; first night and transfer on us",
		)
		row = frappe.db.get_value(
			"Stay Reservation", stay, ["status", "sub_status", "guest_relocation"], as_dict=True
		)
		self.assertEqual(
			(row.status, row.sub_status, row.guest_relocation),
			("Cancelled", "Relocated", result["relocation"]),
		)
		self.assertFalse(
			frappe.db.exists("Folio Transaction", {"stay_reservation": stay, "transaction_type": "Revenue"})
		)  # no cancellation fee
		house_folio = frappe.db.get_value("House Account", account, "current_folio")
		self.assertEqual(flt(frappe.db.get_value("Guest Folio", house_folio, "balance")), 9500)
		self.assertEqual(
			frappe.db.get_value("Folio Transaction", result["transaction"], "guest_folio"), house_folio
		)
		self.assertEqual(relocations.overbooked_nights(self.CODE), [])  # the walk took the night back
		with self.assertRaises(relocations.RelocationError):
			relocations.relocate(stay, "Lake View Hotel")  # already gone
