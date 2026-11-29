"""Outlets: POS bills charged to the room, and Guest Service Orders (R2-4)."""

import frappe
from frappe.utils import flt

from frappoint.vuna_hospitality.services import outlets, service_orders, settlement
from frappoint.vuna_hospitality.tests.test_cashiering import leaf_account, make_mode
from frappoint.vuna_hospitality.tests.test_settlement import (
	FACIAL,
	SettlementTestCase,
	make_company_customer,
)
from frappoint.vuna_hospitality.tests.utils import hospitality_enabled

ROOM_POST = "HSP Test Room Post"
MASSAGE = "HSP-TEST-DEEP-TISSUE"


class OutletTestCase(SettlementTestCase):
	CODE = "OUT"

	def setUp(self):
		super().setUp()
		# The POS hooks are hospitality commands: switch the module on for each test, so the tests
		# don't depend on the site's setting (CI's test site has it off).
		self._hospitality = hospitality_enabled(True)
		self._hospitality.__enter__()
		company = self.prop.company
		self.clearing = self.clearing_account(company)
		make_mode(ROOM_POST, "General", company, self.clearing)
		frappe.db.set_value("Hotel Property", self.CODE, "room_post_clearing_account", self.clearing)
		frappe.db.set_single_value("Hospitality Settings", "room_post_mode_of_payment", ROOM_POST)
		self.primary = frappe.db.get_value(
			"Stay Guest", {"stay_reservation": self.stay.name, "role": "Primary"}, "name"
		)

	def tearDown(self):
		self._hospitality.__exit__(None, None, None)
		super().tearDown()
		frappe.clear_document_cache("Hospitality Settings", "Hospitality Settings")

	@staticmethod
	def clearing_account(company):
		name = frappe.db.get_value(
			"Account", {"company": company, "account_name": "HSP Test Room Post Clearing"}
		)
		if name:
			return name
		parent = frappe.db.get_value(
			"Account", {"company": company, "root_type": "Asset", "is_group": 1, "account_type": ""}, "name"
		) or frappe.db.get_value("Account", {"company": company, "root_type": "Asset", "is_group": 1}, "name")
		return (
			frappe.get_doc(
				{
					"doctype": "Account",
					"account_name": "HSP Test Room Post Clearing",
					"company": company,
					"parent_account": parent,
					"root_type": "Asset",
					# ERPNext wants a Bank, Cash or Receivable account on a Mode of Payment.
					"account_type": "Bank",
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def pos_sale(self, items, guest=None, mode=ROOM_POST, account=None, submit=True, amount=None, **values):
		"""A POS Sales Invoice for `items` [(item, qty, rate)], paid in full with `mode`."""
		invoice = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"is_pos": 1,
				"company": self.prop.company,
				# The outlet's walk-in Customer: its own, so the test doesn't depend on others' data.
				"customer": make_company_customer("HSP Test Outlet Walk-in"),
				"currency": self.currency,
				"posting_date": self.today,
				"set_posting_time": 1,
				"items": [{"item_code": item, "qty": qty, "rate": rate} for item, qty, rate in items],
				"custom_room_post_stay_guest": guest if guest is not None else self.primary,
				**values,
			}
		)
		invoice.set_missing_values()
		invoice.taxes_and_charges = None
		invoice.set("taxes", [])
		invoice.calculate_taxes_and_totals()
		invoice.append(
			"payments",
			{
				"mode_of_payment": mode,
				"amount": amount if amount is not None else invoice.grand_total,
				"account": account or self.clearing,
			},
		)
		invoice.calculate_taxes_and_totals()
		invoice.insert(ignore_permissions=True)
		if submit:
			invoice.submit()
		return invoice

	def folio_lines(self, invoice):
		return frappe.get_all(
			"Folio Transaction",
			filters={"source_name": invoice, "docstatus": 1},
			fields=["guest_folio", "direction", "gross_amount", "accounting_mode", "stay_guest", "reverses"],
			order_by="creation asc",
		)


class TestRoomPost(OutletTestCase):
	def test_a_bill_charged_to_the_room_posts_to_the_folio_once(self):
		before = flt(self.balance())
		invoice = self.pos_sale([(MASSAGE, 1, 2000), (FACIAL, 2, 500)])
		self.assertEqual(invoice.custom_room_post_room, "101")
		lines = self.folio_lines(invoice.name)
		self.assertEqual([flt(line.gross_amount) for line in lines], [2000, 1000])
		self.assertEqual({line.accounting_mode for line in lines}, {"Externally Accounted"})
		self.assertEqual({line.guest_folio for line in lines}, {self.folio})
		self.assertEqual(flt(self.balance()), before + 3000)
		outlets.post_bill(invoice)  # a retry posts nothing more
		self.assertEqual(len(self.folio_lines(invoice.name)), 2)

	def test_the_folio_invoice_clears_the_room_post_account(self):
		invoice = self.pos_sale([(MASSAGE, 1, 2000)])
		lines = settlement.invoice_lines(
			settlement.billable_lines(self.folio, self.currency), self.currency, self.clearing
		)
		cleared = [line for line in lines["items"] if line["income_account"] == self.clearing]
		# Billed at its gross with no tax: the POS invoice already recorded the revenue and tax.
		self.assertEqual([line["net"] for line in cleared], [200000])
		self.assertTrue(invoice.name)
		with self.assertRaises(settlement.SettlementError):
			settlement.invoice_lines(
				settlement.billable_lines(self.folio, self.currency), self.currency, None
			)

	def test_settling_the_folio_brings_the_clearing_account_back_to_zero(self):
		invoice = self.pos_sale([(MASSAGE, 1, 2000)])
		self.check_out()
		self.pay(flt(self.balance()))
		result = settlement.settle(self.folio)
		folio_invoice = result["sales_invoice"]
		self.assertTrue(folio_invoice)

		def balance(account, voucher):
			rows = frappe.get_all(
				"GL Entry",
				filters={"account": account, "voucher_no": voucher, "is_cancelled": 0},
				fields=["debit", "credit"],
			)
			return sum(flt(row.debit) - flt(row.credit) for row in rows)

		# The POS sale put the bill in the clearing account; the folio invoice takes it out.
		self.assertEqual(balance(self.clearing, invoice.name), 2000)
		self.assertEqual(balance(self.clearing, folio_invoice), -2000)
		# The outlet's revenue is recorded once, by the POS sale: the folio invoice credits only
		# the clearing account for it, not an income account.
		income = frappe.db.get_value(
			"Sales Invoice Item", {"parent": folio_invoice, "income_account": self.clearing}, "amount"
		)
		self.assertEqual(flt(income), 2000)

	def test_the_checks_before_a_bill_goes_to_a_room(self):
		with self.assertRaises(outlets.RoomPostError):
			self.pos_sale([(MASSAGE, 1, 2000)], guest="", submit=False)  # no guest chosen
		with self.assertRaises(outlets.RoomPostError):
			self.pos_sale([(MASSAGE, 1, 2000)], amount=1000, submit=False)  # part of the bill only
		other = leaf_account(self.prop.company, account_type="Cash")
		with self.assertRaises(outlets.RoomPostError):
			self.pos_sale([(MASSAGE, 1, 2000)], account=other, submit=False)  # not the clearing account
		companion = frappe.get_doc("Stay Guest", self.primary)
		frappe.db.set_value("Stay Guest", self.primary, "role", "Companion")
		frappe.db.set_value("Stay Guest", self.primary, "charge_privileges", "Room Charges")
		with self.assertRaises(outlets.RoomPostError):
			self.pos_sale([(MASSAGE, 1, 2000)], submit=False)  # may not charge outlet bills
		self.assertTrue(companion.name)

	def test_a_cancelled_bill_comes_off_the_folio(self):
		before = flt(self.balance())
		invoice = self.pos_sale([(MASSAGE, 1, 2000)])
		invoice.cancel()
		lines = self.folio_lines(invoice.name)
		self.assertEqual(
			len([line for line in lines if line.reverses]), 0
		)  # reversals carry their own source
		self.assertEqual(flt(self.balance()), before)

	def test_a_sale_paid_another_way_is_left_alone(self):
		cash = frappe.get_all(
			"Mode of Payment Account",
			filters={"company": self.prop.company, "parent": "HSP Test Cash"},
			pluck="default_account",
		)[0]
		invoice = self.pos_sale([(MASSAGE, 1, 2000)], guest="", mode="HSP Test Cash", account=cash)
		self.assertEqual(self.folio_lines(invoice.name), [])


class TestServiceOrders(OutletTestCase):
	def order(self, lines, **values):
		return service_orders.create_order(
			self.stay.name, lines, values.pop("order_type", "Laundry"), **values
		)

	def test_fulfilling_an_order_charges_the_guest(self):
		before = flt(self.balance())
		name = self.order([{"item": MASSAGE, "qty": 2, "rate": 750}], external_reference="Tag 41")
		self.assertEqual(frappe.db.get_value("Guest Service Order", name, "status"), "Open")
		self.assertEqual(flt(self.balance()), before)  # nothing is charged until it is delivered
		result = service_orders.fulfil(name)
		self.assertEqual(len(result["posted"]), 1)
		self.assertEqual(flt(self.balance()), before + 1500)
		self.assertEqual(service_orders.fulfil(name)["posted"], [])  # delivering again charges nothing more
		line = frappe.db.get_value(
			"Folio Transaction",
			result["posted"][0],
			["accounting_mode", "stay_guest", "source_doctype"],
			as_dict=True,
		)
		self.assertEqual(
			(line.accounting_mode, line.stay_guest, line.source_doctype),
			("Deferred to Folio Invoice", self.primary, "Guest Service Order"),
		)

	def test_free_items_need_a_manager_and_a_reason(self):
		with self.assertRaises(service_orders.ServiceOrderError):
			self.order([{"item": MASSAGE, "billing": "Complimentary"}])
		name = self.order(
			[{"item": MASSAGE, "billing": "Complimentary"}, {"item": FACIAL, "rate": 300}],
			authorization_reason="Apology for the late room",
		)
		self.assertEqual(frappe.db.get_value("Guest Service Order", name, "total"), 300)
		self.assertEqual(len(service_orders.fulfil(name)["posted"]), 1)

	def test_cancelling_a_delivered_order_takes_its_charges_off(self):
		before = flt(self.balance())
		name = self.order([{"item": MASSAGE, "rate": 1200}])
		service_orders.fulfil(name)
		with self.assertRaises(frappe.ValidationError):
			service_orders.cancel(name, "")
		service_orders.cancel(name, "Charged to the wrong room")
		self.assertEqual(frappe.db.get_value("Guest Service Order", name, "status"), "Cancelled")
		self.assertEqual(flt(self.balance()), before)

	def test_an_order_for_a_departed_stay_is_refused(self):
		frappe.db.set_value("Stay Reservation", self.stay.name, "status", "Checked Out")
		with self.assertRaises(service_orders.ServiceOrderError):
			self.order([{"item": MASSAGE}])
