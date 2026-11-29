"""Day use, early check-in and late check-out (R2-5)."""

from datetime import datetime, timedelta
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import flt, get_datetime, getdate

from frappoint.vuna_hospitality.services import front_desk, inventory, quote, stay_times
from frappoint.vuna_hospitality.services.front_desk import assign_room, check_in, check_out, register_guest
from frappoint.vuna_hospitality.services.rates import generate_from_season
from frappoint.vuna_hospitality.services.reservations import cancel, confirm, hold
from frappoint.vuna_hospitality.tests.utils import (
	hospitality_enabled,
	make_test_property,
	make_test_rate_setup,
	make_test_season,
)

CODE = "DAY"
STD = f"{CODE}-STD"
FEE_CODE = "TTIMEFEE"


def counter(day, field="day_use_sold"):
	return frappe.db.get_value("Room Type Inventory Day", inventory.row_name(STD, day), field)


class DayUseTestCase(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint("day_use_test")
		self._hospitality = hospitality_enabled(True)
		self._hospitality.__enter__()
		self.prop, _rooms = make_test_property(code=CODE, room_types={"STD": 2})
		self.today = getdate(self.prop.business_date)
		frappe.db.set_value("Room Type", STD, "day_use_capacity", 1)
		frappe.db.set_value(
			"Hotel Property",
			CODE,
			{
				"day_use_start": "09:00:00",
				"day_use_end": "17:00:00",
				"check_in_time": "14:00:00",
				"check_out_time": "10:00:00",
				"turnover_minutes": 60,
			},
		)
		inventory.rebuild(CODE, self.today, self.today + timedelta(days=5))
		self.night_plan = make_test_rate_setup(CODE)
		self.day_plan = frappe.get_doc(
			{
				"doctype": "Rate Plan",
				"property": CODE,
				"rate_plan_name": "Day Room",
				"rate_plan_code": "DAYU",
				"rate_basis": "Day Use",
				"room_charge_code": "TROOM",
				"cancellation_policy": self.night_plan.cancellation_policy,
				"deposit_policy": self.night_plan.deposit_policy,
			}
		).insert(ignore_permissions=True)
		for plan, rate in ((self.night_plan, 10000), (self.day_plan, 4000)):
			generate_from_season(
				make_test_season(plan, self.today, self.today + timedelta(days=20), {STD: (rate, rate)}).name
			)
		if not frappe.db.exists("UTM Source", "Phone Calls"):
			frappe.get_doc({"doctype": "UTM Source", "name": "Phone Calls"}).insert(ignore_permissions=True)
		self.guest = frappe.get_doc(
			{"doctype": "Guest Profile", "first_name": "Amani", "last_name": f"Test{CODE}"}
		).insert(ignore_permissions=True)

	def tearDown(self):
		self._hospitality.__exit__(None, None, None)
		frappe.set_user("Administrator")
		frappe.db.rollback(save_point="day_use_test")

	def day_use(self, start="10:00", end="15:00", day=None, confirmed=True):
		summary = hold(
			CODE,
			[
				{
					"room_type": STD,
					"rate_plan": self.day_plan.name,
					"arrival": day or self.today,
					"stay_type": "Day Use",
					"start_time": start,
					"end_time": end,
					"lead_guest": self.guest.name,
					"adults": 1,
				}
			],
			booking_details={"booking_source": "Phone Calls"},
		)
		name = summary["created"][0]
		if confirmed:
			confirm(name)
		return frappe.get_doc("Stay Reservation", name)

	def overnight(self, arrival=None, nights=1):
		summary = hold(
			CODE,
			[
				{
					"room_type": STD,
					"rate_plan": self.night_plan.name,
					"arrival": arrival or self.today,
					"departure": (arrival or self.today) + timedelta(days=nights),
					"lead_guest": self.guest.name,
					"adults": 1,
				}
			],
			booking_details={"booking_source": "Phone Calls"},
		)
		name = summary["created"][0]
		confirm(name)
		return frappe.get_doc("Stay Reservation", name)

	def arrive(self, stay, room="101", **kwargs):
		assign_room(stay.name, f"{CODE}-{room}")
		for guest in frappe.get_all("Stay Guest", filters={"stay_reservation": stay.name}, pluck="name"):
			register_guest(guest)
		check_in(stay.name, **kwargs)
		return frappe.get_doc("Stay Reservation", stay.name)

	def fee_policy(self, policy_type, **values):
		from frappoint.vuna_hospitality.tests.test_deposits_policies import (
			FEE_ITEM,
			make_item,
			make_item_group,
		)

		make_item_group("HSP Test Fees")
		make_item(FEE_ITEM, "HSP Test Fees")
		if not frappe.db.exists("Charge Code", FEE_CODE):
			frappe.get_doc(
				{
					"doctype": "Charge Code",
					"code": FEE_CODE,
					"description": "Test time fee",
					"transaction_type": "Revenue",
					"item": FEE_ITEM,
					"print_group": "Fees",
				}
			).insert(ignore_permissions=True)
		frappe.db.set_value("Hotel Property", CODE, "policy_fee_charge_code", FEE_CODE)
		policy = frappe.get_doc(
			{
				"doctype": "Hotel Policy",
				"property": CODE,
				"policy_name": f"Test {policy_type}",
				"policy_type": policy_type,
				**values,
			}
		).insert(ignore_permissions=True)
		field = stay_times.POLICY_FIELDS[policy_type]
		frappe.db.set_value("Hotel Property", CODE, field, policy.name)
		return policy.name

	def fees(self, stay, kind):
		return frappe.get_all(
			"Folio Transaction",
			filters={"stay_reservation": stay.name, "posting_key": ["like", f"fee:{stay.name}:%:{kind}"]},
			pluck="gross_amount",
		)


class TestDayUse(DayUseTestCase):
	def test_a_day_use_stay_takes_a_day_use_room_not_a_night(self):
		options = [
			option for option in quote.search(CODE, self.today, self.today, day_use=True) if option.offered
		]
		self.assertEqual(
			[(option.rate_plan, option.total) for option in options], [(self.day_plan.name, 4000)]
		)
		available = counter(self.today, "available")

		stay = self.day_use()
		self.assertEqual(
			(stay.stay_type, stay.arrival_date, stay.departure_date, stay.nights),
			("Day Use", self.today, self.today, 0),
		)
		self.assertEqual(
			(get_datetime(stay.start_datetime).hour, get_datetime(stay.end_datetime).hour), (10, 15)
		)
		self.assertEqual((counter(self.today), counter(self.today, "available")), (1, available))
		self.assertEqual(
			frappe.get_all("Stay Rate Night", filters={"stay_reservation": stay.name}, pluck="total"), [4000]
		)
		# The room type has one day-use room.
		with self.assertRaises(inventory.InventoryUnavailableError):
			self.day_use()
		self.assertEqual(inventory.reconcile(CODE, self.today, self.today), [])

		cancel(stay.name, "Flight moved")
		self.assertEqual(counter(self.today), 0)

	def test_day_use_stays_inside_the_window(self):
		with self.assertRaises(stay_times.StayTimeError):
			self.day_use(start="07:00", end="11:00")
		with self.assertRaises(stay_times.StayTimeError):
			self.day_use(start="15:00", end="12:00")

	def test_one_room_is_sold_for_the_day_and_the_night(self):
		night = self.overnight()
		assign_room(night.name, f"{CODE}-101")  # from 14:00
		stay = self.day_use(start="09:00", end="12:30")  # out by 12:30, an hour before the 14:00 arrival
		stay = self.arrive(stay)
		self.assertEqual(stay.status, "In House")
		check_out(stay.name, override_reason="Pays at the desk")
		posted = frappe.get_all(
			"Stay Rate Night", filters={"stay_reservation": stay.name}, fields=["posting_state", "total"]
		)
		self.assertEqual([(row.posting_state, flt(row.total)) for row in posted], [("Posted", 4000)])
		# Day use is not a room sold for the night.
		from frappoint.vuna_hospitality.services import hotel_reports

		self.assertEqual(hotel_reports.rooms_sold(CODE, self.today, self.today)[self.today]["paid"], 0)

		frappe.db.set_value("Room Type", STD, "day_use_capacity", 2)
		inventory.rebuild(CODE, self.today, self.today)
		later = self.day_use(start="13:30", end="16:00", confirmed=True)
		with self.assertRaises(frappe.ValidationError):
			assign_room(later.name, f"{CODE}-101")  # overlaps the night's arrival

	def test_a_day_use_stay_keeps_its_day(self):
		stay = self.day_use()
		with self.assertRaises(front_desk.StayChangeError):
			front_desk.change_departure(stay.name, self.today + timedelta(days=1))


class TestEarlyAndLate(DayUseTestCase):
	def test_an_early_check_in_pays_its_fee_past_the_grace(self):
		self.fee_policy("Early Check-in", fee_type="Fixed Amount", fee_value=1500, grace_minutes=60)
		stay = self.overnight()
		ten_am = datetime.combine(self.today, datetime.min.time()) + timedelta(hours=10)
		with patch.object(stay_times, "_local_now", return_value=ten_am):
			early = stay_times.early_check_in(stay)
			self.assertEqual((early.early, early.minutes, early.fee), (True, 240, 1500))
			self.arrive(stay)
		self.assertEqual(self.fees(stay, "early-check-in"), [1500])

	def test_within_the_grace_or_waived_there_is_no_fee(self):
		self.fee_policy("Early Check-in", fee_type="Fixed Amount", fee_value=1500, grace_minutes=60)
		stay = self.overnight()
		half_past_one = datetime.combine(self.today, datetime.min.time()) + timedelta(hours=13, minutes=30)
		with patch.object(stay_times, "_local_now", return_value=half_past_one):
			self.assertEqual(stay_times.early_check_in(stay).fee, 0)
		other = self.overnight()
		ten_am = datetime.combine(self.today, datetime.min.time()) + timedelta(hours=10)
		with patch.object(stay_times, "_local_now", return_value=ten_am):
			with self.assertRaises(stay_times.StayTimeError):
				self.arrive(other, room="102", waive_early_fee=True)  # a waiver needs a reason
			self.arrive(other, room="102", waive_early_fee=True, early_fee_reason="Regular guest")
		self.assertEqual(self.fees(other, "early-check-in"), [])

	def test_a_late_check_out_is_free_then_paid_then_refused(self):
		self.fee_policy(
			"Late Check-out",
			fee_type="Percentage of Stay",
			fee_value=50,
			grace_minutes=30,
			latest_time="16:00:00",
		)
		stay = self.arrive(self.overnight(nights=2))
		leaving = self.today + timedelta(days=2)
		self.assertEqual(stay_times.late_check_out(stay.name, "10:20").status, "free")
		paid = stay_times.late_check_out(stay.name, "13:00")
		self.assertEqual((paid.status, paid.fee), ("fee", 5000))  # half the last night
		self.assertEqual(stay_times.late_check_out(stay.name, "18:00").status, "refused")

		stay_times.set_late_check_out(stay.name, "13:00")
		end = frappe.db.get_value(
			"Room Assignment", {"room_occupancy": stay.room_occupancy, "status": "Occupied"}, "end_datetime"
		)
		self.assertEqual(
			get_datetime(end), datetime.combine(leaving, datetime.min.time()) + timedelta(hours=13)
		)
		self.assertEqual(self.fees(stay, "late-check-out"), [5000])

	def test_a_late_check_out_waits_for_the_next_guest(self):
		self.fee_policy("Late Check-out", fee_type="Fixed Amount", fee_value=1000, latest_time="17:00:00")
		stay = self.arrive(self.overnight(nights=1))
		leaving = self.today + timedelta(days=1)
		nxt = self.overnight(arrival=leaving)
		assign_room(nxt.name, f"{CODE}-101")  # arrives at 14:00; an hour's turnover before it
		self.assertEqual(stay_times.late_check_out(stay.name, "12:30").status, "fee")
		blocked = stay_times.late_check_out(stay.name, "13:30")
		self.assertEqual(blocked.status, "refused")
		self.assertIn(nxt.name, blocked.reason)
		with self.assertRaises(stay_times.StayTimeError):
			stay_times.set_late_check_out(stay.name, "13:30")
