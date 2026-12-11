"""Outlets: restaurant and bar bills charged to the room through ERPNext POS (design §18.4;
decision D-5; plan R2-4).

Outlets keep selling with ERPNext's own POS (POS Profile, POS Invoice, POS Opening and Closing
Entries). A bill paid with the **Room Post** Mode of Payment (Hospitality Settings) for an
in-house guest ("Charge to Room (Guest)" on the invoice) goes on the guest's folio:

- **Checks**, before the invoice is saved: the guest is checked in at a property of the invoice's
  company, may charge to the room (the primary guest, or All charge privileges), Room Post pays
  the whole bill, and its payment row's account is the property's Room Post Clearing Account.
- **On submit**, each line posts to the folio routing picks for that guest (posting key
  `pos:<invoice>:<line>`, so a retry never posts twice), with its share of the bill's tax, and a
  package allowance that covers the item (breakfast) offsets it.
- **Returns** post credits for the returned lines; **cancelling** the invoice reverses its lines
  (refused once they are invoiced: issue a credit note on the folio instead).

**Accounting (D-5).** The POS invoice records the revenue and tax, and its Room Post payment debits
the Room Post Clearing Account instead of cash. The folio lines are "Externally Accounted": the
folio's Sales Invoice bills them at their gross, with no tax, against the clearing account, which
moves the amount to the payee's receivable and brings the clearing account back to zero. Revenue
and tax are recorded once, by the outlet:

    POS invoice (consolidated at POS closing)   Dr Room Post Clearing   1,160
                                                 Cr Food revenue         1,000
                                                 Cr VAT                    160
    Folio Sales Invoice (at settlement)          Dr Guest / company AR   1,160
                                                 Cr Room Post Clearing   1,160
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate

from frappoint.vuna_hospitality.services.feature_flag import hospitality_job
from frappoint.vuna_hospitality.services.money import from_minor, to_minor

EXTERNALLY_ACCOUNTED = "Externally Accounted"
STAY = "Stay Reservation"
STAY_GUEST = "Stay Guest"
IN_HOUSE = ("In House", "Due Out")
GUEST_FIELD = "custom_room_post_stay_guest"
ROOM_FIELD = "custom_room_post_room"


class RoomPostError(frappe.ValidationError):
	pass


def room_post_mode() -> str | None:
	"""Hospitality Settings' Room Post Mode of Payment, else the default "Room Post" one."""
	mode = frappe.db.get_single_value("Hospitality Settings", "room_post_mode_of_payment")
	if mode:
		return mode
	return "Room Post" if frappe.db.exists("Mode of Payment", "Room Post") else None


def _is_outlet_sale(doc) -> bool:
	"""A POS sale: a POS Invoice, or a Sales Invoice made at the POS. Not a POS closing's
	consolidated invoice (its POS Invoices posted already) and not a folio's own invoice."""
	if doc.doctype == "POS Invoice":
		return True
	return bool(
		cint(doc.get("is_pos")) and not cint(doc.get("is_consolidated")) and not doc.get("custom_guest_folio")
	)


def _room_post_minor(doc) -> int:
	mode = room_post_mode()
	return sum(
		to_minor(row.amount, doc.currency)
		for row in doc.get("payments") or []
		if mode and row.mode_of_payment == mode
	)


def _bill_minor(doc) -> int:
	return to_minor(flt(doc.rounded_total) or flt(doc.grand_total), doc.currency)


# --------------------------------------------------------------------------- checks


@hospitality_job
def validate_room_post(doc, method=None) -> None:
	"""Before a POS sale is saved: if it is charged to a room, check it can be."""
	if not _is_outlet_sale(doc):
		return
	if cint(doc.get("is_return")) and doc.get("return_against") and not doc.get(GUEST_FIELD):
		# A return goes back to the guest the sale was charged to.
		doc.set(GUEST_FIELD, frappe.db.get_value(doc.doctype, doc.return_against, GUEST_FIELD))
	posted = _room_post_minor(doc)
	if not posted:
		if doc.get(GUEST_FIELD):
			frappe.throw(
				_("Pay with {0} to charge the bill to {1}'s room, or clear the guest.").format(
					room_post_mode() or _("Room Post"),
					frappe.db.get_value(STAY_GUEST, doc.get(GUEST_FIELD), "guest_name"),
				),
				RoomPostError,
			)
		return
	if not doc.get(GUEST_FIELD):
		frappe.throw(_("Choose the in-house guest to charge the bill to (Charge to Room)."), RoomPostError)
	guest = _guest(doc.get(GUEST_FIELD), doc.company, allow_departed=cint(doc.get("is_return")))
	if abs(posted) != abs(_bill_minor(doc)):
		frappe.throw(
			_("Room Post must pay the whole bill ({0}). Pay it all to the room, or all another way.").format(
				frappe.format(
					from_minor(abs(_bill_minor(doc)), doc.currency),
					{"fieldtype": "Currency", "options": doc.currency},
				)
			),
			RoomPostError,
		)
	clearing = frappe.db.get_value("Hotel Property", guest.property, "room_post_clearing_account")
	if not clearing:
		frappe.throw(
			_("Set the Room Post Clearing Account on property {0} before charging bills to rooms.").format(
				guest.property
			),
			RoomPostError,
		)
	mode = room_post_mode()
	for row in doc.payments:
		if row.mode_of_payment == mode and row.account != clearing:
			frappe.throw(
				_(
					"The {0} payment goes to {1}, but it must go to the Room Post Clearing Account {2}. Set that account on the Mode of Payment for this company."
				).format(mode, row.account or _("no account"), clearing),
				RoomPostError,
			)
	if doc.currency != frappe.db.get_value("Hotel Property", guest.property, "currency"):
		frappe.throw(_("Charge a room only in the hotel's own currency."), RoomPostError)
	doc.set(ROOM_FIELD, guest.room_number)


def _guest(stay_guest: str, company: str, allow_departed: bool = False) -> frappe._dict:
	from frappoint.vuna_hospitality.services.folio import _room_snapshot

	guest = frappe.db.get_value(
		STAY_GUEST,
		stay_guest,
		["name", "guest_name", "status", "role", "charge_privileges", "stay_reservation", "property"],
		as_dict=True,
	)
	if not guest:
		frappe.throw(_("Stay Guest {0} does not exist.").format(stay_guest), RoomPostError)
	if frappe.db.get_value("Hotel Property", guest.property, "company") != company:
		frappe.throw(
			_("{0} is staying at a hotel of another company.").format(guest.guest_name), RoomPostError
		)
	stay_status = frappe.db.get_value(STAY, guest.stay_reservation, "status")
	if not allow_departed and (guest.status != "Checked In" or stay_status not in IN_HOUSE):
		frappe.throw(
			_("{0} isn't checked in, so the bill can't go to the room.").format(guest.guest_name),
			RoomPostError,
		)
	if guest.role != "Primary" and guest.charge_privileges != "All":
		frappe.throw(
			_(
				"{0} can't charge to the room. Give them All charge privileges on the stay, or charge the primary guest."
			).format(guest.guest_name),
			RoomPostError,
		)
	guest.room_number = _room_snapshot(guest.stay_reservation).room_number
	return guest


# --------------------------------------------------------------------------- posting


@hospitality_job
def on_submit(doc, method=None) -> None:
	if not _is_outlet_sale(doc) or not _room_post_minor(doc):
		return
	post_bill(doc)


def post_bill(doc) -> list[str]:
	"""Post the bill's lines to the guest's folio (credits for a return). Returns the lines."""
	from frappoint.vuna_hospitality.services import allowances, folio, routing
	from frappoint.vuna_hospitality.services.event_log import log_event

	guest = frappe.db.get_value(
		STAY_GUEST, doc.get(GUEST_FIELD), ["name", "stay_reservation", "property", "guest_name"], as_dict=True
	)
	stay = guest.stay_reservation
	business_date = getdate(frappe.db.get_value("Hotel Property", guest.property, "business_date"))
	is_return = cint(doc.get("is_return"))
	original_folio = _original_folio(doc) if is_return else None
	outlet = doc.get("pos_profile") or _("Outlet")
	shares = _shares(doc)
	posted = []
	rules = routing.stay_rules(stay)
	for row in doc.items:
		gross, tax = shares[row.name]
		if not gross:
			continue
		code = folio.resolve_charge_code(row.item_code)
		target = original_folio or routing.destination(stay, code.name, None, rules, stay_guest=guest.name)
		if (
			not original_folio
			and frappe.db.get_value(folio.FOLIO, target, "status") not in folio.POSTABLE_STATUSES
		):
			target = folio.postable_stay_folio(stay)
		result = folio.post(
			target,
			code.name,
			from_minor(abs(gross), doc.currency),
			posting_key=f"pos:{doc.name}:{row.name}",
			direction=folio.CREDIT if is_return else None,
			quantity=abs(flt(row.qty)) or 1,
			unit_rate=abs(flt(row.rate)),
			tax_amount=from_minor(abs(tax), doc.currency),
			item=row.item_code,
			description=(_("Return: {0} ({1} {2})") if is_return else _("{0} ({1} {2})")).format(
				row.item_name, outlet, doc.name
			)[:140],
			business_date=business_date,
			service_date=doc.posting_date,
			source_doctype=doc.doctype,
			source_name=doc.name,
			source_line=row.name,
			stay_guest=guest.name,
			accounting_mode=EXTERNALLY_ACCOUNTED,
		)
		posted.append(result["name"])
		if result["created"] and not is_return:
			# Breakfast and other package allowances cover what they include (F9).
			allowances.offset_charge(result["name"])
	if posted:
		log_event(
			STAY,
			stay,
			"Outlet Return Posted" if is_return else "Outlet Bill Posted",
			data={
				"invoice": doc.name,
				"doctype": doc.doctype,
				"outlet": outlet,
				"lines": posted,
				"guest": guest.guest_name,
			},
		)
		folio.refresh_stay_pending(stay)
	return posted


def _shares(doc) -> dict:
	"""{item row: (gross, tax)} in minor units: the bill's total and tax split over its lines by
	their net amounts, adding up to the bill exactly (the last line takes the rounding)."""
	currency = doc.currency
	total = _bill_minor(doc)
	tax_total = to_minor(doc.total_taxes_and_charges, currency)
	weights = [(row.name, to_minor(row.net_amount or row.amount, currency)) for row in doc.items]
	weight_total = sum(weight for _name, weight in weights) or 1
	shares, gross_left, tax_left = {}, total, tax_total
	for index, (name, weight) in enumerate(weights):
		if index == len(weights) - 1:
			shares[name] = (gross_left, tax_left)
			break
		gross = round(total * weight / weight_total)
		tax = round(tax_total * weight / weight_total)
		shares[name] = (gross, tax)
		gross_left -= gross
		tax_left -= tax
	return shares


def _original_folio(doc) -> str | None:
	"""A return credits the folio the sale was charged to, while it still takes postings."""
	from frappoint.vuna_hospitality.services import folio

	if not doc.get("return_against"):
		return None
	name = frappe.db.get_value(
		folio.TRANSACTION,
		{"posting_key": ["like", f"pos:{doc.return_against}:%"], "docstatus": 1},
		"guest_folio",
	)
	if name and frappe.db.get_value(folio.FOLIO, name, "status") in folio.POSTABLE_STATUSES:
		return name
	return None


@hospitality_job
def on_cancel(doc, method=None) -> None:
	"""A cancelled POS sale takes its lines off the folio again."""
	if not _is_outlet_sale(doc):
		return
	from frappoint.vuna_hospitality.services import allowances, folio

	# The folio lines stay, as the history of the charge; their reversals below cancel them out.
	doc.ignore_linked_doctypes = tuple({*(doc.get("ignore_linked_doctypes") or ()), folio.TRANSACTION})
	lines = frappe.get_all(
		folio.TRANSACTION,
		filters={"posting_key": ["like", f"pos:{doc.name}:%"], "docstatus": 1},
		fields=["name", "sales_invoice", "stay_reservation"],
	)
	reason = _("{0} {1} was cancelled").format(_(doc.doctype), doc.name)
	for line in lines:
		if line.sales_invoice:
			frappe.throw(
				_(
					"The bill is already on the guest's invoice {0}. Issue a credit note on the folio instead of cancelling it."
				).format(line.sales_invoice),
				RoomPostError,
			)
		if frappe.db.exists(folio.TRANSACTION, {"reverses": line.name, "docstatus": 1}):
			continue
		allowances.restore_for_reversal(line.name, reason)
		folio.reverse_transaction(line.name, reason)
	for stay in {line.stay_reservation for line in lines}:
		folio.refresh_stay_pending(stay)
