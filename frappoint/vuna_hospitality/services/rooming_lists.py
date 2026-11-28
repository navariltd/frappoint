"""Rooming lists: a group's guest list loaded into its block in one go (design §13.3; plan R2-3).

The organiser sends a spreadsheet (CSV or Excel, read with Frappe's own readers) or staff fill the
grid on the block's page. Each row is **one guest**:

| Column | Meaning |
| --- | --- |
| Reference | The group's own, stable reference for the guest (required). |
| First Name, Last Name, Email, Phone | Who the guest is. |
| Room Type, Arrival, Departure | The room; dates default to the block's. |
| Age Category, Child Age | Adult (default), Child or Infant. |
| Share With | The Reference of the guest whose room this guest shares. |
| Separate Bill | Yes: the sharer keeps a stay and bill of their own (independent room sharing). |
| Billing | Blank (the block's default), Guest Pays, Room Charges to Group, All Charges to Group. |
| Notes | Copied to the stay. |

**Everything is checked first** (`preview`): references, room types, dates, guest profiles (an
email or phone that matches one existing profile uses it; one that matches several needs
picking), Do Not Rent, room capacity with everyone sharing it, the block's allotment on every
night, and whether the block's master folio is open for group billing. Nothing is written.

**Then one transaction** (`apply`) creates the stays from the block (confirmed), their guests and
rooms, sharers and billing; or, with `place_valid_only`, only the rows that pass, returning the
others as a correction list. Nights beyond the block's allotment need a manager's reason.

**Loading again** updates by Reference instead of adding: a guest whose details now match another
person is replaced on the stay (posted charges keep the guest and room that consumed them), a
changed room type or dates amends the stay, and a guest missing from the new list is reported,
never cancelled.
"""

import base64
import re

import frappe
from frappe import _
from frappe.utils import cint, getdate

from frappoint.vuna_hospitality.services import group_blocks, inventory
from frappoint.vuna_hospitality.services.event_log import log_event

STAY = "Stay Reservation"
STAY_GUEST = "Stay Guest"
ADULT, CHILD, INFANT = "Adult", "Child", "Infant"
ACTIVE_GUEST_STATUSES = ("Expected", "Registered", "Checked In")
PRE_ARRIVAL = ("Held", "Confirmed", "Due In")
GUEST_PAYS, ROOM_TO_GROUP, ALL_TO_GROUP = "Guest Pays", "Room Charges", "All Charges"

COLUMNS = {
	"reference": ("reference", "ref", "guestreference", "guestref", "id"),
	"first_name": ("firstname", "first", "givenname"),
	"last_name": ("lastname", "surname", "last", "familyname"),
	"email": ("email", "emailaddress"),
	"phone": ("phone", "mobile", "mobileno", "phonenumber", "mobilenumber"),
	"room_type": ("roomtype", "room"),
	"arrival": ("arrival", "arrives", "checkin", "arrivaldate"),
	"departure": ("departure", "leaves", "checkout", "departuredate"),
	"age_category": ("agecategory", "age", "guesttype"),
	"child_age": ("childage",),
	"share_with": ("sharewith", "sharingwith", "roomwith", "shareswith"),
	"separate_bill": ("separatebill", "ownbill", "separate"),
	"billing": ("billing", "billinginstruction", "bill"),
	"notes": ("notes", "note", "requests"),
}
TEMPLATE_HEADERS = [
	"Reference",
	"First Name",
	"Last Name",
	"Email",
	"Phone",
	"Room Type",
	"Arrival",
	"Departure",
	"Age Category",
	"Child Age",
	"Share With",
	"Separate Bill",
	"Billing",
	"Notes",
]
BILLING = {
	"": None,
	"blockdefault": None,
	"default": None,
	"guestpays": GUEST_PAYS,
	"guest": GUEST_PAYS,
	"roomchargestogroup": ROOM_TO_GROUP,
	"roomtogroup": ROOM_TO_GROUP,
	"allchargestogroup": ALL_TO_GROUP,
	"alltogroup": ALL_TO_GROUP,
}


class RoomingListError(frappe.ValidationError):
	pass


def _key(text) -> str:
	return re.sub(r"[^a-z0-9]", "", str(text or "").lower())


# --------------------------------------------------------------------------- reading


def read_file(filename: str, content: str) -> list[dict]:
	"""Rows from an uploaded CSV or Excel file (`content` base64), keyed by column."""
	from frappe.utils.csvutils import read_csv_content
	from frappe.utils.xlsxutils import read_xlsx_file_from_attached_file

	raw = base64.b64decode(content.split(",", 1)[-1])
	if (filename or "").lower().endswith((".xlsx", ".xlsm")):
		table = read_xlsx_file_from_attached_file(fcontent=raw)
	else:
		table = read_csv_content(raw)
	if not table:
		frappe.throw(_("The file is empty."), RoomingListError)
	return rows_from_table(table)


def rows_from_table(table: list[list]) -> list[dict]:
	headers = [_column(cell) for cell in table[0]]
	if "reference" not in headers or "first_name" not in headers:
		frappe.throw(
			_("The first row must name the columns, with at least Reference and First Name."),
			RoomingListError,
		)
	rows = []
	for values in table[1:]:
		row = {
			field: values[index]
			for index, field in enumerate(headers)
			if field and index < len(values) and values[index] not in (None, "")
		}
		if row:
			rows.append(row)
	return rows


def _column(header) -> str | None:
	key = _key(header)
	return next((field for field, names in COLUMNS.items() if key in names), None)


# --------------------------------------------------------------------------- checking


def preview(block_name: str, rows: list[dict]) -> dict:
	"""Check every row without writing anything: what loading the list would do."""
	return _plan(frappe.get_doc(group_blocks.BLOCK, block_name), rows)


def _plan(block, rows: list[dict]) -> dict:
	business_date = getdate(frappe.db.get_value("Hotel Property", block.property, "business_date"))
	types = _room_types(block.property)
	existing = _existing_guests(block.name)
	sharing_on = cint(frappe.db.get_single_value("Hospitality Settings", "allow_independent_room_share"))
	plan_rows, seen = [], {}

	for index, raw in enumerate(rows, start=1):
		row = frappe._dict(_clean(raw), line=index, errors=[], warnings=[], actions=[])
		plan_rows.append(row)
		if not row.reference:
			row.errors.append(_("A Reference is required."))
		elif row.reference in seen:
			row.errors.append(
				_("Reference {0} is also on line {1}.").format(row.reference, seen[row.reference])
			)
		else:
			seen[row.reference] = index
		if not row.first_name:
			row.errors.append(_("A First Name is required."))
		if row.age_category not in (ADULT, CHILD, INFANT):
			row.errors.append(_("Age Category is Adult, Child or Infant."))
		if row.billing_error:
			row.errors.append(row.billing_error)
		row.current = existing.get(row.reference)
		_match_guest(row)

	by_ref = {row.reference: row for row in plan_rows if row.reference}
	for row in plan_rows:
		row.host = None
		if row.share_with:
			host = by_ref.get(row.share_with)
			if not host and row.share_with in existing:
				host = frappe._dict(
					existing_only=True, current=existing[row.share_with], reference=row.share_with
				)
			if not host:
				row.errors.append(
					_("Share With {0} isn't on the list or in the block.").format(row.share_with)
				)
			elif host is row:
				row.errors.append(_("A guest can't share with themselves."))
			elif not host.get("existing_only") and host.share_with:
				row.errors.append(
					_("{0} shares another guest's room; share with the guest the room is booked for.").format(
						row.share_with
					)
				)
			else:
				row.host = host
		row.kind = "sharer" if row.host and row.separate_bill else "companion" if row.host else "room"
		if row.kind == "sharer" and not sharing_on:
			row.errors.append(
				_(
					"A separate bill in a shared room needs Allow Independent Room Share in Hospitality Settings."
				)
			)
		if row.kind == "companion" and row.age_category == ADULT and row.billing:
			row.warnings.append(
				_("Billing applies to the room's stay; it's taken from the guest the room is booked for.")
			)

	# Rooms first, then sharers, who take their host's room type and dates when they give none.
	for row in sorted(plan_rows, key=lambda item: item.kind == "sharer"):
		if row.kind == "companion":
			continue
		row.room_type_name = None
		host = row.host if row.kind == "sharer" else None
		host_stay = (host.current if host.get("existing_only") else host) if host else None
		if not row.room_type_raw and row.current:
			row.room_type = row.current.room_type
		elif not row.room_type_raw and host_stay:
			row.room_type = host_stay.room_type
		else:
			row.room_type = _room_type(types, row.room_type_raw, block.property)
		if not row.room_type:
			row.errors.append(
				_("Room type {0} isn't a room type of this property.").format(
					row.room_type_raw or _("(blank)")
				)
			)
		else:
			row.room_type_name = types[row.room_type].room_type_name
		default_arrival, default_departure = block.start_date, block.end_date
		if row.current:
			default_arrival, default_departure = row.current.arrival_date, row.current.departure_date
		elif host_stay:
			default_arrival = host_stay.get("arrival") or host_stay.get("arrival_date") or default_arrival
			default_departure = (
				host_stay.get("departure") or host_stay.get("departure_date") or default_departure
			)
		row.arrival = _date(row, "arrival_raw", default_arrival)
		row.departure = _date(row, "departure_raw", default_departure)
		if row.arrival and row.departure and row.departure <= row.arrival:
			row.errors.append(_("Departure must be after arrival."))
		moved = not row.current or getdate(row.current.arrival_date) != row.arrival
		if row.arrival and row.arrival < business_date and moved:
			row.errors.append(_("Arrival is before the hotel's business date."))

	for row in plan_rows:
		if row.kind == "sharer" and row.host:
			host_type = row.host.current.room_type if row.host.get("existing_only") else row.host.room_type
			if row.room_type and host_type and row.room_type != host_type:
				row.errors.append(_("A sharer is in the same room type as {0}.").format(row.share_with))

	_plan_rooms(block, plan_rows, types)
	_plan_allotment(block, plan_rows)
	_plan_billing(block, plan_rows)

	in_list = {row.reference for row in plan_rows}
	missing = [
		{"reference": ref, "guest": guest.guest_name, "stay": guest.stay_reservation}
		for ref, guest in existing.items()
		if ref not in in_list
	]
	for row in plan_rows:
		if row.host and not row.host.get("existing_only") and row.host.errors:
			row.errors.append(_("The room's guest ({0}) has errors.").format(row.share_with))
		row.ok = not row.errors
	return {
		"block": block.name,
		"rows": [_public(row) for row in plan_rows],
		"ok": all(row.ok for row in plan_rows),
		"errors": sum(1 for row in plan_rows if not row.ok),
		"needs_override": any(row.beyond for row in plan_rows if row.ok),
		"new_stays": sum(1 for row in plan_rows if row.ok and row.kind != "companion" and not row.current),
		"not_in_list": missing,
		"_rows": plan_rows,
	}


def _clean(raw: dict) -> dict:
	text = lambda field: str(raw.get(field) or "").strip()  # noqa: E731
	billing_key = _key(raw.get("billing"))
	age = text("age_category").title() or ADULT
	return {
		"reference": text("reference"),
		"first_name": text("first_name"),
		"last_name": text("last_name"),
		"email": text("email").lower() or None,
		"phone": text("phone") or None,
		"room_type_raw": text("room_type"),
		"arrival_raw": raw.get("arrival"),
		"departure_raw": raw.get("departure"),
		"age_category": age,
		"child_age": cint(raw.get("child_age")) if text("child_age") else None,
		"share_with": text("share_with") or None,
		"separate_bill": _key(raw.get("separate_bill")) in ("yes", "y", "true", "1"),
		"billing": BILLING.get(billing_key),
		"billing_error": None
		if billing_key in BILLING
		else _("Billing is Guest Pays, Room Charges to Group, All Charges to Group, or blank."),
		"notes": text("notes") or None,
	}


def _date(row, field: str, default):
	value = row.get(field)
	if value in (None, ""):
		return getdate(default) if default else None
	try:
		return getdate(value)
	except Exception:
		row.errors.append(_("{0} isn't a date.").format(value))
		return None


def _room_types(property_name: str) -> dict:
	return {
		row.name: row
		for row in frappe.get_all(
			"Room Type",
			filters={"property": property_name},
			fields=["name", "room_type_name", "max_adults", "max_children", "max_occupancy"],
		)
	}


def _room_type(types: dict, value: str, property_name: str) -> str | None:
	"""A room type by its name, its display name, or its code without the property's prefix."""
	key = _key(value)
	if not key:
		return None
	prefix = f"{property_name}-"
	for row in types.values():
		code = row.name[len(prefix) :] if row.name.startswith(prefix) else row.name
		if key in (_key(row.name), _key(row.room_type_name), _key(code)):
			return row.name
	return None


def _existing_guests(block_name: str) -> dict:
	"""{reference: guest} for the active guests of the block's stays that came from a rooming list."""
	bookings = frappe.get_all("Hotel Booking", filters={"group_block": block_name}, pluck="name")
	if not bookings:
		return {}
	stays = {
		row.name: row
		for row in frappe.get_all(
			STAY,
			filters={
				"hotel_booking": ["in", bookings],
				"status": ["not in", ("Cancelled", "No Show", "Expired")],
			},
			fields=["name", "status", "room_type", "arrival_date", "departure_date", "adults", "children"],
		)
	}
	if not stays:
		return {}
	result = {}
	for guest in frappe.get_all(
		STAY_GUEST,
		filters={
			"stay_reservation": ["in", list(stays)],
			"status": ["in", ACTIVE_GUEST_STATUSES],
			"rooming_reference": ["is", "set"],
		},
		fields=[
			"name",
			"stay_reservation",
			"guest_profile",
			"guest_name",
			"role",
			"age_category",
			"rooming_reference",
		],
	):
		stay = stays[guest.stay_reservation]
		result[guest.rooming_reference] = frappe._dict(
			guest,
			status=stay.status,
			room_type=stay.room_type,
			arrival_date=stay.arrival_date,
			departure_date=stay.departure_date,
			adults=stay.adults,
			children=stay.children,
		)
	return result


def _match_guest(row) -> None:
	"""Which Guest Profile the row is: the one its email or phone matches, else a new one."""
	from frappoint.vuna_hospitality.services.guests import find_contact_matches

	row.guest_profile, row.guest_label = None, None
	matches = find_contact_matches(row.email, row.phone) if (row.email or row.phone) else []
	if len(matches) > 1:
		row.errors.append(
			_("{0} matches {1} guest profiles; merge the duplicates or use a different contact.").format(
				row.email or row.phone, len(matches)
			)
		)
		return
	if matches:
		profile = frappe.db.get_value(
			"Guest Profile",
			matches[0]["name"],
			["name", "full_name", "merged_into", "restriction_flag"],
			as_dict=True,
		)
		if profile.merged_into:
			profile = frappe.db.get_value(
				"Guest Profile", profile.merged_into, ["name", "full_name", "restriction_flag"], as_dict=True
			)
		if profile.restriction_flag:
			row.errors.append(_("{0} is marked Do Not Rent.").format(profile.full_name))
		row.guest_profile, row.guest_label = profile.name, profile.full_name
	elif row.current and not (row.email or row.phone):
		# No contact to match: the same name keeps the current guest.
		name = " ".join(filter(None, [row.first_name, row.last_name]))
		if _key(name) == _key(row.current.guest_name):
			row.guest_profile, row.guest_label = row.current.guest_profile, row.current.guest_name
	if row.current:
		row.replace = bool(row.guest_profile != row.current.guest_profile)
		if row.replace and row.current.status not in PRE_ARRIVAL:
			row.errors.append(
				_("{0} is in house; change the guest at the front desk.").format(row.current.guest_name)
			)


def _plan_rooms(block, rows: list, types: dict) -> None:
	"""Who sleeps in each room, its capacity, and what changes on rooms already booked."""
	for row in rows:
		if row.kind == "companion":
			continue
		row.people = [row, *[other for other in rows if other.host is row and other.kind == "companion"]]
		adults = sum(1 for person in row.people if person.age_category == ADULT)
		children = len(row.people) - adults
		if row.current:
			current_guests = frappe.get_all(
				STAY_GUEST,
				filters={
					"stay_reservation": row.current.stay_reservation,
					"status": ["in", ACTIVE_GUEST_STATUSES],
				},
				fields=["name", "age_category", "rooming_reference"],
			)
			listed = {person.reference for person in row.people}
			for guest in current_guests:
				if guest.rooming_reference not in listed:
					# Guests on the stay but not on this list stay where they are.
					adults += int(guest.age_category == ADULT)
					children += int(guest.age_category != ADULT)
		row.adults, row.children = adults, children
		limits = types.get(row.room_type)
		sharers = [other for other in rows if other.host is row and other.kind == "sharer"]
		room_adults = adults + sum(int(person.age_category == ADULT) for person in sharers)
		room_children = children + sum(int(person.age_category != ADULT) for person in sharers)
		if limits and (
			room_adults > cint(limits.max_adults)
			or room_children > cint(limits.max_children)
			or room_adults + room_children > cint(limits.max_occupancy)
		):
			row.errors.append(
				_("{0} people in one {1}; it sleeps at most {2} adults, {3} children and {4} people.").format(
					room_adults + room_children,
					limits.room_type_name,
					limits.max_adults,
					limits.max_children,
					limits.max_occupancy,
				)
			)
		if row.current:
			changes = []
			if row.current.status not in PRE_ARRIVAL:
				if (row.room_type, row.arrival, row.departure) != (
					row.current.room_type,
					getdate(row.current.arrival_date),
					getdate(row.current.departure_date),
				):
					row.errors.append(
						_("The stay is {0}; change its room or dates at the front desk.").format(
							_(row.current.status)
						)
					)
				continue
			if row.room_type != row.current.room_type:
				changes.append("room_type")
			if row.arrival != getdate(row.current.arrival_date) or row.departure != getdate(
				row.current.departure_date
			):
				changes.append("dates")
			if adults > cint(row.current.adults) or children > cint(row.current.children):
				changes.append("guests")
			row.amend = changes
		else:
			row.amend = []
	for row in rows:
		if row.kind != "companion":
			continue
		row.adults = row.children = 0
		row.amend = []
		host = row.host
		if (
			row.current
			and host
			and row.current.stay_reservation
			!= (host.current.stay_reservation if host.get("current") else None)
		):
			row.errors.append(
				_("{0} is already in another room; move them on the stay page.").format(
					row.current.guest_name
				)
			)


def _plan_allotment(block, rows: list) -> None:
	"""New rooms come from the block: nights without a room left are beyond the allotment."""
	for row in rows:
		row.beyond = []
	if block.status != group_blocks.DEFINITE:
		for row in rows:
			if row.kind != "companion" and not row.current:
				row.errors.append(
					_("Rooms are booked from a Definite block; this block is {0}.").format(_(block.status))
				)
		return
	left: dict = {}
	for row in rows:
		if row.kind == "companion" or row.current or row.errors or not row.room_type:
			continue
		if row.room_type not in left:
			left[row.room_type] = group_blocks.unpicked_nights(
				block.name, row.room_type, block.start_date, block.end_date
			)
		for night in inventory.nights_between(row.arrival, row.departure):
			if left[row.room_type].get(night, 0) > 0:
				left[row.room_type][night] -= 1
			else:
				row.beyond.append(night)
		if row.beyond:
			row.warnings.append(
				_("Beyond the block's allotment on {0}: a manager's reason is needed.").format(
					", ".join(frappe.format(night, "Date") for night in row.beyond)
				)
			)


def _plan_billing(block, rows: list) -> None:
	for row in rows:
		if row.kind == "companion":
			continue
		if row.billing in (ROOM_TO_GROUP, ALL_TO_GROUP) and not block.master_folio:
			row.errors.append(_("The block's master folio isn't open, so the group can't be billed."))


def _public(row) -> dict:
	actions = []
	if row.kind == "companion":
		actions.append(_("Shares {0}'s room").format(row.share_with))
	elif not row.current:
		actions.append(
			_("New stay") if row.kind == "room" else _("Own stay sharing {0}'s room").format(row.share_with)
		)
	if row.current:
		if row.replace:
			actions.append(_("Replaces {0}").format(row.current.guest_name))
		for change in row.amend or []:
			actions.append(
				{"room_type": _("New room type"), "dates": _("New dates"), "guests": _("More guests")}[change]
			)
		if not actions:
			actions.append(_("No change"))
	elif not row.guest_profile:
		actions.append(_("New guest profile"))
	if row.billing:
		actions.append(_("Billing: {0}").format(_(row.billing)))
	return {
		"line": row.line,
		"reference": row.reference,
		"guest": " ".join(filter(None, [row.first_name, row.last_name])),
		"guest_profile": row.guest_profile,
		"matched": row.guest_label,
		"email": row.email,
		"phone": row.phone,
		"kind": row.kind,
		"share_with": row.share_with,
		"room_type": row.room_type,
		"room_type_name": row.get("room_type_name"),
		"arrival": row.get("arrival"),
		"departure": row.get("departure"),
		"age_category": row.age_category,
		"billing": row.billing,
		"stay": row.current.stay_reservation if row.current else None,
		"actions": actions,
		"errors": row.errors,
		"warnings": row.warnings,
		"beyond": [str(night) for night in row.get("beyond") or []],
		"ok": not row.errors,
	}


# --------------------------------------------------------------------------- loading


def apply(
	block_name: str,
	rows: list[dict],
	place_valid_only: bool = False,
	override_reason: str | None = None,
) -> dict:
	"""Load the list into the block in one transaction. With errors, nothing is written unless
	`place_valid_only`, which places the rows that pass and returns the others to correct."""
	from frappoint.vuna_hospitality.constants import RESERVATION_ROLES

	if not set(RESERVATION_ROLES) & set(frappe.get_roles()):
		raise frappe.PermissionError(_("You are not allowed to load rooming lists."))
	block = frappe.get_doc(group_blocks.BLOCK, block_name)
	plan = _plan(block, rows)
	reason = (override_reason or "").strip() or None
	plan_rows = plan.pop("_rows")
	for row in plan_rows:
		if row.ok and row.get("beyond") and not reason:
			row.errors.append(
				_("Beyond the block's allotment: give a manager's reason, or remove the nights.")
			)
			row.ok = False
	for row in plan_rows:
		if row.ok and row.host and not row.host.get("existing_only") and not row.host.ok:
			row.errors.append(_("The room's guest ({0}) can't be placed.").format(row.share_with))
			row.ok = False
	if not all(row.ok for row in plan_rows) and not place_valid_only:
		return {**plan, "rows": [_public(row) for row in plan_rows], "ok": False, "applied": False}

	placed = [row for row in plan_rows if row.ok]
	_create_profiles(placed)
	_new_stays(block, placed, reason)
	_change_stays(placed)
	_add_companions(placed)
	_join_sharers(placed)
	_apply_billing(block, placed)

	log_event(
		group_blocks.BLOCK,
		block.name,
		"Rooming List Loaded",
		reason=reason,
		data={
			"placed": len(placed),
			"to_correct": len(plan_rows) - len(placed),
			"new_stays": sum(1 for row in placed if row.kind != "companion" and not row.current),
		},
	)
	result = [_public(row) for row in plan_rows]
	for public, row in zip(result, plan_rows, strict=True):
		public["stay"] = row.get("stay") or public["stay"]
		public["placed"] = row.ok
	return {
		**plan,
		"rows": result,
		"ok": all(row.ok for row in plan_rows),
		"applied": True,
		"placed": len(placed),
		"to_correct": [public for public in result if not public["placed"]],
	}


def _create_profiles(rows: list) -> None:
	from frappoint.vuna_hospitality.services.guests import create_guest

	for row in rows:
		if not row.guest_profile:
			created = create_guest(row.first_name, row.last_name or None, row.email, row.phone, force=True)
			row.guest_profile = created["guest"]


def _new_stays(block, rows: list, reason: str | None) -> None:
	from frappoint.vuna_hospitality.services.reservations import confirm

	new = [row for row in rows if row.kind != "companion" and not row.current]
	if not new:
		return
	requests = []
	for row in new:
		ages = [person.child_age for person in row.people if person.age_category != ADULT]
		requests.append(
			{
				"room_type": row.room_type,
				"arrival": row.arrival,
				"departure": row.departure,
				"lead_guest": row.guest_profile,
				"adults": row.adults or 1,
				"children": row.children,
				"child_ages": ages if ages and all(age is not None for age in ages) else None,
				"notes": row.notes,
			}
		)
	summary = group_blocks.book(
		block.name, requests, override_reason=reason if any(r.beyond for r in new) else None
	)
	for row, stay in zip(new, summary["created"], strict=True):
		row.stay = stay
		confirm(stay)
		primary = frappe.db.get_value(STAY_GUEST, {"stay_reservation": stay, "role": "Primary"}, "name")
		frappe.db.set_value(STAY_GUEST, primary, "rooming_reference", row.reference, update_modified=False)


def _change_stays(rows: list) -> None:
	"""Rooms already booked: a new guest, room type, dates or more guests."""
	from frappoint.vuna_hospitality.services import amendments, front_desk

	for row in rows:
		if not row.current:
			continue
		row.stay = row.current.stay_reservation
		if row.kind != "companion" and row.amend:
			amendments.amend_stay(
				row.stay,
				arrival=row.arrival,
				departure=row.departure,
				room_type=row.room_type,
				adults=max(row.adults, cint(row.current.adults)),
				children=max(row.children, cint(row.current.children)),
			)
		if row.replace:
			_replace_guest(row, front_desk)


def _replace_guest(row, front_desk) -> None:
	"""Put the listed person on the stay in place of the guest who had this reference. The old guest
	is removed, not deleted: posted charges keep the guest and room that consumed them."""
	stay = frappe.get_doc(STAY, row.stay)
	new = front_desk._insert_stay_guest(
		stay,
		row.guest_profile,
		front_desk.COMPANION,
		row.age_category,
		stay.lead_guest if row.age_category != ADULT else None,
	)
	frappe.db.set_value(STAY_GUEST, new, "rooming_reference", row.reference, update_modified=False)
	reason = _("Rooming list: {0} replaces {1}").format(
		" ".join(filter(None, [row.first_name, row.last_name])), row.current.guest_name
	)
	if row.current.role == "Primary":
		front_desk.set_primary_guest(new, reason)
	front_desk.remove_stay_guest(row.current.name, reason)
	frappe.db.set_value(STAY_GUEST, row.current.name, "rooming_reference", None, update_modified=False)


def _add_companions(rows: list) -> None:
	from frappoint.vuna_hospitality.services import front_desk

	for row in rows:
		if row.kind != "companion" or row.current:
			continue
		host = row.host
		stay = host.get("stay") or (host.current.stay_reservation if host.get("current") else None)
		guest = front_desk.add_stay_guest(stay, row.guest_profile, age_category=row.age_category)
		frappe.db.set_value(STAY_GUEST, guest, "rooming_reference", row.reference, update_modified=False)
		row.stay = stay


def _join_sharers(rows: list) -> None:
	from frappoint.vuna_hospitality.services import room_share

	for row in rows:
		if row.kind != "sharer" or row.current:
			continue
		host = row.host
		host_stay = host.get("stay") or (host.current.stay_reservation if host.get("current") else None)
		room_share.join(row.stay, host_stay, room_share.OWN_RATE)


def _apply_billing(block, rows: list) -> None:
	from frappoint.vuna_hospitality.services import routing

	for row in rows:
		if row.kind == "companion" or not row.billing:
			continue
		rules = frappe.get_all(
			routing.RULE,
			filters={"stay_reservation": row.stay, "is_active": 1, "target_folio": block.master_folio or ""},
			fields=["name", "route"],
		)
		if row.billing == GUEST_PAYS:
			for rule in rules:
				routing.remove_rule(rule.name, _("Rooming list: the guest pays"))
			continue
		for rule in rules:
			if rule.route != row.billing:
				routing.remove_rule(rule.name, _("Rooming list: billing changed"))
		routing.add_rule(row.stay, block.master_folio, row.billing, notes=_("Rooming list"))


def template_csv() -> str:
	"""A blank rooming list with its columns and one example row."""
	example = [
		"R-001",
		"Grace",
		"Wanjiku",
		"grace@example.com",
		"+254700000001",
		"Deluxe",
		"",
		"",
		"Adult",
		"",
		"",
		"",
		"",
		"",
	]
	return ",".join(TEMPLATE_HEADERS) + "\n" + ",".join(example) + "\n"
