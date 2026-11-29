"""Reservation endpoints for the booking desk: hold, confirm, cancel, reinstate, and read a booking.

Each command owns its request's transaction, so it runs through `run_with_inventory_retry`: if
another booking changed the same inventory rows meanwhile, it starts again and sees that booking.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint

from frappoint.vuna_hospitality.constants import (
	OVERBOOKING_ROLES,
	RESERVATION_MANAGER_ROLES,
	RESERVATION_ROLES,
)
from frappoint.vuna_hospitality.services import reservations, restrictions
from frappoint.vuna_hospitality.services.feature_flag import require_hospitality
from frappoint.vuna_hospitality.services.inventory import run_with_inventory_retry
from frappoint.vuna_hospitality.services.property_scope import assert_property_access


def _parse(value, default=None):
	if value in (None, ""):
		return default
	return json.loads(value) if isinstance(value, str) else value


def _check_can_book(property_name: str) -> None:
	frappe.only_for(RESERVATION_ROLES)
	assert_property_access(property_name)


def _check_stay(stay: str) -> None:
	_check_can_book(frappe.db.get_value(reservations.STAY, stay, "property"))
	if not frappe.has_permission(reservations.STAY, "write", doc=stay):
		raise frappe.PermissionError(_("You are not allowed to change stay {0}.").format(stay))


def _check_booking(booking: str, permission: str = "write") -> None:
	property_name = frappe.db.get_value(reservations.BOOKING, booking, "property")
	if not property_name:
		raise frappe.DoesNotExistError(_("Hotel Booking {0} does not exist.").format(booking))
	assert_property_access(property_name)
	if not frappe.has_permission(reservations.BOOKING, permission, doc=booking):
		raise frappe.PermissionError(_("You are not allowed to see booking {0}.").format(booking))


@frappe.whitelist()
@require_hospitality
def get_booking_desk_context() -> dict:
	"""What the new-reservation screen needs: the user's properties, booking sources, and limits."""
	properties = frappe.get_list(
		"Hotel Property",
		filters={"is_active": 1},
		fields=["name", "property_name", "business_date", "currency", "check_in_time", "check_out_time"],
		order_by="property_name asc",
	)
	sources = reservations.booking_sources()
	limits = reservations._limits()
	return {
		"properties": properties,
		"booking_sources": sources,
		"hold_expiry_minutes": limits.hold_minutes,
		"max_stay_nights": limits.max_stay_nights,
		"can_book": bool(set(frappe.get_roles()) & set(RESERVATION_ROLES)),
		# F13: may book against a restriction, with a reason.
		"can_override_restrictions": restrictions.can_override(),
		# R2-6: may book a sold-out room type into its overbooking limit, with a reason.
		"can_overbook": bool(set(frappe.get_roles()) & set(OVERBOOKING_ROLES)),
	}


@frappe.whitelist(methods=["POST"])
@require_hospitality
def hold_stays(
	property: str,
	stays: str | list[dict],
	booking: str | None = None,
	booking_details: str | dict | None = None,
) -> dict:
	"""Hold rooms for one or more stays (all or none). Returns the booking with its stays."""
	_check_can_book(property)
	if booking:
		_check_booking(booking)
	stays, booking_details = _parse(stays, []), _parse(booking_details, {})
	return run_with_inventory_retry(lambda: reservations.hold(property, stays, booking, booking_details))


@frappe.whitelist(methods=["POST"])
@require_hospitality
def confirm_stay(stay: str) -> dict:
	"""Confirm a held stay."""
	_check_stay(stay)
	return run_with_inventory_retry(lambda: reservations.confirm(stay))


@frappe.whitelist(methods=["POST"])
@require_hospitality
def confirm_booking(booking: str) -> dict:
	"""Confirm every held stay on a booking."""
	_check_booking(booking)
	frappe.only_for(RESERVATION_ROLES)
	return run_with_inventory_retry(lambda: reservations.confirm_booking(booking))


@frappe.whitelist(methods=["POST"])
@require_hospitality
def cancel_stay(stay: str, reason: str, waive_fee: int = 0, waive_reason: str | None = None) -> dict:
	"""Cancel a held or confirmed stay and release its rooms. Inside the policy's penalty window
	the cancellation fee is charged, unless a Front Desk Manager waives it with a reason."""
	_check_stay(stay)
	return run_with_inventory_retry(
		lambda: reservations.cancel(stay, reason, waive_fee=bool(cint(waive_fee)), waive_reason=waive_reason)
	)


@frappe.whitelist(methods=["POST"])
@require_hospitality
def cancel_booking(booking: str, reason: str, waive_fee: int = 0, waive_reason: str | None = None) -> dict:
	"""Cancel every held or confirmed stay on a booking."""
	_check_booking(booking)
	frappe.only_for(RESERVATION_ROLES)
	return run_with_inventory_retry(
		lambda: reservations.cancel_booking(
			booking, reason, waive_fee=bool(cint(waive_fee)), waive_reason=waive_reason
		)
	)


@frappe.whitelist(methods=["POST"])
@require_hospitality
def reinstate_stay(stay: str, reason: str) -> dict:
	"""Bring a cancelled or no-show stay back, if its rooms can be taken again."""
	_check_stay(stay)
	frappe.only_for(RESERVATION_MANAGER_ROLES)
	return run_with_inventory_retry(lambda: reservations.reinstate(stay, reason))


@frappe.whitelist(methods=["POST"])
@require_hospitality
def amend_stay(
	stay: str,
	arrival: str | None = None,
	departure: str | None = None,
	room_type: str | None = None,
	rate_plan: str | None = None,
	adults: int | None = None,
	children: int | None = None,
	child_ages: str | list | None = None,
	restriction_override_reason: str | None = None,
) -> dict:
	"""Change a stay that hasn't arrived: dates, room type, rate plan or guests. It is priced again
	at the current rates; a full night or a broken restriction refuses it."""
	_check_stay(stay)
	from frappoint.vuna_hospitality.services import amendments

	result = run_with_inventory_retry(
		lambda: amendments.amend_stay(
			stay,
			arrival or None,
			departure or None,
			room_type or None,
			rate_plan or None,
			adults,
			children,
			_parse(child_ages) if child_ages not in (None, "") else None,
			restriction_override_reason or None,
		)
	)
	booking = frappe.db.get_value("Stay Reservation", stay, "hotel_booking")
	return {**reservations.booking_summary(booking), "amendment": result}


# --------------------------------------------------------------------------- room sharing (R2-1)


@frappe.whitelist()
@require_hospitality
def get_room_share(stay: str) -> dict:
	"""Who shares the stay's room and how its charge is split, and what the user may change."""
	from frappoint.vuna_hospitality.services import room_share

	_check_stay_read(stay)
	return room_share.summary(stay)


@frappe.whitelist()
@require_hospitality
def get_share_candidates(stay: str) -> list[dict]:
	"""Stays this one could share a room with: same room type, at least one night together."""
	from frappoint.vuna_hospitality.services import room_share

	_check_stay(stay)
	return room_share.candidates(stay)


@frappe.whitelist(methods=["POST"])
@require_hospitality
def share_room(
	stay: str, with_stay: str, method: str, percent: float | None = None, payer: str | None = None
) -> dict:
	"""Put the stay (not arrived yet) in the room of `with_stay`; each keeps its own bill."""
	from frappoint.vuna_hospitality.services import room_share

	_check_stay(stay)
	_check_stay(with_stay)
	run_with_inventory_retry(lambda: room_share.join(stay, with_stay, method, percent, payer or None))
	return room_share.summary(stay)


@frappe.whitelist(methods=["POST"])
@require_hospitality
def set_room_share_method(
	stay: str, method: str, percent: float | None = None, payer: str | None = None
) -> dict:
	"""Change how the shared room's charge is split; only nights not yet charged change."""
	from frappoint.vuna_hospitality.services import room_share

	_check_stay(stay)
	occupancy = frappe.db.get_value(reservations.STAY, stay, "room_occupancy")
	room_share.set_method(occupancy, method, percent, payer or None)
	return room_share.summary(stay)


@frappe.whitelist(methods=["POST"])
@require_hospitality
def separate_room_share(stay: str, reason: str) -> dict:
	"""A sharer who hasn't arrived takes a room of their own again."""
	from frappoint.vuna_hospitality.services import room_share

	_check_stay(stay)
	run_with_inventory_retry(lambda: room_share.separate(stay, reason))
	return room_share.summary(stay)


def _check_stay_read(stay: str) -> None:
	property_name = frappe.db.get_value(reservations.STAY, stay, "property")
	if not property_name:
		raise frappe.DoesNotExistError(_("Stay Reservation {0} does not exist.").format(stay))
	assert_property_access(property_name)
	if not frappe.has_permission(reservations.STAY, "read", doc=stay):
		raise frappe.PermissionError(_("You are not allowed to read stay {0}.").format(stay))


@frappe.whitelist()
@require_hospitality
def get_booking(booking: str) -> dict:
	"""A booking and its stays."""
	_check_booking(booking, "read")
	return reservations.booking_summary(booking)


@frappe.whitelist()
@require_hospitality
def get_recent_bookings(property: str, limit: int = 20) -> list[dict]:
	"""The property's latest bookings, newest first, with the lead guest and dates of their stays
	so the list can be scanned without opening each one."""
	assert_property_access(property)
	bookings = frappe.get_list(
		reservations.BOOKING,
		filters={"property": property},
		fields=[
			"name",
			"status",
			"booker_name",
			"booking_source",
			"total_amount",
			"currency",
			"stay_count",
			"creation",
		],
		order_by="creation desc",
		limit_page_length=max(1, min(cint(limit) or 20, 100)),
	)
	stays = frappe.get_all(
		reservations.STAY,
		filters={"hotel_booking": ["in", [row.name for row in bookings] or [""]]},
		fields=["hotel_booking", "lead_guest_name", "arrival_date", "departure_date", "status"],
		order_by="arrival_date asc, creation asc",
	)
	by_booking: dict[str, list] = {}
	for stay in stays:
		by_booking.setdefault(stay.hotel_booking, []).append(stay)
	for row in bookings:
		rows = by_booking.get(row.name, [])
		active = [stay for stay in rows if stay.status not in reservations.INACTIVE_STAY_STATUSES] or rows
		row["lead_guest_name"] = active[0].lead_guest_name if active else None
		row["arrival_date"] = min((stay.arrival_date for stay in active), default=None)
		row["departure_date"] = max((stay.departure_date for stay in active), default=None)
		row["room_count"] = len(rows)
	return bookings
