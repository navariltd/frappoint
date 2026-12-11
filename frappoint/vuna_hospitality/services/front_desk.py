"""Stay guests, room assignment, check-in and check-out (design §12, §28.4, §30.13-30.14; feature F6).

- **Stay Guest**: every person in a stay. The lead guest is the Primary; companions are added,
  registered, and checked in one by one. The Room Occupancy's adults and children follow them.
- **Room Assignment**: a dated segment of a stay in one physical room. Assigning locks the Hotel
  Room row and refuses the room if another stay holds it at overlapping *times*, including the
  property's turnover time, so early check-in and late check-out are respected. A move ends one
  segment and starts the next, so the stay's history keeps every room.
- **Check-in** needs a room housekeeping has released (Clean or Inspected, or only Inspected
  when the property requires inspection; a Front Desk Manager can override with a reason), every
  adult registered, and the deposit paid or waived (F12). **Check-out** first posts the nights the guest
  used that night audit hasn't (F8), then needs every open folio at zero (F7), unless a Front Desk
  Manager overrides it with a reason. Leaving before the booked departure gives the remaining
  nights back to inventory and charges the early-departure fee (F12); `depart_early()` does that
  ahead of check-out, so the guest can pay the fee first. Folios with nothing to invoice close at
  check-out; the rest stay open for late charges until the post-stay window ends (F12).

Lock order follows reservations.py: the stay first, then rooms (by name), then inventory rows,
then the booking.
"""

from datetime import datetime, timedelta

import frappe
from frappe import _
from frappe.utils import add_days, cint, get_datetime, getdate, now_datetime

from frappoint.vuna_hospitality.constants import (
	FOLIO_MANAGER_ROLES,
	PERSONAL_DATA_ROLES,
	RESERVATION_MANAGER_ROLES,
	RESERVATION_ROLES,
)
from frappoint.vuna_hospitality.services import (
	allowances,
	deposits,
	folio,
	group_blocks,
	guest_messages,
	guest_register,
	housekeeping,
	inventory,
	night_audit,
	notifications,
	policies,
	post_stay,
	reservations,
	room_share,
)
from frappoint.vuna_hospitality.services.event_log import log_event
from frappoint.vuna_hospitality.services.guests import assert_registrable
from frappoint.vuna_hospitality.services.money import from_minor, to_minor
from frappoint.vuna_hospitality.services.reservations import (
	MEMBERSHIP,
	OCCUPANCY,
	RATE_NIGHT,
	STAY,
	_lock_row,
	_lock_stay,
	_new,
	_row,
	refresh_booking,
)
from frappoint.vuna_hospitality.services.rooms import mark_room
from frappoint.vuna_hospitality.services.status_commands import transition

STAY_GUEST = "Stay Guest"
STAY_GUEST_PROFILE = "Guest Profile"
ASSIGNMENT = "Room Assignment"
HOTEL_ROOM = "Hotel Room"

PRIMARY, COMPANION = "Primary", "Companion"
ADULT = "Adult"
ACTIVE_GUEST_STATUSES = ("Expected", "Registered", "Checked In")
ACTIVE_ASSIGNMENTS = ("Assigned", "Occupied")
READY_CONDITIONS = ("Inspected", "Clean")
PRE_ARRIVAL_STATUSES = ("Confirmed", "Due In")
GUEST_EDITABLE_STATUSES = ("Held", "Confirmed", "Due In", "In House", "Due Out")
IN_HOUSE_STATUSES = ("In House", "Due Out")
DEFAULT_MOVE_REASONS = ("Guest Request", "Maintenance", "Upgrade", "Noise", "Other")


class RoomUnavailableError(frappe.ValidationError):
	"""The room can't be given to this stay: wrong type, closed, or taken at overlapping times."""


class CheckOutBlockedError(frappe.ValidationError):
	"""Something other than the balance must be resolved before the guest leaves (plan F19)."""


class CheckInRefusedError(frappe.ValidationError):
	"""Something check-in needs is missing: a ready room, a registered guest, or the arrival date."""


# --------------------------------------------------------------------------- stay guests


def add_primary_guest(stay) -> str:
	"""Record the lead guest as the stay's Primary guest. Called when a stay is created."""
	return _insert_stay_guest(stay, stay.lead_guest, PRIMARY, ADULT)


def add_stay_guest(
	stay_name: str,
	guest_profile: str,
	role: str = COMPANION,
	age_category: str = ADULT,
	guardian: str | None = None,
) -> str:
	"""Add a person to the stay. Children and infants get a guardian (default: the primary guest)."""
	stay = _lock_stay(stay_name)
	if stay.status not in GUEST_EDITABLE_STATUSES:
		frappe.throw(_("Guests can't be added to a stay that is {0}.").format(_(stay.status)))
	if role == PRIMARY:
		frappe.throw(_("Add the guest as a companion, then make them the primary guest."))
	reservations._check_lead_guest(guest_profile)
	if frappe.db.exists(
		STAY_GUEST,
		{
			"stay_reservation": stay.name,
			"guest_profile": guest_profile,
			"status": ["in", ACTIVE_GUEST_STATUSES],
		},
	):
		frappe.throw(_("This guest is already on stay {0}.").format(stay.name))

	if age_category != ADULT and not guardian:
		guardian = stay.lead_guest
	_check_capacity(stay, extra_adults=int(age_category == ADULT), extra_children=int(age_category != ADULT))
	name = _insert_stay_guest(stay, guest_profile, COMPANION, age_category, guardian)
	_sync_occupancy_counts(stay)
	log_event(
		STAY,
		stay.name,
		"Stay Guest Added",
		data={"stay_guest": name, "guest_profile": guest_profile, "age_category": age_category},
	)
	return name


def remove_stay_guest(stay_guest: str, reason: str) -> None:
	"""Take a guest who never arrived off the stay. The primary guest can't be removed."""
	guest = frappe.get_doc(STAY_GUEST, stay_guest)
	stay = _lock_stay(guest.stay_reservation)
	guest.reload()
	if guest.role == PRIMARY:
		frappe.throw(_("Make another guest the primary guest before removing {0}.").format(guest.guest_name))
	if guest.status == "Checked In":
		frappe.throw(_("{0} is checked in; check the stay out instead.").format(guest.guest_name))
	transition(guest, "Removed", reason=reason, updates={"removed_reason": reason}, ignore_permissions=True)
	_sync_occupancy_counts(stay)


def set_primary_guest(stay_guest: str, reason: str | None = None) -> None:
	"""Make this guest the stay's primary guest; the previous primary becomes a companion."""
	guest = frappe.get_doc(STAY_GUEST, stay_guest)
	stay = _lock_stay(guest.stay_reservation)
	guest.reload()
	if guest.role == PRIMARY:
		return
	if guest.status not in ACTIVE_GUEST_STATUSES or guest.age_category != ADULT:
		frappe.throw(_("Only an adult guest on the stay can be its primary guest."))
	reservations._check_lead_guest(guest.guest_profile)

	previous = frappe.get_all(
		STAY_GUEST, filters={"stay_reservation": stay.name, "role": PRIMARY}, pluck="name"
	)
	for name in previous:
		frappe.db.set_value(STAY_GUEST, name, "role", COMPANION)
	guest.db_set("role", PRIMARY)

	stay.lead_guest = guest.guest_profile
	stay.flags[reservations.SERVICE_FLAG] = True
	stay.save(ignore_permissions=True)
	log_event(
		STAY,
		stay.name,
		"Primary Guest Changed",
		reason=reason,
		data={"from": previous, "to": guest.name, "guest_profile": guest.guest_profile},
	)


def register_guest(
	stay_guest: str,
	arrived_from: str | None = None,
	next_destination: str | None = None,
	acceptance_reference: str | None = None,
) -> None:
	"""Complete a guest's registration: a real (not provisional) profile, captured as registered.

	`arrived_from`, `next_destination` and `acceptance_reference` (the signed registration card)
	are kept for the guest register (F20); given ones replace what was there.
	"""
	guest = frappe.get_doc(STAY_GUEST, stay_guest)
	if guest.status not in ("Expected", "Registered"):
		frappe.throw(_("{0} is {1} and can't be registered.").format(guest.guest_name, _(guest.status)))
	assert_registrable(guest.guest_profile)
	profile = _row(
		STAY_GUEST_PROFILE, guest.guest_profile, ["full_name", "email", "mobile_no", "nationality"]
	)
	updates = {
		field: value.strip()
		for field, value in (
			("arrived_from", arrived_from),
			("next_destination", next_destination),
			("acceptance_reference", acceptance_reference),
		)
		if value and value.strip()
	}
	updates |= {
		"registration_complete": 1,
		"registered_at": now_datetime(),
		"name_snapshot": profile.full_name,
		"contact_snapshot": frappe.as_json(
			{"email": profile.email, "mobile_no": profile.mobile_no, "nationality": profile.nationality}
		),
	}
	if guest.status == "Registered":
		guest.update(updates)
		guest.save(ignore_permissions=True)
	else:
		transition(
			guest, "Registered", updates=updates, event_type="Guest Registered", ignore_permissions=True
		)


def _insert_stay_guest(stay, guest_profile, role, age_category, guardian=None) -> str:
	start, end = stay_window(stay)
	return _new(
		STAY_GUEST,
		{
			"property": stay.property,
			"stay_reservation": stay.name,
			"guest_profile": guest_profile,
			"role": role,
			"age_category": age_category,
			"guardian": guardian,
			"status": "Expected",
			"expected_arrival": start,
			"expected_departure": end,
		},
	).name


def active_guests(stay_name: str) -> list:
	return frappe.get_all(
		STAY_GUEST,
		filters={"stay_reservation": stay_name, "status": ["in", ACTIVE_GUEST_STATUSES]},
		fields=[
			"name",
			"guest_profile",
			"guest_name",
			"role",
			"age_category",
			"status",
			"registration_complete",
		],
		order_by="creation asc",
	)


def _check_capacity(stay, extra_adults: int = 0, extra_children: int = 0) -> None:
	room_type = _row(
		"Room Type", stay.room_type, ["room_type_name", "max_adults", "max_children", "max_occupancy"]
	)
	guests = active_guests(stay.name)
	# Other stays sharing the room (R2-1) sleep in it too.
	shared_adults, shared_children = room_share.guests_of_others(stay)
	adults = sum(g.age_category == ADULT for g in guests) + extra_adults + shared_adults
	children = len(guests) - sum(g.age_category == ADULT for g in guests) + extra_children + shared_children
	if (
		adults > cint(room_type.max_adults)
		or children > cint(room_type.max_children)
		or adults + children > cint(room_type.max_occupancy)
	):
		frappe.throw(
			_("A {0} sleeps at most {1} adults, {2} children and {3} people in all.").format(
				room_type.room_type_name,
				room_type.max_adults,
				room_type.max_children,
				room_type.max_occupancy,
			)
		)


def _sync_occupancy_counts(stay) -> None:
	"""The Room Occupancy's adults and children are derived from the stay's active guests."""
	guests = active_guests(stay.name)
	adults = sum(g.age_category == ADULT for g in guests)
	frappe.db.set_value(OCCUPANCY, stay.room_occupancy, {"adults": adults, "children": len(guests) - adults})


# --------------------------------------------------------------------------- room assignment


def stay_window(stay, start_date=None, end_date=None) -> tuple[datetime, datetime]:
	"""The datetimes a stay holds its room: check-in time on arrival to check-out time on departure.

	A day-use stay (R2-5) holds it only between its own start and end; an agreed late check-out
	holds it until then on the departure day.
	"""
	if stay.get("stay_type") == "Day Use" and stay.get("start_datetime") and stay.get("end_datetime"):
		return get_datetime(stay.start_datetime), get_datetime(stay.end_datetime)
	times = _row("Hotel Property", stay.property, ["check_in_time", "check_out_time"])
	start = get_datetime(f"{getdate(start_date or stay.arrival_date)} {times.check_in_time or '14:00:00'}")
	end = get_datetime(f"{getdate(end_date or stay.departure_date)} {times.check_out_time or '10:00:00'}")
	late = stay.get("late_check_out_until")
	if late and not end_date and getdate(late) == getdate(stay.departure_date):
		end = max(end, get_datetime(late))
	return start, end


def find_conflict(
	room: str, start: datetime, end: datetime, turnover_minutes: int, exclude_occupancy: str | None
):
	"""An active assignment of `room` that overlaps [start, end), allowing turnover time between stays."""
	gap = timedelta(minutes=cint(turnover_minutes))
	filters = {
		"hotel_room": room,
		"status": ["in", ACTIVE_ASSIGNMENTS],
		"start_datetime": ["<", end + gap],
		"end_datetime": [">", start - gap],
	}
	if exclude_occupancy:
		filters["room_occupancy"] = ["!=", exclude_occupancy]
	return frappe.db.get_value(ASSIGNMENT, filters, "name")


def room_closed(room: str, start_date, end_date) -> str | None:
	"""The out-of-order or out-of-service state covering any night in [start_date, end_date)."""
	return frappe.db.get_value(
		"Room State Period",
		{
			"room": room,
			"docstatus": 1,
			"from_date": ["<", getdate(end_date)],
			"to_date": [">", getdate(start_date)],
		},
		"state",
	)


def current_assignment(occupancy: str):
	"""The occupancy's active assignment, or None."""
	name = frappe.db.get_value(
		ASSIGNMENT, {"room_occupancy": occupancy, "status": ["in", ACTIVE_ASSIGNMENTS]}, "name"
	)
	return frappe.get_doc(ASSIGNMENT, name) if name else None


def _check_room(stay, room: str, start: datetime, end: datetime, start_date, end_date) -> frappe._dict:
	info = _row(
		HOTEL_ROOM,
		room,
		["name", "property", "room_number", "room_type", "is_active", "housekeeping_condition"],
	)
	if not info:
		frappe.throw(_("Room {0} does not exist.").format(room), RoomUnavailableError)
	if info.property != stay.property:
		frappe.throw(
			_("Room {0} belongs to another property.").format(info.room_number), RoomUnavailableError
		)
	if not info.is_active:
		frappe.throw(_("Room {0} is inactive.").format(info.room_number), RoomUnavailableError)
	if info.room_type != stay.room_type:
		frappe.throw(
			_("Room {0} is not a {1}. Upgrades come in a later release.").format(
				info.room_number, frappe.db.get_value("Room Type", stay.room_type, "room_type_name")
			),
			RoomUnavailableError,
		)
	closed = room_closed(room, start_date, end_date)
	if closed:
		frappe.throw(
			_("Room {0} is {1} during this stay.").format(info.room_number, _(closed)), RoomUnavailableError
		)
	turnover = frappe.db.get_value("Hotel Property", stay.property, "turnover_minutes")
	conflict = find_conflict(room, start, end, turnover, stay.room_occupancy)
	if conflict:
		other = frappe.db.get_value(ASSIGNMENT, conflict, "stay_reservation")
		frappe.throw(
			_("Room {0} is taken by stay {1} at overlapping times.").format(info.room_number, other),
			RoomUnavailableError,
		)
	return info


def get_assignable_rooms(stay_name: str) -> list[dict]:
	"""Rooms of the stay's type, with whether each is free for the stay and ready for check-in."""
	stay = frappe.get_doc(STAY, stay_name)
	start, end = stay_window(stay)
	turnover = frappe.db.get_value("Hotel Property", stay.property, "turnover_minutes")
	current = current_assignment(stay.room_occupancy)
	ready = housekeeping.ready_conditions(stay.property)
	rooms = frappe.get_all(
		HOTEL_ROOM,
		filters={"room_type": stay.room_type, "is_active": 1},
		fields=["name", "room_number", "floor", "housekeeping_condition", "occupancy_status"],
		order_by="room_number asc",
	)
	for room in rooms:
		conflict = find_conflict(room.name, start, end, turnover, stay.room_occupancy)
		closed = room_closed(room.name, stay.arrival_date, stay.departure_date)
		room["is_current"] = bool(current and current.hotel_room == room.name)
		room["available"] = not conflict and not closed
		room["unavailable_reason"] = _(closed) if closed else (_("Taken") if conflict else None)
		room["ready"] = room.housekeeping_condition in ready
	return rooms


def assign_room(stay_name: str, room: str, lock: bool = False, notes: str | None = None) -> str:
	"""Give the stay a physical room before arrival (or change it). Returns the assignment name."""
	stay = _lock_stay(stay_name)
	if stay.status not in PRE_ARRIVAL_STATUSES:
		frappe.throw(
			_("Rooms are assigned to confirmed stays before arrival. Stay {0} is {1}.").format(
				stay.name, _(stay.status)
			)
		)
	current = current_assignment(stay.room_occupancy)
	if current and current.hotel_room == room:
		if cint(lock) and not current.do_not_move:
			set_room_lock(stay.name, True)
		return current.name
	if current and current.do_not_move:
		frappe.throw(
			_("Room {0} is locked to this stay (Do Not Move). Unlock it first.").format(current.room_number)
		)

	_lock_row(HOTEL_ROOM, room)
	# A shared room is held from the first sharer's arrival to the last one's departure.
	start_date, end_date = (
		frappe.db.get_value(OCCUPANCY, stay.room_occupancy, ["start_date", "end_date"])
		if room_share.is_shared(stay.room_occupancy)
		else (stay.arrival_date, stay.departure_date)
	)
	start, end = stay_window(stay, start_date, end_date)
	info = _check_room(stay, room, start, end, start_date, end_date)
	if current:
		transition(current, "Cancelled", event_type="Room Unassigned", ignore_permissions=True)
	assignment = _new(
		ASSIGNMENT,
		{
			"property": stay.property,
			"room_occupancy": stay.room_occupancy,
			"stay_reservation": stay.name,
			"hotel_room": room,
			"status": "Assigned",
			"do_not_move": cint(lock),
			"start_date": start_date,
			"end_date": end_date,
			"start_datetime": start,
			"end_datetime": end,
			"notes": notes,
		},
	)
	log_event(
		STAY,
		stay.name,
		"Room Assigned",
		data={
			"assignment": assignment.name,
			"room": info.room_number,
			"replaced": current.name if current else None,
		},
	)
	return assignment.name


def unassign_room(stay_name: str, reason: str | None = None) -> None:
	"""Take the room off a stay that hasn't arrived."""
	stay = _lock_stay(stay_name)
	current = current_assignment(stay.room_occupancy)
	if not current:
		return
	if current.status != "Assigned":
		frappe.throw(_("The guest is in room {0}; move or check out instead.").format(current.room_number))
	if current.do_not_move:
		frappe.throw(
			_("Room {0} is locked to this stay (Do Not Move). Unlock it first.").format(current.room_number)
		)
	transition(current, "Cancelled", reason=reason, event_type="Room Unassigned", ignore_permissions=True)


def set_room_lock(stay_name: str, locked: bool, reason: str | None = None) -> None:
	"""Set or clear "Do Not Move" on the stay's room."""
	stay = _lock_stay(stay_name)
	current = current_assignment(stay.room_occupancy)
	if not current:
		frappe.throw(_("Assign a room before locking it."))
	if bool(current.do_not_move) == bool(cint(locked)):
		return
	current.db_set("do_not_move", cint(locked))
	log_event(
		ASSIGNMENT,
		current.name,
		"Room Locked" if cint(locked) else "Room Unlocked",
		reason=reason,
		property_name=stay.property,
	)


def move_room(stay_name: str, new_room: str, move_reason: str, notes: str | None = None) -> str:
	"""Move an in-house stay to another room now. The old segment ends; a new one starts."""
	stay = _lock_stay(stay_name)
	if stay.status not in IN_HOUSE_STATUSES:
		frappe.throw(_("Only in-house stays are moved. Before arrival, assign another room instead."))
	if not move_reason:
		frappe.throw(_("Choose a move reason."))
	current = current_assignment(stay.room_occupancy)
	if not current or current.status != "Occupied":
		frappe.throw(_("Stay {0} has no occupied room to move from.").format(stay.name))
	if current.hotel_room == new_room:
		frappe.throw(_("The guest is already in room {0}.").format(current.room_number))
	if current.do_not_move:
		frappe.throw(
			_("Room {0} is locked to this stay (Do Not Move). Unlock it first.").format(current.room_number)
		)

	for room in sorted((current.hotel_room, new_room)):
		_lock_row(HOTEL_ROOM, room)
	now = now_datetime()
	business_date = _business_date(stay.property)
	# The stay keeps its planned check-out; read it before the current segment is closed at `now`.
	planned_end = get_datetime(current.end_datetime)
	info = _check_room(stay, new_room, now, planned_end, business_date, stay.departure_date)
	if info.housekeeping_condition not in housekeeping.ready_conditions(stay.property):
		frappe.throw(
			_("Room {0} is {1}, not ready for a guest.").format(
				info.room_number, _(info.housekeeping_condition)
			),
			RoomUnavailableError,
		)

	transition(
		current,
		"Released",
		updates={"end_datetime": now, "end_date": business_date},
		event_type="Room Released",
		ignore_permissions=True,
	)
	new = _new(
		ASSIGNMENT,
		{
			"property": stay.property,
			"room_occupancy": stay.room_occupancy,
			"stay_reservation": stay.name,
			"hotel_room": new_room,
			"status": "Occupied",
			"start_date": business_date,
			"end_date": stay.departure_date,
			"start_datetime": now,
			"end_datetime": planned_end,
			"previous_assignment": current.name,
			"move_reason": move_reason,
			"notes": notes,
		},
	)
	mark_room(
		current.hotel_room,
		occupancy_status="Vacant",
		housekeeping_condition="Dirty",
		reason=_("Guest moved out"),
	)
	mark_room(new_room, occupancy_status="Occupied", reason=_("Guest moved in"))
	housekeeping.on_room_vacated(current.hotel_room, stay.name, "Room Move")
	log_event(
		STAY,
		stay.name,
		"Room Moved",
		reason=move_reason,
		data={"from": current.room_number, "to": info.room_number, "assignment": new.name},
	)
	return new.name


# --------------------------------------------------------------------------- check-in / check-out


def check_in(
	stay_name: str,
	room: str | None = None,
	override_reason: str | None = None,
	waive_early_fee: bool = False,
	early_fee_reason: str | None = None,
) -> None:
	"""Check the stay in: the room becomes occupied and every registered guest is checked in.

	The room must be ready (housekeeping). `override_reason` lets a Front Desk Manager put the guest
	in a room that isn't, for example one that is being finished while they wait.

	Before the check-in time, past the Early Check-in policy's grace, its fee posts (R2-5); a Front
	Desk Manager may `waive_early_fee` with `early_fee_reason`. An early check-in needs the room free
	from now: the previous guest must have left.
	"""
	stay = _lock_stay(stay_name)
	if stay.status not in PRE_ARRIVAL_STATUSES:
		raise CheckInRefusedError(
			_("Stay {0} is {1} and can't be checked in.").format(stay.name, _(stay.status))
		)
	business_date = _business_date(stay.property)
	if getdate(stay.arrival_date) > business_date:
		raise CheckInRefusedError(
			_("Stay {0} arrives on {1}. Check-in opens on the arrival date.").format(
				stay.name, frappe.format(stay.arrival_date, "Date")
			)
		)
	day_use = stay.stay_type == "Day Use"
	if getdate(stay.departure_date) < business_date or (
		not day_use and getdate(stay.departure_date) <= business_date
	):
		raise CheckInRefusedError(_("Stay {0} has already passed its departure date.").format(stay.name))

	if room:
		assign_room(stay.name, room)
	assignment = current_assignment(stay.room_occupancy)
	if not assignment:
		raise CheckInRefusedError(_("Assign a room before checking in."))
	_lock_row(HOTEL_ROOM, assignment.hotel_room)
	condition = frappe.db.get_value(HOTEL_ROOM, assignment.hotel_room, "housekeeping_condition")
	room_override = None
	# A sharer arriving in a room another sharer already uses (R2-1) moves into it as it is.
	joining_occupied_room = assignment.status == "Occupied"
	if not joining_occupied_room and condition not in housekeeping.ready_conditions(stay.property):
		room_override = (override_reason or "").strip()
		if not room_override:
			raise CheckInRefusedError(
				_("Room {0} is {1}. It must be {2} before check-in.").format(
					assignment.room_number, _(condition), housekeeping.readiness_text(stay.property)
				)
			)
		if not set(RESERVATION_MANAGER_ROLES) & set(frappe.get_roles()):
			raise frappe.PermissionError(
				_("Only a Front Desk Manager can check a guest into a room that isn't ready.")
			)

	guests = active_guests(stay.name)
	unregistered = [g.guest_name for g in guests if g.age_category == ADULT and not g.registration_complete]
	if unregistered:
		raise CheckInRefusedError(
			_("Register every adult before check-in: {0}.").format(", ".join(unregistered))
		)
	assert_guarantee_satisfied(stay)
	# F20: the statutory guest register needs its details before anyone is checked in.
	guest_register.assert_complete([guest.name for guest in guests])
	# Stays confirmed before folios existed get theirs here, so every in-house stay has one.
	folio.ensure_default_folio(stay.name)

	now = now_datetime()
	if not joining_occupied_room and now < get_datetime(assignment.start_datetime):
		# Early (R2-5): the room must be free from now, with the turnover after the last guest.
		turnover = frappe.db.get_value("Hotel Property", stay.property, "turnover_minutes")
		conflict = find_conflict(
			assignment.hotel_room, now, assignment.end_datetime, turnover, stay.room_occupancy
		)
		if conflict:
			raise CheckInRefusedError(
				_(
					"Room {0} is still in use by stay {1}. Wait for it, or move the guest to another room."
				).format(
					assignment.room_number, frappe.db.get_value(ASSIGNMENT, conflict, "stay_reservation")
				)
			)
	from frappoint.vuna_hospitality.services import stay_times

	early = stay_times.early_check_in(stay)
	if early.fee_minor:
		stay_times.post_fee(
			stay,
			stay_times.EARLY_CHECK_IN,
			early.policy,
			early.policy_name,
			early.fee_minor,
			waive=waive_early_fee,
			waive_reason=early_fee_reason,
		)
	for guest in guests:
		transition(
			(STAY_GUEST, guest.name),
			"Checked In",
			updates={"actual_check_in": now},
			event_type="Guest Checked In",
			ignore_permissions=True,
		)
	if not joining_occupied_room:
		transition(
			assignment,
			"Occupied",
			updates={"start_datetime": min(now, get_datetime(assignment.start_datetime))},
			event_type="Room Occupied",
			ignore_permissions=True,
		)
	transition(
		stay,
		"In House",
		event_type="Checked In",
		data={"room": assignment.room_number},
		ignore_permissions=True,
	)
	mark_room(
		assignment.hotel_room, occupancy_status="Occupied", reason=_("Checked in: {0}").format(stay.name)
	)
	if room_override:
		log_event(
			STAY,
			stay.name,
			"Checked In to Room Not Ready",
			reason=room_override,
			data={"room": assignment.room_number, "condition": condition},
		)
	for guest in guests:
		guest_register.capture(guest.name)
	refresh_booking(stay.hotel_booking)
	notifications.notify(notifications.CHECK_IN, stay=stay.name)


def check_in_guest(stay_guest: str) -> None:
	"""Check in a companion who arrives after the stay was checked in."""
	guest = frappe.get_doc(STAY_GUEST, stay_guest)
	stay = _lock_stay(guest.stay_reservation)
	if stay.status not in IN_HOUSE_STATUSES:
		frappe.throw(_("Check the stay in first."))
	guest.reload()
	if guest.age_category == ADULT and not guest.registration_complete:
		frappe.throw(_("Register {0} before checking them in.").format(guest.guest_name))
	guest_register.assert_complete([guest.name])
	transition(
		guest,
		"Checked In",
		updates={"actual_check_in": now_datetime()},
		event_type="Guest Checked In",
		ignore_permissions=True,
	)
	guest_register.capture(guest.name)


def check_out(stay_name: str, override_reason: str | None = None) -> None:
	"""Check the stay out. Leaving before the booked departure gives the remaining nights back.

	Every open folio must be at zero. `override_reason` lets a Front Desk Manager check the guest
	out anyway; the folios then stay open for settlement.
	"""
	stay = _lock_stay(stay_name)
	if stay.status not in IN_HOUSE_STATUSES:
		frappe.throw(_("Stay {0} is {1} and can't be checked out.").format(stay.name, _(stay.status)))

	now = now_datetime()
	business_date = _business_date(stay.property)
	# The guest is charged at least the first night; a day-use stay its day (R2-5).
	leaving_on = max(business_date, add_days(stay.arrival_date, 1))
	day_use = stay.stay_type == "Day Use"
	# Nights the guest used that night audit hasn't posted yet (a same-day departure) are charged
	# now, with night audit's posting keys, so they are settled before the guest leaves.
	night_audit.post_due_nights(stay.name, leaving_on, business_date)
	# Unused package allowances end with the stay (F9); this leaves the balance unchanged.
	allowances.expire(stay.name, business_date, everything=True)
	early = getdate(leaving_on) < getdate(stay.departure_date)
	if early:
		# The fee is part of what the guest must settle before leaving.
		policies.post_fee(stay, policies.EARLY_DEPARTURE, from_date=leaving_on)
	# The balance override never excuses these: it permits only the balance (scenario 37).
	assert_no_check_out_blockers(stay)
	assert_ready_to_check_out(stay, override_reason)

	if early:
		_shorten_stay(stay, getdate(leaving_on))

	assignment = current_assignment(stay.room_occupancy)
	if assignment and room_share.others_in_house(stay):
		# Another sharer is still in the room (R2-1): it stays occupied for them.
		assignment = None
	if assignment:
		transition(
			assignment,
			"Released",
			updates={"end_datetime": now, "end_date": stay.departure_date if day_use else leaving_on},
			event_type="Room Released",
			ignore_permissions=True,
		)
		mark_room(
			assignment.hotel_room,
			occupancy_status="Vacant",
			housekeeping_condition="Dirty",
			reason=_("Checked out: {0}").format(stay.name),
		)
		housekeeping.on_room_vacated(assignment.hotel_room, stay.name, "Check-out")
	for guest in active_guests(stay.name):
		if guest.status == "Checked In":
			transition(
				(STAY_GUEST, guest.name),
				"Checked Out",
				updates={"actual_check_out": now},
				ignore_permissions=True,
			)
		else:
			transition((STAY_GUEST, guest.name), "Did Not Stay", ignore_permissions=True)
	transition(
		stay,
		"Checked Out",
		event_type="Checked Out",
		data={"early_departure": early},
		ignore_permissions=True,
	)
	folio.close_idle_folios(stay.name, reason=_("Checked out with nothing to invoice"))
	post_stay.open_after_check_out(stay.name)
	refresh_booking(stay.hotel_booking)
	notifications.notify(notifications.CHECK_OUT, stay=stay.name)


def depart_early(stay_name: str) -> dict | None:
	"""The guest leaves today, before the booked departure: charge the early-departure fee and
	give the remaining nights back now, so the guest can settle the fee before checking out.

	Returns the fee posted ({"name", "amount", "folio"}) or None.
	"""
	stay = _lock_stay(stay_name)
	if stay.status not in IN_HOUSE_STATUSES:
		frappe.throw(_("Stay {0} is {1}.").format(stay.name, _(stay.status)))
	business_date = _business_date(stay.property)
	leaving_on = getdate(max(business_date, add_days(stay.arrival_date, 1)))
	if leaving_on >= getdate(stay.departure_date):
		frappe.throw(
			_("Stay {0} already leaves on {1}.").format(stay.name, frappe.format(stay.departure_date, "Date"))
		)
	fee = policies.post_fee(stay, policies.EARLY_DEPARTURE, from_date=leaving_on)
	# The stay now leaves on `leaving_on`; night audit rolls it to Due Out as for any departure.
	_shorten_stay(stay, leaving_on)
	return fee


def _shorten_stay(
	stay, new_departure, event_type: str = "Early Departure", reason: str | None = None
) -> None:
	"""Early departure, or a shortened stay: release the remaining nights and stop pricing them.
	A fee is posted by the caller first, from these nights (F12)."""
	occupancy = frappe.get_doc(OCCUPANCY, stay.room_occupancy)
	# A shared room (R2-1) gives back only the nights no other sharer needs, below.
	shared = room_share.is_shared(occupancy.name)
	if not shared:
		inventory.release(occupancy.room_type, new_departure, stay.departure_date, kind=inventory.SOLD)
	table = frappe.qb.DocType(RATE_NIGHT)
	(
		frappe.qb.update(table)
		.set(table.posting_state, "Cancelled")
		.set(table.override_reason, reason or _("Early departure"))
		.where(table.stay_reservation == stay.name)
		.where(table.night_date >= new_departure)
		.where(table.posting_state == "Pending")
	).run()
	kept = frappe.get_all(
		RATE_NIGHT,
		filters={"stay_reservation": stay.name, "posting_state": ["!=", "Cancelled"]},
		pluck="total",
	)
	total_minor = sum(to_minor(amount, stay.currency) for amount in kept)
	nights = len(inventory.nights_between(stay.arrival_date, new_departure))
	booked_departure = stay.departure_date
	if not shared:
		frappe.db.set_value(OCCUPANCY, occupancy.name, "end_date", new_departure)
		frappe.db.set_value(
			MEMBERSHIP,
			{"room_occupancy": occupancy.name, "stay_reservation": stay.name},
			"end_date",
			new_departure,
		)
	stay.update(
		{
			"departure_date": new_departure,
			"nights": nights,
			"total_amount": from_minor(total_minor, stay.currency),
			"average_rate": from_minor(total_minor // max(nights, 1), stay.currency),
		}
	)
	stay.flags[reservations.SERVICE_FLAG] = True
	stay.save(ignore_permissions=True)
	if shared:
		room_share.departure_moved(stay, new_departure)
	else:
		_move_assignment_end(stay, new_departure)
	# A group block's stay gives the nights back to the block (R2-2).
	group_blocks.after_change(stay.hotel_booking)
	folio.refresh_stay_pending(stay.name)
	log_event(
		STAY,
		stay.name,
		event_type,
		reason=reason,
		data={"booked_departure": str(booked_departure), "departure": str(new_departure)},
	)


# --------------------------------------------------------------------------- extend or shorten (F13)

AMENDABLE_STATUSES = (*PRE_ARRIVAL_STATUSES, *IN_HOUSE_STATUSES)


class StayChangeError(frappe.ValidationError):
	pass


def _move_assignment_end(stay, new_departure) -> None:
	"""The stay's room is held until the new departure's check-out time."""
	assignment = current_assignment(stay.room_occupancy)
	if not assignment:
		return
	_start, end = stay_window(stay, end_date=new_departure)
	frappe.db.set_value(
		ASSIGNMENT, assignment.name, {"end_date": getdate(new_departure), "end_datetime": end}
	)


def departure_change(stay_name: str, new_departure) -> dict:
	"""What moving the departure would do, without doing it: the nights added or given up, their
	price, any restriction broken, any early-departure fee, and whether the room is free."""
	stay = frappe.get_doc(STAY, stay_name)
	return _plan_departure_change(stay, getdate(new_departure))


def _plan_departure_change(stay, new_departure) -> dict:
	from frappoint.vuna_hospitality.services import restrictions
	from frappoint.vuna_hospitality.services.quote import quote

	if stay.status not in AMENDABLE_STATUSES:
		frappe.throw(
			_("Stay {0} is {1}; its dates can't change.").format(stay.name, _(stay.status)), StayChangeError
		)
	if stay.stay_type == "Day Use":
		frappe.throw(
			_("A day-use stay keeps its day. Cancel it and book a new stay instead."), StayChangeError
		)
	old = getdate(stay.departure_date)
	business_date = _business_date(stay.property)
	if new_departure <= getdate(stay.arrival_date):
		frappe.throw(_("The stay must keep at least one night."), StayChangeError)
	if new_departure == old:
		frappe.throw(_("The stay already leaves on {0}.").format(frappe.format(old, "Date")), StayChangeError)
	plan = frappe._dict(
		stay=stay.name,
		old_departure=old,
		new_departure=new_departure,
		extend=new_departure > old,
		currency=stay.currency,
		restrictions=restrictions.check(
			stay.property, stay.rate_plan, stay.room_type, stay.arrival_date, new_departure, amendment=True
		),
		problems=[],
		fee=0,
		quote=None,
	)
	if plan.extend:
		q = quote(
			stay.property,
			old,
			new_departure,
			stay.room_type,
			stay.rate_plan,
			stay.adults,
			stay.children,
			frappe.parse_json(stay.child_ages) if stay.child_ages else None,
			# The restrictions are checked for the whole stay, above, not for the added nights alone.
			override_restrictions=True,
			amendment=True,
			# A group block's stay may use the block's rooms (R2-2).
			extra_available=group_blocks.unpicked_nights(
				group_blocks.block_of(stay.hotel_booking), stay.room_type, old, new_departure
			),
		)
		plan.quote = q
		plan.nights = len(q.nights)
		plan.amount = from_minor(q.total_minor, stay.currency)
		plan.problems.extend(q.reasons)
		assignment = current_assignment(stay.room_occupancy)
		if assignment:
			start, _end = stay_window(stay, start_date=old)
			_start, end = stay_window(stay, end_date=new_departure)
			turnover = frappe.db.get_value("Hotel Property", stay.property, "turnover_minutes")
			if find_conflict(assignment.hotel_room, start, end, turnover, stay.room_occupancy):
				plan.problems.append(
					_("Room {0} is taken after {1}. Move the guest to another room first.").format(
						assignment.room_number, frappe.format(old, "Date")
					)
				)
			closed = room_closed(assignment.hotel_room, old, new_departure)
			if closed:
				plan.problems.append(
					_("Room {0} is {1} on those nights.").format(assignment.room_number, _(closed))
				)
	else:
		posted = frappe.get_all(
			RATE_NIGHT,
			filters={
				"stay_reservation": stay.name,
				"posting_state": "Posted",
				"night_date": [">=", new_departure],
			},
			pluck="night_date",
		)
		if posted:
			plan.problems.append(
				_("The night of {0} is already charged; the stay can't end before {1}.").format(
					frappe.format(max(posted), "Date"), frappe.format(add_days(max(posted), 1), "Date")
				)
			)
		if stay.status in IN_HOUSE_STATUSES and new_departure < business_date:
			plan.problems.append(_("An in-house stay can't end before today's business date."))
		given_up = policies.pending_nights(stay.name, new_departure)
		plan.nights = -len(given_up)
		plan.amount = -from_minor(sum(given_up), stay.currency)
		if stay.status in IN_HOUSE_STATUSES:
			plan.fee = policies.fee_quote(stay, policies.EARLY_DEPARTURE, new_departure).amount
	plan.can_override = restrictions.can_override()
	return plan


def change_departure(stay_name: str, new_departure, override_reason: str | None = None) -> dict:
	"""Extend or shorten the stay (design §11.2): re-quote the added nights and take their rooms
	under lock, or give the dropped nights back. Returns what changed.

	Restrictions are checked for the whole new stay; a Revenue or Front Desk Manager may override
	them with a reason, recorded on the stay. Shortening an in-house stay charges its
	early-departure fee, as leaving early does.
	"""
	from frappoint.vuna_hospitality.services import restrictions

	stay = _lock_stay(stay_name)
	new_departure = getdate(new_departure)
	plan = _plan_departure_change(stay, new_departure)
	if plan.problems:
		frappe.throw(" ".join(plan.problems), StayChangeError)
	if plan.restrictions:
		if not (override_reason or "").strip():
			frappe.throw(
				_(
					"The new dates break a restriction: {0}. A Revenue or Front Desk Manager can override it with a reason."
				).format(restrictions.describe(plan.restrictions)),
				restrictions.RestrictionError,
			)
		override_reason = restrictions.assert_override(override_reason)

	old = plan.old_departure
	if plan.extend:
		_extend_stay(stay, plan)
	else:
		if stay.status in IN_HOUSE_STATUSES:
			policies.post_fee(stay, policies.EARLY_DEPARTURE, from_date=new_departure)
		_shorten_stay(stay, new_departure, event_type="Stay Shortened", reason=_("Stay shortened"))
	if override_reason:
		_record_override(stay, plan.restrictions, override_reason)
	_roll_after_change(stay)
	refresh_booking(stay.hotel_booking)
	# A new departure is a new occurrence: the amended-booking message goes out again.
	notifications.notify(notifications.BOOKING_AMENDED, stay=stay.name, occurrence=f"to:{new_departure}")
	return {
		"stay": stay.name,
		"from": str(old),
		"to": str(new_departure),
		"nights": plan.nights,
		"amount": plan.amount,
		"fee": plan.fee,
	}


def _extend_stay(stay, plan) -> None:
	q = plan.quote
	shared = room_share.is_shared(stay.room_occupancy)
	# A group block's stay takes the block's rooms first (R2-2).
	group_blocks.free_for(stay.hotel_booking, stay.room_type, plan.old_departure, plan.new_departure)
	if shared:
		# A shared room (R2-1) takes only the nights it doesn't hold for another sharer already;
		# a full night refuses it and the request rolls back.
		reservations.create_rate_nights(stay.property, stay.name, q)
		room_share.departure_moved(stay, plan.new_departure)
	else:
		# Take the rooms first, under lock: this fails before anything is written if a night is full.
		inventory.acquire(stay.room_type, plan.old_departure, plan.new_departure, kind=inventory.SOLD)
		reservations.create_rate_nights(stay.property, stay.name, q)
		frappe.db.set_value(OCCUPANCY, stay.room_occupancy, "end_date", plan.new_departure)
		frappe.db.set_value(
			MEMBERSHIP,
			{"room_occupancy": stay.room_occupancy, "stay_reservation": stay.name},
			"end_date",
			plan.new_departure,
		)
	kept = frappe.get_all(
		RATE_NIGHT,
		filters={"stay_reservation": stay.name, "posting_state": ["!=", "Cancelled"]},
		pluck="total",
	)
	total_minor = sum(to_minor(amount, stay.currency) for amount in kept)
	nights = len(inventory.nights_between(stay.arrival_date, plan.new_departure))
	stay.update(
		{
			"departure_date": plan.new_departure,
			"nights": nights,
			"total_amount": from_minor(total_minor, stay.currency),
			"average_rate": from_minor(total_minor // max(nights, 1), stay.currency),
		}
	)
	stay.flags[reservations.SERVICE_FLAG] = True
	stay.save(ignore_permissions=True)
	if not shared:
		_move_assignment_end(stay, plan.new_departure)
	group_blocks.after_change(stay.hotel_booking)
	folio.refresh_stay_pending(stay.name)
	log_event(
		STAY,
		stay.name,
		"Stay Extended",
		data={
			"booked_departure": str(plan.old_departure),
			"departure": str(plan.new_departure),
			"nights_added": plan.nights,
			"amount": plan.amount,
		},
	)


def _record_override(stay, broken: list[dict], reason: str) -> None:
	from frappoint.vuna_hospitality.services.restrictions import describe

	stay.reload()
	stay.update(
		{
			"overridden_restrictions": describe(broken),
			"restriction_override_reason": reason,
			"restriction_override_by": frappe.session.user,
		}
	)
	stay.flags[reservations.SERVICE_FLAG] = True
	stay.save(ignore_permissions=True)
	log_event(
		STAY,
		stay.name,
		"Restriction Overridden",
		reason=reason,
		data={"restrictions": [item["reason"] for item in broken]},
	)


def _roll_after_change(stay) -> None:
	"""A Due Out stay that now leaves later is In House again; an In House stay that now leaves by
	the next business date is Due Out, as night audit would have marked it."""
	stay.reload()
	next_date = add_days(_business_date(stay.property), 1)
	departure = getdate(stay.departure_date)
	if stay.status == "Due Out" and departure > next_date:
		transition(stay, "In House", event_type="Stay Extended", ignore_permissions=True)
	elif stay.status == "In House" and departure <= _business_date(stay.property):
		transition(stay, "Due Out", event_type="Stay Shortened", ignore_permissions=True)


def assert_guarantee_satisfied(stay) -> None:
	"""Check-in needs the stay's deposit paid, or waived by a Front Desk Manager (F12)."""
	try:
		deposits.assert_satisfied(stay)
	except deposits.DepositRequiredError as error:
		raise CheckInRefusedError(str(error)) from error


def check_out_blockers(stay) -> list[dict]:
	"""What must be resolved before the guest leaves, besides the balance (plan F19, scenario 37).

	- a checked-in adult whose registration is incomplete;
	- a service charge that failed to post to the stay;
	- a payment to the stay's folios still in progress (an M-Pesa prompt, say);
	- a folio whose invoice failed to submit (Settlement Pending).

	No override covers these. An open balance is a separate rule a Front Desk Manager may override.
	"""
	stay_name = stay if isinstance(stay, str) else stay.name
	blockers = []
	for guest in frappe.get_all(
		STAY_GUEST,
		filters={
			"stay_reservation": stay_name,
			"status": "Checked In",
			"age_category": ADULT,
			"registration_complete": 0,
		},
		fields=["name", "guest_name"],
	):
		blockers.append(
			{
				"kind": "registration",
				"label": _("{0}'s registration is incomplete").format(guest.guest_name or guest.name),
				"name": guest.name,
			}
		)
	for row in frappe.get_all(
		"Service Participant",
		filters={"stay_reservation": stay_name, "status": "Failed"},
		fields=["name", "guest_name", "service_type"],
	):
		blockers.append(
			{
				"kind": "service_charge",
				"label": _("{0} for {1} failed to post to the folio").format(
					row.service_type, row.guest_name
				),
				"name": row.name,
			}
		)
	folios = frappe.get_all(
		folio.FOLIO, filters={"stay_reservation": stay_name}, fields=["name", "status", "folio_label"]
	)
	names = [row.name for row in folios]
	if names:
		split = frappe.qb.DocType("Folio Payment Split")
		payment = frappe.qb.DocType("Folio Payment")
		pending = (
			frappe.qb.from_(split)
			.join(payment)
			.on(payment.name == split.parent)
			.select(payment.name, payment.mode_of_payment)
			.distinct()
			.where(split.guest_folio.isin(names))
			.where(payment.status == "Pending")
		).run(as_dict=True)
		blockers += [
			{
				"kind": "payment",
				"label": _("Payment {0} ({1}) is still in progress").format(row.name, row.mode_of_payment),
				"name": row.name,
			}
			for row in pending
		]
	blockers += [
		{
			"kind": "settlement",
			"label": _("Folio {0} ({1}): its invoice failed to submit").format(row.folio_label, row.name),
			"name": row.name,
		}
		for row in folios
		if row.status == "Settlement Pending"
	]
	return blockers


def assert_no_check_out_blockers(stay) -> None:
	blockers = check_out_blockers(stay)
	if blockers:
		frappe.throw(
			_("Resolve before check-out: {0}.").format("; ".join(row["label"] for row in blockers)),
			CheckOutBlockedError,
		)


def assert_ready_to_check_out(stay, override_reason: str | None = None) -> None:
	"""Check-out needs every open folio at zero, or a Front Desk Manager's override."""
	folio.assert_folios_settled(stay, override_reason)


def _business_date(property_name: str):
	return getdate(frappe.db.get_value("Hotel Property", property_name, "business_date"))


# --------------------------------------------------------------------------- views


def front_desk_today(property_name: str) -> dict:
	"""Arrivals, in-house stays and departures for the property's business date."""
	business_date = _business_date(property_name)
	fields = [
		"name",
		"property",
		"status",
		"hotel_booking",
		"lead_guest",
		"lead_guest_name",
		"room_type",
		"room_occupancy",
		"arrival_date",
		"departure_date",
		"nights",
		"adults",
		"children",
		"eta",
	]
	arrivals = frappe.get_all(
		STAY,
		filters={
			"property": property_name,
			"status": ["in", PRE_ARRIVAL_STATUSES],
			"arrival_date": ["<=", business_date],
			"departure_date": [">", business_date],
		},
		fields=fields,
		order_by="arrival_date asc, eta asc",
	)
	in_house = frappe.get_all(
		STAY,
		filters={"property": property_name, "status": ["in", IN_HOUSE_STATUSES]},
		fields=fields,
		order_by="departure_date asc",
	)
	departures = [stay for stay in in_house if getdate(stay.departure_date) <= business_date]
	_add_room_details([*arrivals, *in_house])
	# F20: pending messages and open traces, so the desk sees them in the list.
	pending = guest_messages.pending_counts([stay.name for stay in (*arrivals, *in_house)])
	for stay in (*arrivals, *in_house):
		stay["pending_messages"] = pending[stay.name]["messages"]
		stay["open_traces"] = pending[stay.name]["traces"]
	return {
		"property": property_name,
		"business_date": business_date,
		"traces_due": guest_messages.traces_due(property_name, business_date),
		"arrivals": arrivals,
		"in_house": in_house,
		"departures": departures,
	}


def _add_room_details(stays: list) -> None:
	occupancies = [stay.room_occupancy for stay in stays if stay.room_occupancy]
	assignments = {
		row.room_occupancy: row
		for row in frappe.get_all(
			ASSIGNMENT,
			filters={"room_occupancy": ["in", occupancies or [""]], "status": ["in", ACTIVE_ASSIGNMENTS]},
			fields=["room_occupancy", "hotel_room", "room_number", "do_not_move", "status"],
		)
	}
	rooms = {
		row.name: row
		for row in frappe.get_all(
			HOTEL_ROOM,
			filters={"name": ["in", [a.hotel_room for a in assignments.values()] or [""]]},
			fields=["name", "housekeeping_condition"],
		)
	}
	type_names = dict(
		frappe.get_all(
			"Room Type",
			filters={"name": ["in", list({s.room_type for s in stays}) or [""]]},
			fields=["name", "room_type_name"],
			as_list=True,
		)
	)
	ready_by_property = {}
	for stay in stays:
		assignment = assignments.get(stay.room_occupancy)
		room = rooms.get(assignment.hotel_room) if assignment else None
		stay["room_type_name"] = type_names.get(stay.room_type)
		stay["room"] = assignment.hotel_room if assignment else None
		stay["room_number"] = assignment.room_number if assignment else None
		stay["room_locked"] = bool(assignment and assignment.do_not_move)
		stay["room_condition"] = room.housekeeping_condition if room else None
		ready = ready_by_property.setdefault(
			stay.get("property"), housekeeping.ready_conditions(stay.get("property"))
		)
		# A sharer arriving in a room another sharer already uses (R2-1) moves into it as it is.
		stay["room_ready"] = bool(
			room and (room.housekeeping_condition in ready or assignment.status == "Occupied")
		)
		stay["room_ready_text"] = " or ".join(ready)


def _stay_services(stay_name: str) -> list:
	from frappoint.vuna_hospitality.services.service_charges import stay_services

	return stay_services(stay_name)


def can_view_personal(user: str | None = None) -> bool:
	"""Whether `user` may see a stay's folios and each occupant's personal services (F20)."""
	return bool(set(PERSONAL_DATA_ROLES) & set(frappe.get_roles(user)))


def _early_check_in(stay) -> dict | None:
	from frappoint.vuna_hospitality.services.stay_times import early_check_in

	early = early_check_in(stay)
	return dict(early) if early.early else None


def stay_details(stay_name: str) -> dict:
	"""Reservation 360: the stay, its guests, its rooms over time, its nightly prices and its history."""
	stay = frappe.get_doc(STAY, stay_name)
	summary = stay.as_dict(no_default_fields=True)
	summary["name"] = stay.name
	_add_room_details([summary])
	summary["rate_plan_name"] = frappe.db.get_value("Rate Plan", stay.rate_plan, "rate_plan_name")
	summary["business_date"] = _business_date(stay.property)
	guests = frappe.get_all(
		STAY_GUEST,
		filters={"stay_reservation": stay.name},
		fields=[
			"name",
			"guest_profile",
			"guest_name",
			"role",
			"age_category",
			"status",
			"registration_complete",
			"actual_check_in",
			"actual_check_out",
		],
		order_by="creation asc",
	)
	assignments = frappe.get_all(
		ASSIGNMENT,
		filters={"stay_reservation": stay.name, "status": ["!=", "Cancelled"]},
		fields=[
			"name",
			"hotel_room",
			"room_number",
			"status",
			"do_not_move",
			"start_datetime",
			"end_datetime",
			"move_reason",
			"previous_assignment",
		],
		order_by="start_datetime asc, creation asc",
	)
	nights = frappe.get_all(
		RATE_NIGHT,
		filters={"stay_reservation": stay.name},
		fields=["night_date", "room_rate", "total", "posting_state"],
		order_by="night_date asc",
	)
	references = [stay.name, *(a.name for a in assignments), *(g.name for g in guests)]
	events = frappe.get_all(
		"Hospitality Event Log",
		filters={"reference_name": ["in", references]},
		fields=["event_type", "from_status", "to_status", "reason", "user", "timestamp", "reference_doctype"],
		order_by="timestamp desc, creation desc",
		limit=100,
	)
	folios = frappe.get_all(
		folio.FOLIO,
		filters={"stay_reservation": stay.name},
		fields=[
			"name",
			"folio_label",
			"status",
			"is_default",
			"payee_name",
			"balance",
			"pending_total",
			"currency",
		],
		order_by="window_number asc, creation asc",
	)
	owing = from_minor(
		sum(to_minor(row.balance, row.currency) for row in folios if row.status in folio.POSTABLE_STATUSES),
		stay.currency,
	)
	status = stay.status
	business_date = summary["business_date"]
	leaving_early = status in IN_HOUSE_STATUSES and getdate(
		max(business_date, add_days(stay.arrival_date, 1))
	) < getdate(stay.departure_date)
	early_fee = (
		policies.fee_quote(stay, policies.EARLY_DEPARTURE, max(business_date, add_days(stay.arrival_date, 1)))
		if leaving_early
		else None
	)
	is_manager = bool(set(FOLIO_MANAGER_ROLES) & set(frappe.get_roles()))
	# F20: what the guest register still needs from each adult before check-in.
	register_on = guest_register.is_required(stay.property)
	for guest in guests:
		guest["register_missing"] = (
			guest_register.missing(guest.name)
			if register_on and guest.status in ("Expected", "Registered")
			else []
		)
	# F20: occupants' folios and personal services are for the roles that handle them; anyone who
	# can open the stay still sees who is in it.
	personal = can_view_personal()
	return {
		"stay": summary,
		"guests": guests,
		"assignments": assignments,
		"nights": nights,
		"events": events,
		"folios": folios if personal else [],
		"open_balance": owing if personal else None,
		# F12: the deposit, the booked policies, and what leaving early would cost today.
		"deposit": deposits.deposit_details(stay.name),
		"policies": policies.stay_policies(stay),
		# F15: spa and salon appointments charged to this stay's guests.
		"services": _stay_services(stay.name) if personal else [],
		# F20: messages taken for the guests, and departments' follow-ups.
		**guest_messages.stay_messages(stay.name),
		"early_departure_fee": early_fee.amount if early_fee else 0,
		"post_stay_until": post_stay.window_end(stay.name) if status == "Checked Out" else None,
		"actions": {
			"can_assign": status in PRE_ARRIVAL_STATUSES,
			"can_check_in": status in PRE_ARRIVAL_STATUSES
			and getdate(stay.arrival_date) <= summary["business_date"]
			and (
				summary["business_date"] < getdate(stay.departure_date)
				# A day-use stay (R2-5) arrives and leaves on its one day.
				or (stay.stay_type == "Day Use" and summary["business_date"] == getdate(stay.departure_date))
			),
			# R2-5: what checking in now would cost, and a late check-out for in-house guests.
			"early_check_in": _early_check_in(stay) if status in PRE_ARRIVAL_STATUSES else None,
			"can_late_check_out": status in IN_HOUSE_STATUSES and stay.stay_type != "Day Use",
			# A Front Desk Manager may check a guest into a room housekeeping hasn't released (F17).
			"can_override_room": bool(set(RESERVATION_MANAGER_ROLES) & set(frappe.get_roles())),
			"can_move": status in IN_HOUSE_STATUSES,
			"can_check_out": status in IN_HOUSE_STATUSES,
			# F19: what stops check-out besides the balance; no override covers these.
			"check_out_blockers": check_out_blockers(stay.name) if status in IN_HOUSE_STATUSES else [],
			"can_edit_guests": status in GUEST_EDITABLE_STATUSES,
			"can_view_folios": personal and bool(folios) and bool(frappe.has_permission(folio.FOLIO, "read")),
			"can_view_personal": personal,
			"guest_register": register_on,
			"can_message": bool(set(guest_messages.MESSAGE_ROLES) & set(frappe.get_roles())),
			"can_override_check_out": is_manager,
			"leaving_early": leaving_early,
			"can_waive_deposit": is_manager,
			# F13: extend or shorten, and book against a restriction.
			# A day-use stay keeps its day (R2-5).
			"can_change_dates": status in AMENDABLE_STATUSES and stay.stay_type != "Day Use",
			# Before arrival: new dates, room type, rate plan or guests (services/amendments.py).
			"can_amend": status in ("Held", "Confirmed", "Due In")
			and stay.stay_type != "Day Use"
			and bool(set(RESERVATION_ROLES) & set(frappe.get_roles()))
			and not room_share.others_in_room(stay),
			# R2-1: independent sharers, when Hospitality Settings allows them or the room is shared.
			"room_share": room_share.enabled() or room_share.is_shared(stay.room_occupancy),
			"can_override_restrictions": bool(
				set(("System Manager", "Hospitality Manager", "Revenue Manager", "Front Desk Manager"))
				& set(frappe.get_roles())
			),
		},
	}


# --------------------------------------------------------------------------- setup


def install_default_move_reasons() -> None:
	if not frappe.db.table_exists("Room Move Reason"):
		return
	for reason in DEFAULT_MOVE_REASONS:
		if not frappe.db.exists("Room Move Reason", reason):
			frappe.get_doc({"doctype": "Room Move Reason", "reason": reason}).insert(ignore_permissions=True)
