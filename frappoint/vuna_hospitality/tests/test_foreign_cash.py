"""Foreign-currency cash: taking dollars at the desk, counting them, and refunds (R2-5, D-8)."""

from unittest.mock import patch

import frappe
from frappe.utils import flt

from frappoint.vuna_hospitality.services import cashiering
from frappoint.vuna_hospitality.services.cashiering import CashieringError
from frappoint.vuna_hospitality.tests.test_cashiering import (
	CASH,
	CashierTestCase,
	leaf_account,
	make_mode,
	make_payment_code,
)
from frappoint.vuna_hospitality.tests.test_folio import make_user

USD_CASH = "HSP Test Cash Foreign"
RATE = 130.0


class ForeignCashTestCase(CashierTestCase):
	CODE = "FXC"

	def setUp(self):
		super().setUp()
		company = self.prop.company
		# A currency the hotel doesn't use: dollars, or euros where the hotel's currency is dollars.
		self.foreign = "EUR" if self.prop.currency == "USD" else "USD"
		self.usd_account = self.usd_cash_account(company, self.foreign)
		make_mode(USD_CASH, "Cash", company, self.usd_account)
		make_payment_code("TCASHUSD", USD_CASH)
		frappe.get_doc(
			{
				"doctype": "Currency Exchange",
				"date": self.today,
				"from_currency": self.foreign,
				"to_currency": self.prop.currency,
				"exchange_rate": RATE,
				"for_buying": 1,
				"for_selling": 1,
			}
		).insert(ignore_permissions=True)

	@staticmethod
	def usd_cash_account(company, currency):
		label = f"HSP Test Cash {currency}"
		name = frappe.db.get_value("Account", {"company": company, "account_name": label})
		if name:
			return name
		parent = frappe.db.get_value(
			"Account", {"company": company, "account_type": "Cash", "is_group": 1}, "name"
		) or frappe.db.get_value("Account", {"company": company, "root_type": "Asset", "is_group": 1}, "name")
		return (
			frappe.get_doc(
				{
					"doctype": "Account",
					"account_name": label,
					"company": company,
					"parent_account": parent,
					"account_type": "Cash",
					"account_currency": currency,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def pay_usd(self, tendered, **kwargs):
		return cashiering.take_payment(
			self.CODE,
			[{"folio": kwargs.pop("folio_name", self.folio), "amount": kwargs.pop("amount", 0) or 1}],
			mode_of_payment=USD_CASH,
			tendered_amount=tendered,
			**kwargs,
		)


class TestForeignCash(ForeignCashTestCase):
	def test_dollars_credit_the_folio_at_todays_rate(self):
		cashiering.open_shift(self.CODE)
		options = cashiering.payment_options(self.CODE)
		self.assertEqual(
			(options["mode_currencies"][USD_CASH], options["rates"][self.foreign]), (self.foreign, RATE)
		)

		before = flt(self.balance())
		payment = frappe.get_doc("Folio Payment", self.pay_usd(20))
		self.assertEqual(
			(
				payment.tendered_currency,
				flt(payment.tendered_amount),
				payment.exchange_rate,
				flt(payment.amount),
			),
			(self.foreign, 20, RATE, 2600),
		)
		self.assertEqual(flt(self.balance()), before - 2600)
		entry = frappe.get_doc("Payment Entry", payment.payment_entry)
		# The dollar drawer receives the dollars; the guest's receivable is credited the converted amount.
		self.assertEqual(
			(entry.paid_to, flt(entry.received_amount), flt(entry.paid_amount)), (self.usd_account, 20, 2600)
		)
		self.assertEqual(flt(entry.base_received_amount), 2600)

	def test_a_supervisor_sets_another_rate_with_a_reason(self):
		cashiering.open_shift(self.CODE)
		agent = make_user("frappoint-fx-agent@example.com", "Front Desk Agent")
		frappe.set_user(agent)
		cashiering.open_shift(self.CODE)
		with self.assertRaises(frappe.PermissionError):
			self.pay_usd(20, rate=125)
		frappe.set_user("Administrator")
		with self.assertRaises(CashieringError):
			self.pay_usd(20, rate=125)  # a different rate needs a reason
		payment = frappe.get_doc(
			"Folio Payment", self.pay_usd(20, rate=125, rate_reason="Bank's buying rate this morning")
		)
		self.assertEqual(
			(flt(payment.amount), payment.rate_override_reason), (2500, "Bank's buying rate this morning")
		)

	def test_without_a_rate_today_a_supervisor_enters_one(self):
		cashiering.open_shift(self.CODE)
		with patch.object(cashiering, "exchange_rate", return_value=0.0):
			with self.assertRaises(CashieringError):
				self.pay_usd(20, rate_reason="No rate published")  # no rate at all
			payment = self.pay_usd(20, rate=128, rate_reason="No rate published today")
		self.assertEqual(flt(frappe.db.get_value("Folio Payment", payment, "amount")), 2560)

	def test_split_folios_must_add_up_to_the_converted_amount(self):
		cashiering.open_shift(self.CODE)
		second = self.second_folio()
		with self.assertRaises(CashieringError):
			cashiering.take_payment(
				self.CODE,
				[{"folio": self.folio, "amount": 1000}, {"folio": second, "amount": 1000}],
				mode_of_payment=USD_CASH,
				tendered_amount=20,
			)
		payment = cashiering.take_payment(
			self.CODE,
			[{"folio": self.folio, "amount": 1600}, {"folio": second, "amount": 1000}],
			mode_of_payment=USD_CASH,
			tendered_amount=20,
		)
		self.assertEqual(flt(frappe.db.get_value("Folio Payment", payment, "amount")), 2600)

	def second_folio(self):
		from frappoint.vuna_hospitality.services import settlement

		return settlement.add_folio(self.stay.name, "Company")

	def test_the_dollar_drawer_is_counted_in_dollars(self):
		cashier = make_user("frappoint-fx-cashier@example.com", "Cashier")
		frappe.set_user(cashier)
		shift = cashiering.open_shift(self.CODE, opening_float=1000)
		self.pay_usd(20)
		self.pay(500, mode=CASH)
		closed = cashiering.close_shift(
			shift, {CASH: 1500, USD_CASH: 18}, {USD_CASH: "A 2 dollar note went missing"}
		)
		counts = {row["mode_of_payment"]: row for row in closed["counts"]}
		self.assertEqual(
			(counts[USD_CASH]["currency"], counts[USD_CASH]["expected"], counts[USD_CASH]["variance"]),
			(self.foreign, 20, -2),
		)
		self.assertEqual((counts[CASH]["expected"], counts[CASH]["variance"]), (1500, 0))

		frappe.set_user("Administrator")
		cashiering.review_shift(shift, notes="Checked")
		journal = frappe.get_doc(
			"Journal Entry", frappe.db.get_value("Cashier Shift", shift, "journal_entry")
		)
		usd = next(row for row in journal.accounts if row.account == self.usd_account)
		self.assertEqual((flt(usd.credit_in_account_currency), flt(usd.credit)), (2, 2 * RATE))

	def test_refunds_are_paid_in_the_hotels_currency(self):
		cashiering.open_shift(self.CODE)
		payment = self.pay_usd(20)
		with self.assertRaises(CashieringError):
			cashiering.refund(payment, {self.folio: 1000}, reason="Overpaid")
		refund = cashiering.refund(payment, {self.folio: 1000}, reason="Overpaid", mode_of_payment=CASH)
		self.assertEqual(flt(frappe.db.get_value("Folio Payment", refund, "amount")), 1000)

	def test_the_float_stays_in_the_hotels_currency(self):
		self.assertEqual(cashiering.cash_mode_of_payment(self.prop.company, self.CODE), CASH)
		self.assertTrue(leaf_account(self.prop.company, account_type="Cash"))
