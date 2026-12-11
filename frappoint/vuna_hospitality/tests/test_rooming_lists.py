"""Rooming lists, billing agreements and commissions for groups (R2-3)."""

import base64
from datetime import timedelta

import frappe
from frappe.utils import flt, getdate

from frappoint.vuna_hospitality.services import group_blocks, rooming_lists, routing
from frappoint.vuna_hospitality.services.reservations import confirm, hold
from frappoint.vuna_hospitality.tests.test_group_blocks import STD, GroupBlockTestCase, counter


def row(reference, first_name, **values):
	return {
		"reference": reference,
		"first_name": first_name,
		"last_name": "TestGRP",
		"room_type": "STD",
		**values,
	}


class RoomingListTestCase(GroupBlockTestCase):
	def guests_of(self, stay):
		return frappe.get_all(
			"Stay Guest",
			filters={"stay_reservation": stay, "status": ["!=", "Removed"]},
			fields=["guest_name", "role", "age_category", "rooming_reference"],
			order_by="creation asc",
		)

	def stay_of(self, block, reference):
		guest = frappe.db.get_value(
			"Stay Guest", {"rooming_reference": reference, "status": ["!=", "Removed"]}, "stay_reservation"
		)
		return guest


class TestRoomingLists(RoomingListTestCase):
	def test_a_list_is_checked_before_anything_is_written(self):
		block = self.block()
		rows = [
			row("R1", "Amani"),
			row("", "Nameless"),
			row("R3", "Baraka", room_type="Penthouse"),
			row("R4", "Chausiku", share_with="R9"),
			row("R5", "Dalila", billing="Half and half"),
			row("R1", "Eshe"),
		]
		result = rooming_lists.preview(block, rows)
		result.pop("_rows")
		self.assertFalse(result["ok"])
		self.assertEqual([line["ok"] for line in result["rows"]], [True, False, False, False, False, False])
		self.assertIn("Reference R1 is also on line 1.", result["rows"][5]["errors"])

		applied = rooming_lists.apply(block, rows)
		self.assertFalse(applied["applied"])
		self.assertEqual(frappe.get_doc("Group Block", block).picked_up_total, 0)

	def test_a_list_books_rooms_companions_and_sharers(self):
		frappe.db.set_single_value("Hospitality Settings", "allow_independent_room_share", 1)
		block = self.block(rooms=3)
		result = rooming_lists.apply(
			block,
			[
				row("R1", "Amani", email="amani@example.com"),
				row("R2", "Baraka", share_with="R1"),
				row("R3", "Chausiku"),
				# A sharer with a bill of their own takes the host's room type and dates.
				row("R4", "Dalila", share_with="R3", separate_bill="Yes", room_type=""),
				row("R5", "Zawadi", share_with="R1", age_category="Child", child_age=6),
			],
		)
		self.assertTrue(result["applied"])
		self.assertEqual(result["placed"], 5)

		first = self.stay_of(block, "R1")
		self.assertEqual(
			[(guest.guest_name, guest.role, guest.rooming_reference) for guest in self.guests_of(first)],
			[
				("Amani TestGRP", "Primary", "R1"),
				("Baraka TestGRP", "Companion", "R2"),
				("Zawadi TestGRP", "Companion", "R5"),
			],
		)
		stay = frappe.db.get_value("Stay Reservation", first, ["status", "adults", "children"], as_dict=True)
		self.assertEqual((stay.status, stay.adults, stay.children), ("Confirmed", 2, 1))
		# Dalila keeps her own stay and bill in Chausiku's room: the room is counted once.
		third, fourth = self.stay_of(block, "R3"), self.stay_of(block, "R4")
		self.assertNotEqual(third, fourth)
		self.assertEqual(
			frappe.db.get_value("Stay Reservation", third, "room_occupancy"),
			frappe.db.get_value("Stay Reservation", fourth, "room_occupancy"),
		)
		self.assertEqual(counter(self.start), 1)  # two of the block's three rooms are taken

	def test_loading_again_updates_by_reference(self):
		block = self.block(rooms=3)
		rooming_lists.apply(
			block,
			[row("R1", "Amani"), row("R2", "Baraka", share_with="R1"), row("R3", "Chausiku")],
		)
		first, third = self.stay_of(block, "R1"), self.stay_of(block, "R3")

		result = rooming_lists.apply(
			block,
			[
				row("R1", "Imani", email="imani@example.com"),  # someone else takes the room
				row("R3", "Chausiku", departure=self.start + timedelta(days=2)),
			],
		)
		self.assertTrue(result["applied"])
		self.assertEqual(result["new_stays"], 0)
		self.assertEqual([item["reference"] for item in result["not_in_list"]], ["R2"])
		self.assertEqual(self.stay_of(block, "R1"), first)
		primary = next(guest for guest in self.guests_of(first) if guest.role == "Primary")
		self.assertEqual((primary.guest_name, primary.rooming_reference), ("Imani TestGRP", "R1"))
		self.assertTrue(
			frappe.db.exists(
				"Stay Guest", {"stay_reservation": first, "guest_name": "Amani TestGRP", "status": "Removed"}
			)
		)
		self.assertEqual(
			getdate(frappe.db.get_value("Stay Reservation", third, "departure_date")),
			self.start + timedelta(days=2),
		)

	def test_beyond_the_allotment_needs_a_reason(self):
		block = self.block(rooms=1)
		rows = [row("R1", "Amani"), row("R2", "Baraka")]
		checked = rooming_lists.preview(block, rows)
		self.assertTrue(checked["needs_override"])
		self.assertFalse(rooming_lists.apply(block, rows)["applied"])

		partial = rooming_lists.apply(block, rows, place_valid_only=True)
		self.assertEqual(
			(partial["placed"], [item["reference"] for item in partial["to_correct"]]), (1, ["R2"])
		)

		done = rooming_lists.apply(block, rows, override_reason="Second room agreed with the couple")
		self.assertTrue(done["ok"])
		self.assertEqual(
			frappe.db.get_value("Stay Reservation", self.stay_of(block, "R2"), "block_overflow_reason"),
			"Second room agreed with the couple",
		)

	def test_billing_instructions_route_to_the_master_folio(self):
		block = self.block(rooms=3, master_charges="Room Charges")
		master = group_blocks.open_master_folio(block)
		rooming_lists.apply(
			block,
			[
				row("R1", "Amani"),
				row("R2", "Baraka", billing="Guest Pays"),
				row("R3", "Chausiku", billing="All Charges to Group"),
			],
		)

		def routes(reference):
			return frappe.get_all(
				"Charge Routing Rule",
				filters={
					"stay_reservation": self.stay_of(block, reference),
					"is_active": 1,
					"target_folio": master,
				},
				pluck="route",
			)

		self.assertEqual((routes("R1"), routes("R2"), routes("R3")), (["Room Charges"], [], ["All Charges"]))

	def test_a_spreadsheet_is_read_by_its_column_names(self):
		csv = "Ref,First name,Surname,Room,Share with\nR1,Amani,TestGRP,STD,\nR2,Baraka,TestGRP,STD,R1\n"
		rows = rooming_lists.read_file("list.csv", base64.b64encode(csv.encode()).decode())
		self.assertEqual(
			rows,
			[
				{"reference": "R1", "first_name": "Amani", "last_name": "TestGRP", "room_type": "STD"},
				{
					"reference": "R2",
					"first_name": "Baraka",
					"last_name": "TestGRP",
					"room_type": "STD",
					"share_with": "R1",
				},
			],
		)
		with self.assertRaises(rooming_lists.RoomingListError):
			rooming_lists.read_file("list.csv", base64.b64encode(b"Name,Room\nAmani,STD\n").decode())


class TestBillingAgreements(RoomingListTestCase):
	def agreement(self, customer, *routes):
		return frappe.get_doc(
			{
				"doctype": "Charge Routing Template",
				"customer": customer,
				"rules": [{"route": route} for route in routes],
			}
		).insert(ignore_permissions=True)

	def test_a_company_stay_sends_its_charges_to_the_company(self):
		self.agreement(self.customer, "Room Charges")
		request = self.stay_request("Amani", arrival=self.today + timedelta(days=1))
		request["rate_plan"] = self.plan.name
		summary = hold(
			"GRP",
			[request],
			booking_details={"booking_source": "Phone Calls", "booker_customer": self.customer},
		)
		stay = summary["created"][0]
		confirm(stay)
		rule = frappe.get_value(
			"Charge Routing Rule",
			{"stay_reservation": stay, "is_active": 1},
			["route", "target_folio"],
			as_dict=True,
		)
		self.assertEqual(rule.route, "Room Charges")
		folio_row = frappe.db.get_value(
			"Guest Folio", rule.target_folio, ["stay_reservation", "payee_customer"], as_dict=True
		)
		self.assertEqual((folio_row.stay_reservation, folio_row.payee_customer), (stay, self.customer))
		self.assertGreater(flt(frappe.db.get_value("Guest Folio", rule.target_folio, "pending_total")), 0)

	def test_a_group_agreement_goes_to_the_master_folio(self):
		self.agreement(self.customer, "Room Charges")
		block = self.block()
		master = group_blocks.open_master_folio(block)
		stay = self.book(block, "Amani")
		confirm(stay)
		self.assertEqual(
			frappe.get_all(
				"Charge Routing Rule",
				filters={"stay_reservation": stay, "is_active": 1},
				pluck="target_folio",
			),
			[master],
		)
		self.assertEqual(routing.template_customer(stay), self.customer)


class TestGroupCommission(RoomingListTestCase):
	def test_a_blocks_partner_earns_commission_on_its_invoices(self):
		partner = "HSP Test Safari Agents"
		if not frappe.db.exists("Sales Partner", partner):
			frappe.get_doc(
				{
					"doctype": "Sales Partner",
					"partner_name": partner,
					"commission_rate": 10,
					"territory": frappe.db.get_value("Territory", {"is_group": 0}, "name"),
				}
			).insert(ignore_permissions=True)
		block = self.block(sales_partner=partner)
		stay = self.book(block, "Amani")
		booking = frappe.db.get_value("Stay Reservation", stay, "hotel_booking")
		self.assertEqual(frappe.db.get_value("Hotel Booking", booking, "sales_partner"), partner)
		self.assertEqual(frappe.db.get_value("Group Block", block, "master_booking"), booking)
		_ = STD
