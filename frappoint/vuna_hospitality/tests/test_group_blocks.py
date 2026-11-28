"""Group blocks: allotment, pickup, cutoff release and the master folio (R2-2)."""

from datetime import timedelta

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import flt, getdate

from frappoint.vuna_hospitality.services import group_blocks, inventory, night_audit
from frappoint.vuna_hospitality.services.front_desk import assign_room, check_in, register_guest
from frappoint.vuna_hospitality.services.rates import generate_from_season
from frappoint.vuna_hospitality.services.reservations import cancel, confirm, hold
from frappoint.vuna_hospitality.tests.test_settlement import make_company_customer
from frappoint.vuna_hospitality.tests.utils import (
	make_test_property,
	make_test_rate_setup,
	make_test_season,
)

CODE = "GRP"
STD = f"{CODE}-STD"


def counter(night, field="block_unpicked", room_type=STD):
	return frappe.db.get_value("Room Type Inventory Day", inventory.row_name(room_type, night), field)


class GroupBlockTestCase(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint("group_block_test")
		self.prop, _rooms = make_test_property(code=CODE, room_types={"STD": 4, "DLX": 1})
		self.plan = make_test_rate_setup(CODE)
		self.today = getdate(self.prop.business_date)
		generate_from_season(
			make_test_season(
				self.plan,
				self.today,
				self.today + timedelta(days=40),
				{STD: (10000, 10000), f"{CODE}-DLX": (15000, 15000)},
			).name
		)
		if not frappe.db.exists("UTM Source", "Phone Calls"):
			frappe.get_doc({"doctype": "UTM Source", "name": "Phone Calls"}).insert(ignore_permissions=True)
		self.customer = make_company_customer("HSP Test Wedding Party")
		self.start = self.today + timedelta(days=5)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback(save_point="group_block_test")

	def block(self, rooms=2, nights=3, status="Definite", **values):
		name = group_blocks.create_block(
			CODE,
			"Kamau Wedding",
			self.start,
			self.start + timedelta(days=nights),
			self.plan.name,
			values.pop("cutoff_date", self.start - timedelta(days=2)),
			"Phone Calls",
			allotment={STD: rooms},
			customer=self.customer,
			**values,
		)
		if status != "Inquiry":
			group_blocks.set_status(name, status)
		return name

	def guest(self, first_name):
		return (
			frappe.get_doc({"doctype": "Guest Profile", "first_name": first_name, "last_name": f"Test{CODE}"})
			.insert(ignore_permissions=True)
			.name
		)

	def stay_request(self, first_name, nights=3, arrival=None, **values):
		arrival = arrival or self.start
		return {
			"room_type": STD,
			"arrival": arrival,
			"departure": arrival + timedelta(days=nights),
			"lead_guest": self.guest(first_name),
			"adults": 1,
			**values,
		}

	def book(self, block, first_name, override_reason=None, **values):
		summary = group_blocks.book(
			block, [self.stay_request(first_name, **values)], override_reason=override_reason
		)
		return summary["stays"][-1]["name"]

	def day(self, block, night):
		return next(
			row
			for row in frappe.get_doc("Group Block", block).days
			if getdate(row.block_date) == getdate(night)
		)


class TestGroupBlocks(GroupBlockTestCase):
	def test_a_definite_block_keeps_its_rooms_off_sale(self):
		block = self.block(status="Inquiry")
		self.assertEqual(counter(self.start) or 0, 0)  # an inquiry holds nothing
		group_blocks.set_status(block, "Tentative")
		self.assertEqual(counter(self.start) or 0, 0)  # nor does a tentative block, by default
		group_blocks.set_status(block, "Definite")
		self.assertEqual(counter(self.start), 2)
		self.assertEqual(counter(self.start, "available"), 2)  # 4 rooms, 2 held for the group

		# Only the two rooms left are on general sale.
		general = [self.stay_request(name) for name in ("Amani", "Baraka", "Chausiku")]
		for request in general:
			request["rate_plan"] = self.plan.name
		with self.assertRaises(inventory.InventoryUnavailableError):
			hold(CODE, general, booking_details={"booking_source": "Phone Calls"})

	def test_a_tentative_block_can_hold_rooms(self):
		block = self.block(status="Tentative", deducts_inventory=1)
		self.assertEqual(counter(self.start), 2)
		group_blocks.set_status(block, "Inquiry")
		self.assertEqual(counter(self.start), 0)

	def test_pickup_takes_the_blocks_rooms(self):
		block = self.block()
		first = self.book(block, "Amani")
		doc = frappe.get_doc("Group Block", block)
		self.assertEqual(frappe.db.get_value("Stay Reservation", first, "hotel_booking"), doc.master_booking)
		self.assertEqual(frappe.db.get_value("Hotel Booking", doc.master_booking, "group_block"), block)
		self.assertEqual((counter(self.start), counter(self.start, "held")), (1, 1))
		self.assertEqual(counter(self.start, "available"), 2)  # the group's own room, not one on sale
		self.assertEqual((self.day(block, self.start).picked_up, doc.picked_up_total), (1, 3))
		self.assertEqual(frappe.db.get_value("Stay Reservation", first, "rate_plan"), self.plan.name)

		confirm(first)
		self.assertEqual((counter(self.start), counter(self.start, "sold")), (1, 1))
		self.book(block, "Baraka")
		self.assertEqual((counter(self.start), counter(self.start, "available")), (0, 2))

		# The block is full: a manager may book beyond it, from general inventory, with a reason.
		with self.assertRaises(group_blocks.BlockAllotmentError):
			self.book(block, "Chausiku")
		extra = self.book(block, "Chausiku", override_reason="Bride's aunt, confirmed by phone")
		self.assertEqual(counter(self.start, "available"), 1)
		self.assertEqual(
			frappe.db.get_value("Stay Reservation", extra, "block_overflow_reason"),
			"Bride's aunt, confirmed by phone",
		)

	def test_a_stay_partly_outside_the_block_needs_a_manager(self):
		block = self.block(nights=2)
		with self.assertRaises(group_blocks.BlockAllotmentError):
			self.book(block, "Amani", nights=3)  # the third night isn't in the block
		self.book(block, "Amani", nights=3, override_reason="Staying on after the wedding")
		self.assertEqual(counter(self.start + timedelta(days=2), "held"), 1)

	def test_a_cancelled_pickup_returns_to_the_block(self):
		block = self.block()
		stay = self.book(block, "Amani")
		confirm(stay)
		self.assertEqual(counter(self.start), 1)
		cancel(stay, "Couldn't travel")
		self.assertEqual((counter(self.start), counter(self.start, "sold")), (2, 0))
		self.assertEqual(counter(self.start, "available"), 2)
		self.assertEqual(self.day(block, self.start).picked_up, 0)

	def test_the_cutoff_releases_unpicked_rooms_exactly_once(self):
		block = self.block()
		stay = self.book(block, "Amani")
		confirm(stay)
		frappe.db.set_value("Hotel Property", CODE, "business_date", self.start - timedelta(days=2))

		self.assertTrue(group_blocks.release_due(block))
		doc = frappe.get_doc("Group Block", block)
		self.assertEqual(doc.status, "Released")
		self.assertEqual((counter(self.start), counter(self.start, "available")), (0, 3))
		self.assertEqual((self.day(block, self.start).released, doc.released_total), (1, 3))
		self.assertIsNone(group_blocks.release_due(block))  # nothing is released twice
		self.assertEqual(counter(self.start, "available"), 3)

		# After the cutoff a cancellation goes back to general sale, not to the block.
		cancel(stay, "Plans changed")
		self.assertEqual((counter(self.start), counter(self.start, "available")), (0, 4))

	def test_a_rolling_release_frees_each_night_in_turn(self):
		block = self.block(release_policy="Rolling", release_days=1)
		frappe.db.set_value("Hotel Property", CODE, "business_date", self.start)
		group_blocks.release_due(block)
		released = [bool(self.day(block, self.start + timedelta(days=d)).release_done) for d in range(3)]
		self.assertEqual(released, [True, True, False])
		self.assertEqual(frappe.db.get_value("Group Block", block, "status"), "Definite")
		self.assertEqual(counter(self.start + timedelta(days=2)), 2)

	def test_the_allotment_needs_free_rooms(self):
		block = self.block()
		with self.assertRaises(inventory.InventoryUnavailableError):
			group_blocks.set_allotment(block, [{"room_type": STD, "allotted": 5}])
		group_blocks.set_allotment(block, [{"room_type": STD, "block_date": self.start, "allotted": 4}])
		self.assertEqual((counter(self.start), counter(self.start + timedelta(days=1))), (4, 2))
		self.assertEqual(frappe.db.get_value("Group Block", block, "allotted_total"), 8)

	def test_the_counters_rebuild_to_the_same_answer(self):
		block = self.block()
		confirm(self.book(block, "Amani"))
		self.book(block, "Baraka", nights=1)
		self.assertEqual(inventory.reconcile(CODE, self.start, self.start + timedelta(days=3)), [])
		inventory.rebuild(CODE, self.start, self.start + timedelta(days=3))
		self.assertEqual([counter(self.start + timedelta(days=d)) for d in range(3)], [0, 1, 1])

	def test_the_master_folio_takes_the_room_charges(self):
		frappe.db.set_value("Hotel Property", CODE, "business_date", self.today)
		self.start = self.today
		block = self.block(cutoff_date=self.today - timedelta(days=1), master_charges="Room Charges")
		master = group_blocks.open_master_folio(block)
		self.assertEqual(frappe.db.get_value("Guest Folio", master, "payee_customer"), self.customer)

		stay = self.book(block, "Amani", nights=1)
		confirm(stay)
		assign_room(stay, f"{CODE}-101")
		for guest in frappe.get_all("Stay Guest", filters={"stay_reservation": stay}, pluck="name"):
			register_guest(guest)
		check_in(stay)
		self.assertGreater(flt(frappe.db.get_value("Guest Folio", master, "pending_total")), 0)

		night = frappe.get_all(
			"Stay Rate Night", filters={"stay_reservation": stay, "night_date": self.today}, pluck="name"
		)[0]
		night_audit.post_room_night(night, self.today)
		line = frappe.get_value(
			"Folio Transaction",
			{"guest_folio": master, "is_room_revenue": 1},
			["stay_reservation", "gross_amount", "room_number_snapshot"],
			as_dict=True,
		)
		# The line keeps the stay and room that consumed it.
		self.assertEqual((line.stay_reservation, flt(line.gross_amount)), (stay, 10000))
		self.assertEqual(line.room_number_snapshot, "101")
		own = frappe.db.get_value("Stay Reservation", stay, "default_folio")
		self.assertFalse(frappe.db.exists("Folio Transaction", {"guest_folio": own, "is_room_revenue": 1}))

		# The master folio is invoiced to the group's account, like any folio.
		from frappoint.vuna_hospitality.services import settlement

		settlement.settle(master, transfer_to_ar=True)
		invoice = frappe.db.get_value("Guest Folio", master, "sales_invoice")
		self.assertEqual(frappe.db.get_value("Sales Invoice", invoice, "customer"), self.customer)

	def test_who_may_manage_blocks(self):
		block = self.block()
		user = "group-block-agent@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc(
				{"doctype": "User", "email": user, "first_name": "Agent", "send_welcome_email": 0}
			).insert(ignore_permissions=True)
		frappe.get_doc("User", user).add_roles("Front Desk Agent")
		frappe.set_user(user)
		with self.assertRaises(frappe.PermissionError):
			group_blocks.release(block, "Group shrank")
		with self.assertRaises(frappe.PermissionError):
			group_blocks.set_status(block, "Cancelled", "Called off")
		frappe.set_user("Administrator")
		with self.assertRaises(frappe.ValidationError):
			group_blocks.set_status(block, "Cancelled")  # a reason is required
		group_blocks.set_status(block, "Cancelled", "Called off")
		self.assertEqual(counter(self.start), 0)
