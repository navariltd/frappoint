"""Front office extras for the booking desk (plan R2-6): wake-up calls, lost and found, guest
incidents, and overbooking and relocation."""

import frappe
from frappe import _
from frappe.utils import cint

from frappoint.vuna_hospitality.constants import (
	INCIDENT_ROLES,
	LOST_AND_FOUND_ROLES,
	RELOCATION_ROLES,
	WAKE_UP_ROLES,
)
from frappoint.vuna_hospitality.services import incidents, lost_and_found, relocations, wake_up_calls
from frappoint.vuna_hospitality.services.feature_flag import require_hospitality
from frappoint.vuna_hospitality.services.inventory import run_with_inventory_retry
from frappoint.vuna_hospitality.services.property_scope import assert_property_access


def _property_of(doctype: str, name: str) -> str:
	property_name = frappe.db.get_value(doctype, name, "property")
	if not property_name:
		raise frappe.DoesNotExistError(_("{0} {1} does not exist.").format(_(doctype), name))
	assert_property_access(property_name)
	return property_name


def _stay_property(stay: str) -> str:
	return _property_of("Stay Reservation", stay)


# --------------------------------------------------------------------------- wake-up calls


@frappe.whitelist()
@require_hospitality
def get_wake_up_calls(property: str, date: str | None = None) -> dict:
	"""The wake-up call work list: scheduled calls (due first) and the day's finished ones."""
	assert_property_access(property)
	frappe.only_for(WAKE_UP_ROLES)
	return wake_up_calls.list_calls(property, date or None)


@frappe.whitelist(methods=["POST"])
@require_hospitality
def schedule_wake_up_call(
	stay: str,
	call_at: str,
	recurrence: str = wake_up_calls.ONCE,
	stay_guest: str | None = None,
	notes: str | None = None,
) -> dict:
	_stay_property(stay)
	return {"call": wake_up_calls.schedule(stay, call_at, recurrence, stay_guest or None, notes)}


@frappe.whitelist(methods=["POST"])
@require_hospitality
def record_wake_up_call(call: str, answered: int | bool, notes: str | None = None) -> dict:
	"""Record one attempt: answered, or not (tried again until the last attempt)."""
	_property_of(wake_up_calls.CALL, call)
	return wake_up_calls.record(call, bool(cint(answered)), notes)


@frappe.whitelist(methods=["POST"])
@require_hospitality
def cancel_wake_up_call(call: str, reason: str) -> dict:
	_property_of(wake_up_calls.CALL, call)
	wake_up_calls.cancel(call, reason)
	return {"call": call}


@frappe.whitelist()
@require_hospitality
def get_front_office_stays(property: str) -> list[dict]:
	"""Booked and in-house stays with their guests and rooms, for the desk's forms."""
	from frappoint.vuna_hospitality.services.folio import _room_snapshot

	assert_property_access(property)
	frappe.only_for((*WAKE_UP_ROLES, *LOST_AND_FOUND_ROLES, *INCIDENT_ROLES))
	stays = frappe.get_all(
		"Stay Reservation",
		filters={"property": property, "status": ["in", ("Confirmed", "Due In", "In House", "Due Out")]},
		fields=["name", "lead_guest_name", "status", "arrival_date", "departure_date"],
		order_by="lead_guest_name asc",
		limit_page_length=500,
	)
	guests = frappe.get_all(
		"Stay Guest",
		filters={
			"stay_reservation": ["in", [stay.name for stay in stays] or [""]],
			"status": ["in", ("Expected", "Registered", "Checked In")],
		},
		fields=["name", "stay_reservation", "guest_name", "role"],
		order_by="creation asc",
	)
	for stay in stays:
		stay["room_number"] = _room_snapshot(stay.name).room_number
		stay["guests"] = [guest for guest in guests if guest.stay_reservation == stay.name]
	return sorted(stays, key=lambda stay: (stay.room_number or "~", stay.lead_guest_name or ""))


# --------------------------------------------------------------------------- lost and found


@frappe.whitelist()
@require_hospitality
def get_lost_and_found(property: str, status: str | None = None, text: str | None = None) -> dict:
	assert_property_access(property)
	frappe.only_for(LOST_AND_FOUND_ROLES)
	return lost_and_found.list_items(property, status or None, text or None)


@frappe.whitelist()
@require_hospitality
def get_lost_and_found_custody(item: str) -> list[dict]:
	_property_of(lost_and_found.ITEM, item)
	frappe.only_for(LOST_AND_FOUND_ROLES)
	return lost_and_found.item_custody(item)


@frappe.whitelist(methods=["POST"])
@require_hospitality
def log_lost_item(
	property: str,
	description: str,
	storage_location: str,
	category: str | None = None,
	value_class: str | None = None,
	found_at: str | None = None,
	found_location: str | None = None,
	room: str | None = None,
	found_by_name: str | None = None,
	stay: str | None = None,
	photo: str | None = None,
	notes: str | None = None,
) -> dict:
	assert_property_access(property)
	if stay:
		_stay_property(stay)
	name = lost_and_found.log_item(
		property,
		description,
		storage_location,
		category=category or None,
		value_class=value_class or None,
		found_at=found_at or None,
		found_location=found_location,
		room=room or None,
		found_by_name=found_by_name,
		stay=stay or None,
		photo=photo or None,
		notes=notes,
	)
	return {"item": name}


@frappe.whitelist(methods=["POST"])
@require_hospitality
def move_lost_item(item: str, to_location: str, notes: str | None = None) -> dict:
	_property_of(lost_and_found.ITEM, item)
	lost_and_found.move(item, to_location, notes)
	return {"item": item}


@frappe.whitelist(methods=["POST"])
@require_hospitality
def claim_lost_item(
	item: str, claimed_by: str, verification: str, contact: str | None = None, stay: str | None = None
) -> dict:
	_property_of(lost_and_found.ITEM, item)
	if stay:
		_stay_property(stay)
	lost_and_found.claim(item, claimed_by, verification, contact=contact, stay=stay or None)
	return {"item": item}


@frappe.whitelist(methods=["POST"])
@require_hospitality
def release_lost_item_claim(item: str, reason: str) -> dict:
	_property_of(lost_and_found.ITEM, item)
	lost_and_found.release_claim(item, reason)
	return {"item": item}


@frappe.whitelist(methods=["POST"])
@require_hospitality
def hand_back_lost_item(
	item: str,
	method: str,
	handed_to: str | None = None,
	shipping_reference: str | None = None,
	notes: str | None = None,
) -> dict:
	_property_of(lost_and_found.ITEM, item)
	lost_and_found.hand_back(item, method, handed_to, shipping_reference=shipping_reference, notes=notes)
	return {"item": item}


@frappe.whitelist(methods=["POST"])
@require_hospitality
def dispose_lost_item(item: str, outcome: str, notes: str) -> dict:
	_property_of(lost_and_found.ITEM, item)
	lost_and_found.dispose(item, outcome, notes)
	return {"item": item}


# --------------------------------------------------------------------------- incidents


@frappe.whitelist()
@require_hospitality
def get_incidents(property: str, status: str | None = None, category: str | None = None) -> dict:
	assert_property_access(property)
	frappe.only_for(INCIDENT_ROLES)
	return incidents.list_incidents(property, status or None, category or None)


@frappe.whitelist()
@require_hospitality
def get_incident(incident: str) -> dict:
	_property_of(incidents.INCIDENT, incident)
	return incidents.incident_details(incident)


@frappe.whitelist(methods=["POST"])
@require_hospitality
def report_incident(
	property: str,
	title: str,
	category: str,
	severity: str = "Medium",
	occurred_at: str | None = None,
	location: str | None = None,
	stay: str | None = None,
	description: str | None = None,
	assigned_to: str | None = None,
	restricted: int | bool = 0,
) -> dict:
	assert_property_access(property)
	if stay:
		_stay_property(stay)
	name = incidents.report(
		property,
		title,
		category,
		severity=severity or "Medium",
		occurred_at=occurred_at or None,
		location=location,
		stay=stay or None,
		description=description,
		assigned_to=assigned_to or None,
		restricted=bool(cint(restricted)),
	)
	return {
		"incident": name,
		"visible": incidents.can_see_restricted()
		or not cint(frappe.db.get_value(incidents.INCIDENT, name, "restricted")),
	}


@frappe.whitelist(methods=["POST"])
@require_hospitality
def update_incident(incident: str, text: str | None = None, assigned_to: str | None = None) -> dict:
	_property_of(incidents.INCIDENT, incident)
	incidents.add_update(incident, text or "", assigned_to or None)
	return {"incident": incident}


@frappe.whitelist(methods=["POST"])
@require_hospitality
def compensate_incident(
	incident: str, transaction: str, amount: float, reason: str, request_id: str | None = None
) -> dict:
	_property_of(incidents.INCIDENT, incident)
	return incidents.compensate(incident, transaction, amount, reason, request_id)


@frappe.whitelist(methods=["POST"])
@require_hospitality
def charge_incident_damage(
	incident: str,
	item: str,
	amount: float,
	description: str | None = None,
	request_id: str | None = None,
) -> dict:
	_property_of(incidents.INCIDENT, incident)
	return incidents.charge_damage(incident, item, amount, description, request_id)


@frappe.whitelist(methods=["POST"])
@require_hospitality
def resolve_incident(incident: str, resolution: str) -> dict:
	_property_of(incidents.INCIDENT, incident)
	incidents.resolve(incident, resolution)
	return {"incident": incident}


@frappe.whitelist(methods=["POST"])
@require_hospitality
def reopen_incident(incident: str, reason: str) -> dict:
	_property_of(incidents.INCIDENT, incident)
	incidents.reopen(incident, reason)
	return {"incident": incident}


# --------------------------------------------------------------------------- overbooking and relocation


@frappe.whitelist()
@require_hospitality
def get_relocations(property: str) -> dict:
	"""Overbooked nights ahead, the stays that could be walked, and past relocations."""
	assert_property_access(property)
	frappe.only_for(
		(*RELOCATION_ROLES, "Front Desk Agent", "Reservations Agent", "Revenue Manager", "Hotel Accountant")
	)
	prop = frappe.db.get_value(
		"Hotel Property", property, ["relocation_house_account", "relocation_charge_code"], as_dict=True
	)
	can = relocations.can_relocate()
	return {
		"overbooked": relocations.overbooked_nights(property),
		"relocations": relocations.list_relocations(property),
		"stays": relocations.relocatable_stays(property) if can else [],
		"can_relocate": can,
		"costs_configured": bool(prop.relocation_house_account and prop.relocation_charge_code),
	}


@frappe.whitelist(methods=["POST"])
@require_hospitality
def relocate_guest(
	stay: str,
	partner_property: str,
	reason: str = "Overbooked",
	reason_notes: str | None = None,
	partner_contact: str | None = None,
	partner_confirmation: str | None = None,
	nights: int | None = None,
	room_cost: float = 0,
	transport_cost: float = 0,
	transport: str | None = None,
	guest_communication: str | None = None,
) -> dict:
	"""Walk a booked guest to a partner hotel: the hotel pays, and the stay is cancelled as
	Relocated."""
	_stay_property(stay)
	return run_with_inventory_retry(
		lambda: relocations.relocate(
			stay,
			partner_property,
			reason=reason or "Overbooked",
			reason_notes=reason_notes,
			partner_contact=partner_contact,
			partner_confirmation=partner_confirmation,
			nights=cint(nights) or None,
			room_cost=room_cost or 0,
			transport_cost=transport_cost or 0,
			transport=transport,
			guest_communication=guest_communication,
		)
	)
