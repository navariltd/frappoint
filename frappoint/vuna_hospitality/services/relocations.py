"""Overbooking and relocation (walks) (design §14.7, §6; plan R2-6).

**Overbooking** exists only where a Room Type's overbooking limit is above zero, and only when a
manager books into it with a reason (`reservations.hold`, `overbooking_reason`): it never comes
from a race, because the inventory lock counts the limit only for that authorised hold.
`overbooked_nights` lists the nights ahead where a room type has more stays than rooms, so the
desk sees a walk coming.

**Relocating** a guest the hotel can't accommodate (a manager's action) records a Guest
Relocation (the partner hotel, nights, transport, cost and what the guest was told) and cancels
the stay with no cancellation fee and no cancellation message, marked Relocated, so statistics
count walks apart from guest cancellations. A deposit goes back as for any fee-free cancellation.
The hotel pays the partner hotel and the transport: that cost posts to the property's Relocation
House Account with its Relocation Charge Code (a Paid-out code), never to the guest.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate, now_datetime

from frappoint.vuna_hospitality.constants import RELOCATION_ROLES
from frappoint.vuna_hospitality.services.event_log import log_event
from frappoint.vuna_hospitality.services.money import from_minor, to_minor

RELOCATION = "Guest Relocation"
STAY = "Stay Reservation"
SERVICE_FLAG = "from_relocation_service"
RELOCATED = "Relocated"
REASONS = ("Overbooked", "Room Out of Order", "Other")
# A guest who is booked and hasn't arrived: the only stays a hotel walks.
RELOCATABLE_STATUSES = ("Confirmed", "Due In")
DEFAULT_LOOKAHEAD_DAYS = 14


class RelocationError(frappe.ValidationError):
	pass


def can_relocate() -> bool:
	return bool(set(RELOCATION_ROLES) & set(frappe.get_roles()))


def relocate(
	stay_name: str,
	partner_property: str,
	*,
	reason: str = "Overbooked",
	reason_notes: str | None = None,
	partner_contact: str | None = None,
	partner_confirmation: str | None = None,
	nights: int | None = None,
	room_cost=0,
	transport_cost=0,
	transport: str | None = None,
	guest_communication: str | None = None,
) -> dict:
	"""Walk an arriving guest to a partner hotel. Returns {"relocation", "transaction"}."""
	from frappoint.vuna_hospitality.services import folio, house_accounts, reservations

	if not can_relocate():
		raise frappe.PermissionError(_("Only a Front Desk or Hospitality Manager can relocate a guest."))
	stay = reservations._lock_stay(stay_name)
	if stay.status not in RELOCATABLE_STATUSES:
		frappe.throw(
			_("Stay {0} is {1}. Only a booked guest who hasn't arrived is relocated.").format(
				stay.name, _(stay.status)
			),
			RelocationError,
		)
	partner_property = (partner_property or "").strip()
	if not partner_property:
		frappe.throw(_("Name the partner hotel."), RelocationError)
	if reason not in REASONS:
		frappe.throw(_("Choose why: {0}.").format(", ".join(REASONS)), RelocationError)
	prop = frappe.db.get_value(
		"Hotel Property",
		stay.property,
		["name", "currency", "relocation_house_account", "relocation_charge_code"],
		as_dict=True,
	)
	currency = prop.currency
	room_minor, transport_minor = to_minor(flt(room_cost), currency), to_minor(flt(transport_cost), currency)
	if room_minor < 0 or transport_minor < 0:
		frappe.throw(_("Costs can't be negative."), RelocationError)
	total_minor = room_minor + transport_minor
	if total_minor and not (prop.relocation_house_account and prop.relocation_charge_code):
		frappe.throw(
			_(
				"Set the property's Relocation House Account and Relocation Charge Code to record what the relocation costs."
			),
			RelocationError,
		)
	nights = cint(nights) or max((getdate(stay.departure_date) - getdate(stay.arrival_date)).days, 1)

	doc = frappe.get_doc(
		{
			"doctype": RELOCATION,
			"property": stay.property,
			"stay_reservation": stay.name,
			"hotel_booking": stay.hotel_booking,
			"guest_name": stay.lead_guest_name,
			"room_type": stay.room_type,
			"reason": reason,
			"reason_notes": (reason_notes or "").strip() or None,
			"relocated_at": now_datetime(),
			"relocated_by": frappe.session.user,
			"partner_property": partner_property[:140],
			"partner_contact": (partner_contact or "").strip() or None,
			"partner_confirmation": (partner_confirmation or "").strip() or None,
			"from_date": stay.arrival_date,
			"nights": nights,
			"transport": (transport or "").strip() or None,
			"currency": currency,
			"room_cost": from_minor(room_minor, currency),
			"transport_cost": from_minor(transport_minor, currency),
			"total_cost": from_minor(total_minor, currency),
			"house_account": prop.relocation_house_account if total_minor else None,
			"guest_communication": (guest_communication or "").strip() or None,
		}
	)
	doc.flags[SERVICE_FLAG] = True
	doc.insert(ignore_permissions=True)

	transaction = None
	if total_minor:
		house_accounts.check_can_post(prop.relocation_house_account)
		result = folio.post(
			house_accounts.ensure_folio(prop.relocation_house_account),
			prop.relocation_charge_code,
			from_minor(total_minor, currency),
			posting_key=f"reloc:{doc.name}",
			description=_("Relocation: {0} to {1}").format(stay.lead_guest_name, partner_property)[:140],
			source_doctype=RELOCATION,
			source_name=doc.name,
			reason=_("Guest relocated from stay {0}").format(stay.name),
			approved_by=frappe.session.user,
		)
		transaction = result["name"]
		doc.db_set("folio_transaction", transaction, update_modified=False)

	cancel_reason = _("Relocated to {0}").format(partner_property)
	reservations.cancel(stay.name, cancel_reason, charge_fee=False, notify=False)
	frappe.db.set_value(
		STAY, stay.name, {"sub_status": RELOCATED, "guest_relocation": doc.name}, update_modified=False
	)
	log_event(
		STAY,
		stay.name,
		"Guest Relocated",
		reason=cancel_reason,
		data={"relocation": doc.name, "partner": partner_property, "cost": doc.total_cost},
	)
	return {"relocation": doc.name, "transaction": transaction}


# --------------------------------------------------------------------------- reading


def overbooked_nights(property_name: str, days: int = DEFAULT_LOOKAHEAD_DAYS) -> list[dict]:
	"""Nights from the business date on where a room type has more stays than sellable rooms:
	[{night, room_type, room_type_name, over, arrivals}], with the arrivals that night a manager
	could walk."""
	business_date = getdate(frappe.db.get_value("Hotel Property", property_name, "business_date"))
	table = frappe.qb.DocType("Room Type Inventory Day")
	rows = (
		frappe.qb.from_(table)
		.select(table.room_type, table.inventory_date, table.available, table.overbooking_limit)
		.where(table.property == property_name)
		.where(table.inventory_date >= business_date)
		.where(table.inventory_date < add_days(business_date, cint(days) or DEFAULT_LOOKAHEAD_DAYS))
		.where(table.available < table.overbooking_limit)
		.orderby(table.inventory_date)
		.orderby(table.room_type)
	).run(as_dict=True)
	names = {
		row.name: row.room_type_name
		for row in frappe.get_all(
			"Room Type",
			filters={"name": ["in", list({row.room_type for row in rows}) or [""]]},
			fields=["name", "room_type_name"],
		)
	}
	result = []
	for row in rows:
		arrivals = frappe.get_all(
			STAY,
			filters={
				"property": property_name,
				"room_type": row.room_type,
				"arrival_date": row.inventory_date,
				"status": ["in", RELOCATABLE_STATUSES],
			},
			fields=["name", "lead_guest_name", "departure_date", "overbooking_reason", "hotel_booking"],
			order_by="creation desc",
		)
		result.append(
			{
				"night": row.inventory_date,
				"room_type": row.room_type,
				"room_type_name": names.get(row.room_type, row.room_type),
				"over": cint(row.overbooking_limit) - cint(row.available),
				"arrivals": arrivals,
			}
		)
	return result


def list_relocations(property_name: str, limit: int = 100) -> list[dict]:
	return frappe.get_all(
		RELOCATION,
		filters={"property": property_name},
		fields=[
			"name",
			"stay_reservation",
			"guest_name",
			"reason",
			"partner_property",
			"partner_confirmation",
			"from_date",
			"nights",
			"total_cost",
			"currency",
			"relocated_at",
			"house_account",
		],
		order_by="relocated_at desc",
		limit_page_length=limit,
	)


def relocatable_stays(property_name: str) -> list[dict]:
	"""Booked guests arriving from the business date over the next days, for the walk form."""
	business_date = getdate(frappe.db.get_value("Hotel Property", property_name, "business_date"))
	return frappe.get_all(
		STAY,
		filters={
			"property": property_name,
			"status": ["in", RELOCATABLE_STATUSES],
			"arrival_date": ["between", [business_date, add_days(business_date, DEFAULT_LOOKAHEAD_DAYS)]],
		},
		fields=["name", "lead_guest_name", "arrival_date", "departure_date", "room_type", "hotel_booking"],
		order_by="arrival_date asc, lead_guest_name asc",
		limit_page_length=500,
	)
