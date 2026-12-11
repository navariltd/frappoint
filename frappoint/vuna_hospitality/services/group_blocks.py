"""Group blocks: rooms held for a group over its dates at a negotiated rate (design §13; plan R2-2).

A **Group Block** lists, per room type and night, the rooms **allotted** to the group. While the
block holds rooms (Definite, or Tentative when "Tentative Block Holds Rooms" is set), its
**unpicked** rooms (allotted, less those the group has booked, less those released) are kept off
general sale through the inventory counters' `block_unpicked`. Each night's unpicked count is
stored on its Group Block Day row; that stored count is the block's demand on inventory, so a
rebuild of the counters gives the same answer (`block_demand`, the inventory demand source).

**Pickup.** A stay booked from a Definite block takes one of the block's unpicked rooms on each of
its nights: the room is moved from the block to the stay under the same inventory lock, so the
group never loses a room to general sale and is never sold twice. On a night the block has no room
left, a Front Desk or Hospitality Manager may book beyond the allotment with a reason; that night
comes from general inventory and the stay is flagged.

**Giving back.** A picked-up stay that is cancelled, a no-show, leaves early or moves gives its
nights back to the block, as long as that night hasn't been released, so the group can still use
them. Every change ends with `sync`, which recomputes each night's pickup from the block's stays
and puts the inventory counters in step.

**Cutoff.** After the cutoff (the whole block on its cutoff date, or each night a set number of
days before it), the unpicked rooms are released to general sale, exactly once: the night is marked
released and later cancellations go to general sale. A block whose dates are over is Actualized.

**Master folio.** A block's stays are booked into its master booking, which owns the group's
master folio, billed to the group's Customer. Each stay booked from the block sends its room
charges, or all its charges, to the master folio through a routing rule; the rest stays on the
guest's own folio.
"""

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import add_days, cint, getdate, now_datetime

from frappoint.vuna_hospitality.constants import (
	FRONT_DESK_MANAGER,
	HOSPITALITY_MANAGER,
	RESERVATION_MANAGER_ROLES,
	RESERVATION_ROLES,
	REVENUE_MANAGER,
)
from frappoint.vuna_hospitality.services import inventory
from frappoint.vuna_hospitality.services.event_log import log_event
from frappoint.vuna_hospitality.services.feature_flag import hospitality_job

BLOCK = "Group Block"
DAY = "Group Block Day"
BOOKING = "Hotel Booking"
STAY = "Stay Reservation"
OCCUPANCY = "Room Occupancy"
SERVICE_FLAG = "from_group_block_service"

INQUIRY, TENTATIVE, DEFINITE = "Inquiry", "Tentative", "Definite"
ACTUALIZED, RELEASED, CANCELLED = "Actualized", "Released", "Cancelled"
EDITABLE = (INQUIRY, TENTATIVE, DEFINITE)
ON_CUTOFF, ROLLING = "On Cutoff Date", "Rolling"
MASTER_CHARGES = ("None", "Room Charges", "All Charges")
ACTIVE_STAY_STATUSES = ("Held", "Confirmed", "Due In", "In House", "Due Out")

# Who negotiates and manages blocks, and who may release or cancel one.
BLOCK_ROLES = (*RESERVATION_ROLES, REVENUE_MANAGER)
BLOCK_MANAGER_ROLES = ("System Manager", HOSPITALITY_MANAGER, FRONT_DESK_MANAGER, REVENUE_MANAGER)

EDITABLE_FIELDS = (
	"block_name",
	"customer",
	"sales_partner",
	"booking_source",
	"market_segment",
	"rate_plan",
	"cutoff_date",
	"release_policy",
	"release_days",
	"deducts_inventory",
	"master_charges",
	"notes",
)


class GroupBlockError(frappe.ValidationError):
	pass


class BlockAllotmentError(GroupBlockError):
	"""The block has no room left on a night a stay needs."""


def _require(roles, message: str) -> None:
	if not set(roles) & set(frappe.get_roles()):
		raise frappe.PermissionError(message)


def holds_rooms(block) -> bool:
	"""Whether the block keeps its unpicked rooms off general sale."""
	return block.status == DEFINITE or (block.status == TENTATIVE and cint(block.deducts_inventory))


def _lock(name: str):
	from frappoint.vuna_hospitality.services.reservations import _lock_row

	_lock_row(BLOCK, name)
	return frappe.get_doc(BLOCK, name)


def _save(doc) -> None:
	doc.flags[SERVICE_FLAG] = True
	doc.save(ignore_permissions=True)


# --------------------------------------------------------------------------- the block


def create_block(
	property_name: str,
	block_name: str,
	start_date,
	end_date,
	rate_plan: str,
	cutoff_date,
	booking_source: str,
	allotment: dict | None = None,
	**values,
) -> str:
	"""Open an Inquiry block. `allotment` is {room type: rooms each night}. Returns the block."""
	_require(BLOCK_ROLES, _("You are not allowed to manage group blocks."))
	from frappoint.vuna_hospitality.services.property_scope import assert_property_access

	assert_property_access(property_name)
	start_date, end_date, cutoff_date = getdate(start_date), getdate(end_date), getdate(cutoff_date)
	_check_dates(property_name, start_date, end_date, cutoff_date)
	_check_rate_plan(property_name, rate_plan)
	doc = frappe.get_doc(
		{
			"doctype": BLOCK,
			"property": property_name,
			"block_name": (block_name or "").strip(),
			"status": INQUIRY,
			"start_date": start_date,
			"end_date": end_date,
			"rate_plan": rate_plan,
			"cutoff_date": cutoff_date,
			"booking_source": booking_source,
			**{field: values[field] for field in EDITABLE_FIELDS if values.get(field) not in (None, "")},
		}
	)
	if not doc.block_name:
		frappe.throw(_("Give the group a name."), GroupBlockError)
	for room_type, rooms in (allotment or {}).items():
		_check_room_type(property_name, room_type)
		for night in inventory.nights_between(start_date, end_date):
			doc.append("days", {"room_type": room_type, "block_date": night, "allotted": cint(rooms)})
	doc.flags[SERVICE_FLAG] = True
	doc.insert(ignore_permissions=True)
	_totals(doc)
	_save(doc)
	log_event(BLOCK, doc.name, "Block Created", to_status=INQUIRY, property_name=property_name)
	return doc.name


def update_block(name: str, **values) -> None:
	"""Change the block's terms. New dates keep the nights still inside them."""
	_require(BLOCK_ROLES, _("You are not allowed to manage group blocks."))
	doc = _lock(name)
	_check_editable(doc)
	before = {field: doc.get(field) for field in (*EDITABLE_FIELDS, "start_date", "end_date")}
	for field in EDITABLE_FIELDS:
		if field in values:
			doc.set(field, values[field])
	if values.get("start_date") or values.get("end_date"):
		start = getdate(values.get("start_date") or doc.start_date)
		end = getdate(values.get("end_date") or doc.end_date)
		outside = [row for row in doc.days if not start <= getdate(row.block_date) < end]
		if any(cint(row.picked_up) for row in outside):
			frappe.throw(
				_("The group already booked rooms on nights outside the new dates. Move those stays first."),
				GroupBlockError,
			)
		for row in outside:
			doc.remove(row)
		doc.start_date, doc.end_date = start, end
	_check_dates(doc.property, getdate(doc.start_date), getdate(doc.end_date), getdate(doc.cutoff_date))
	_check_rate_plan(doc.property, doc.rate_plan)
	if doc.master_charges not in MASTER_CHARGES:
		frappe.throw(_("Choose which charges go to the master folio."), GroupBlockError)
	_sync(doc, strict=True)
	changed = {field: [before[field], doc.get(field)] for field in before if before[field] != doc.get(field)}
	log_event(
		BLOCK, name, "Block Updated", data={"changed": {k: [str(a), str(b)] for k, (a, b) in changed.items()}}
	)
	if "master_charges" in changed:
		_apply_master_routing(doc)


def set_allotment(name: str, rows: list[dict]) -> None:
	"""Set the rooms allotted: rows of {room_type, block_date (or from_date and to_date), allotted}.

	While the block holds rooms, more rooms are taken under the inventory lock: a night without
	enough free rooms refuses the change.
	"""
	_require(BLOCK_ROLES, _("You are not allowed to manage group blocks."))
	doc = _lock(name)
	_check_editable(doc)
	existing = {(row.room_type, getdate(row.block_date)): row for row in doc.days}
	for item in rows:
		room_type = item.get("room_type")
		_check_room_type(doc.property, room_type)
		rooms = cint(item.get("allotted"))
		if rooms < 0:
			frappe.throw(_("Rooms allotted can't be negative."), GroupBlockError)
		if item.get("block_date"):
			nights = [getdate(item["block_date"])]
		else:
			nights = inventory.nights_between(
				item.get("from_date") or doc.start_date, item.get("to_date") or doc.end_date
			)
		for night in nights:
			if not getdate(doc.start_date) <= night < getdate(doc.end_date):
				frappe.throw(
					_("{0} is outside the block's dates.").format(frappe.format(night, "Date")),
					GroupBlockError,
				)
			row = existing.get((room_type, night))
			if row:
				if row.release_done and rooms > cint(row.allotted):
					frappe.throw(
						_("The night of {0} was already released to sale.").format(
							frappe.format(night, "Date")
						),
						GroupBlockError,
					)
				row.allotted = rooms
			elif rooms:
				existing[(room_type, night)] = doc.append(
					"days", {"room_type": room_type, "block_date": night, "allotted": rooms}
				)
	doc.days = sorted(doc.days, key=lambda row: (row.room_type, getdate(row.block_date)))
	for index, row in enumerate(doc.days, start=1):
		row.idx = index
	_sync(doc, strict=True)
	log_event(BLOCK, name, "Allotment Changed", data={"rows": [_plain(item) for item in rows]})


def set_status(name: str, status: str, reason: str | None = None) -> None:
	"""Move the block to Inquiry, Tentative, Definite or Cancelled. A block that starts holding
	rooms takes them under the inventory lock, or is refused."""
	from frappoint.vuna_hospitality.services.status_commands import transition

	_require(BLOCK_ROLES, _("You are not allowed to manage group blocks."))
	if status in (CANCELLED,):
		_require(BLOCK_MANAGER_ROLES, _("Only a manager can cancel a group block."))
	if status not in (INQUIRY, TENTATIVE, DEFINITE, CANCELLED):
		frappe.throw(_("A block is released at its cutoff, or with Release now."), GroupBlockError)
	doc = _lock(name)
	transition(doc, status, reason=reason, event_type="Block Status Changed", ignore_permissions=True)
	doc.reload()
	_sync(doc, strict=True)
	if status == CANCELLED:
		active = len(_block_stays(doc.name))
		if active:
			log_event(BLOCK, name, "Block Cancelled With Stays", reason=reason, data={"stays": active})


def release(name: str, reason: str) -> dict:
	"""Release every unpicked room of the block to general sale now."""
	_require(BLOCK_MANAGER_ROLES, _("Only a manager can release a group block early."))
	reason = (reason or "").strip()
	if not reason:
		frappe.throw(_("Give the reason for releasing the block."), GroupBlockError)
	doc = _lock(name)
	if doc.status not in (TENTATIVE, DEFINITE):
		frappe.throw(_("Block {0} is {1}.").format(name, _(doc.status)), GroupBlockError)
	return _release_nights(doc, [row for row in doc.days if not row.release_done], reason=reason, finish=True)


# --------------------------------------------------------------------------- inventory


def block_demand(room_types: list[str], nights: list) -> dict:
	"""Inventory demand source: every block's unpicked rooms, per room type and night."""
	if not room_types or not nights:
		return {}
	wanted = set(nights)
	demand: dict = defaultdict(lambda: {"block_unpicked": 0})
	for row in frappe.get_all(
		DAY,
		filters={
			"parenttype": BLOCK,
			"room_type": ["in", list(room_types)],
			"block_date": ["between", [min(nights), max(nights)]],
			"unpicked": [">", 0],
		},
		fields=["room_type", "block_date", "unpicked"],
	):
		night = getdate(row.block_date)
		if night in wanted:
			demand[(row.room_type, night)]["block_unpicked"] += cint(row.unpicked)
	return dict(demand)


def _picked_up(block_name: str) -> dict:
	"""{(room type, night): rooms} the block's bookings hold now (overflow nights included)."""
	bookings = frappe.get_all(BOOKING, filters={"group_block": block_name}, pluck="name")
	counts: dict = defaultdict(int)
	if not bookings:
		return counts
	for row in frappe.get_all(
		OCCUPANCY,
		filters={
			"hotel_booking": ["in", bookings],
			"allocation_state": ["in", ("Held", "Confirmed")],
			# Day use takes day-use rooms, not the block's nights (R2-5).
			"occupancy_type": "Overnight",
		},
		fields=["room_type", "start_date", "end_date"],
	):
		for night in inventory.nights_between(row.start_date, row.end_date):
			counts[(row.room_type, night)] += 1
	return counts


def _sync(doc, strict: bool = False) -> None:
	"""Recompute each night's pickup and put the inventory counters in step with the block.

	`strict`: a night without enough free rooms for what the block should hold refuses the change
	(allotting, confirming). Otherwise the block takes back only what is free (a stay giving its
	nights back always frees the room it gives back).
	"""
	picked = _picked_up(doc.name)
	holding = holds_rooms(doc)
	wanted = {}
	for row in doc.days:
		key = (row.room_type, getdate(row.block_date))
		row.picked_up = picked.get(key, 0)
		expected = 0
		if holding and not row.release_done:
			expected = max(cint(row.allotted) - cint(row.released) - cint(row.picked_up), 0)
		if expected != cint(row.unpicked):
			wanted[key] = (row, expected - cint(row.unpicked))
	if wanted:
		_apply(wanted, strict)
	_totals(doc)
	_save(doc)


def _apply(wanted: dict, strict: bool) -> None:
	keys = sorted(wanted)
	room_types, nights = {key[0] for key in keys}, {key[1] for key in keys}
	inventory.ensure_rows(room_types, nights)
	rows = inventory.lock_rows(room_types, nights)
	take, give = {}, {}
	for key in keys:
		row, delta = wanted[key]
		counter = rows.get(key)
		if delta > 0:
			free = (cint(counter.available) - cint(counter.overbooking_limit)) if counter else 0
			if free < delta and strict:
				raise inventory.InventoryUnavailableError(
					_("{0} has only {1} room(s) free on {2}; the block can't hold {3} more.").format(
						frappe.db.get_value("Room Type", key[0], "room_type_name") or key[0],
						max(free, 0),
						frappe.format(key[1], "Date"),
						delta,
					),
					room_type=key[0],
					night=key[1],
				)
			delta = min(delta, max(free, 0))
			if delta:
				take[key] = delta
		else:
			delta = -min(-delta, cint(counter.block_unpicked) if counter else 0)
			if delta:
				give[key] = -delta
		row.unpicked = cint(row.unpicked) + delta
	if take:
		inventory._apply(take, rows, {"block_unpicked": +1})
	if give:
		inventory._apply(give, rows, {"block_unpicked": -1})


def _totals(doc) -> None:
	doc.allotted_total = sum(cint(row.allotted) for row in doc.days)
	doc.picked_up_total = sum(min(cint(row.picked_up), cint(row.allotted)) for row in doc.days)
	doc.released_total = sum(cint(row.released) for row in doc.days)


def _free(doc, needs: dict) -> dict:
	"""Move up to `needs` ({(room type, night): rooms}) of the block's unpicked rooms back to general
	inventory, so the caller's `inventory.acquire` takes them. Returns what was freed."""
	rows = {(row.room_type, getdate(row.block_date)): row for row in doc.days}
	freed = {}
	for key, count in needs.items():
		row = rows.get(key)
		if row and not row.release_done and cint(row.unpicked) > 0:
			freed[key] = min(count, cint(row.unpicked))
	if freed:
		counters = inventory.lock_rows({key[0] for key in freed}, {key[1] for key in freed})
		inventory._apply(freed, counters, {"block_unpicked": -1})
		for key, count in freed.items():
			rows[key].unpicked = cint(rows[key].unpicked) - count
		_save(doc)
	return freed


# --------------------------------------------------------------------------- pickup


def block_of(booking: str | None) -> str | None:
	return frappe.db.get_value(BOOKING, booking, "group_block") if booking else None


def unpicked_nights(block_name: str, room_type: str, arrival, departure) -> dict:
	"""{night: rooms} the block still holds for `room_type` over the stay."""
	if not block_name:
		return {}
	rows = frappe.get_all(
		DAY,
		filters={
			"parent": block_name,
			"parenttype": BLOCK,
			"room_type": room_type,
			"block_date": ["between", [getdate(arrival), add_days(getdate(departure), -1)]],
			"release_done": 0,
		},
		fields=["block_date", "unpicked"],
	)
	return {getdate(row.block_date): cint(row.unpicked) for row in rows if cint(row.unpicked) > 0}


def check_pickup(block_name: str, prepared: list, override_reason: str | None = None) -> list:
	"""Before a hold: take the block's rooms for the stays, or refuse.

	Locks the block, then frees for each stay one of the block's unpicked rooms on each of its
	nights; `inventory.acquire` then takes them for the stays under the same lock. Nights without a
	room left need `override_reason` from a manager and come from general inventory. Returns, per
	stay, the override reason when the stay was booked beyond the allotment.
	"""
	doc = _lock(block_name)
	if doc.status != DEFINITE:
		frappe.throw(
			_("Group block {0} is {1}. Stays are booked from a Definite block.").format(
				doc.block_name, _(doc.status)
			),
			GroupBlockError,
		)
	rows = {(row.room_type, getdate(row.block_date)): row for row in doc.days}
	left = {key: (0 if row.release_done else cint(row.unpicked)) for key, row in rows.items()}
	needs: dict = defaultdict(int)
	flags = []
	for p in prepared:
		if p.get("day_use"):
			# Day use takes one of the room type's day-use rooms, not the block's (R2-5).
			flags.append(None)
			continue
		short = []
		for night in inventory.nights_between(p.arrival, p.departure):
			key = (p.room_type, night)
			if left.get(key, 0) > 0:
				left[key] -= 1
				needs[key] += 1
			else:
				short.append(night)
		if short and not (override_reason or "").strip():
			raise BlockAllotmentError(
				_(
					"The block {0} has no {1} left on {2}. A Front Desk or Hospitality Manager can book beyond the allotment with a reason."
				).format(
					doc.block_name,
					frappe.db.get_value("Room Type", p.room_type, "room_type_name") or p.room_type,
					", ".join(frappe.format(night, "Date") for night in short),
				)
			)
		if short:
			_require(
				RESERVATION_MANAGER_ROLES,
				_("Only a Front Desk or Hospitality Manager can book beyond a block's allotment."),
			)
		flags.append(override_reason.strip() if short else None)
	_free(doc, dict(needs))
	return flags


def free_for(booking: str | None, room_type: str, arrival, departure) -> None:
	"""Before a block stay takes more nights (an extension, an amendment, a reinstatement), free the
	block's unpicked rooms on those nights so the stay takes them rather than general inventory."""
	block_name = block_of(booking)
	if not block_name:
		return
	doc = _lock(block_name)
	if doc.status != DEFINITE:
		return
	_free(doc, {(room_type, night): 1 for night in inventory.nights_between(arrival, departure)})


def after_change(booking: str | None) -> None:
	"""After a block stay took or gave back nights: recompute the block and its counters."""
	block_name = block_of(booking)
	if block_name:
		_sync(_lock(block_name))


def after_pickup(block_name: str, stays: list[str], flags: list) -> None:
	"""After a hold from the block: flag stays booked beyond it, route their charges to the master
	folio, and recompute the block."""
	for stay, reason in zip(stays, flags, strict=False):
		if reason:
			frappe.db.set_value(STAY, stay, "block_overflow_reason", reason, update_modified=False)
			log_event(STAY, stay, "Booked Beyond Block", reason=reason, data={"block": block_name})
	doc = _lock(block_name)
	_sync(doc)
	_route_to_master(doc, stays)


def book(
	block_name: str,
	stays: list[dict],
	booking: str | None = None,
	override_reason: str | None = None,
) -> dict:
	"""Book stays from the block: into its master booking unless `booking` (another booking of the
	block) is given. Stays without a rate plan take the block's. Returns the booking summary."""
	from frappoint.vuna_hospitality.services import reservations

	block = frappe.db.get_value(BLOCK, block_name, ["name", "property", "rate_plan", "status"], as_dict=True)
	if not block:
		frappe.throw(_("Group Block {0} does not exist.").format(block_name), frappe.DoesNotExistError)
	if booking and block_of(booking) != block.name:
		frappe.throw(_("Hotel Booking {0} isn't part of this block.").format(booking), GroupBlockError)
	booking = booking or master_booking(block.name)
	for stay in stays:
		stay.setdefault("rate_plan", block.rate_plan)
		if not stay.get("rate_plan"):
			stay["rate_plan"] = block.rate_plan
	return reservations.hold(block.property, stays, booking=booking, block_override_reason=override_reason)


def master_booking(block_name: str) -> str:
	"""The block's master booking, created on first use."""
	from frappoint.vuna_hospitality.services import reservations

	doc = _lock(block_name)
	if doc.master_booking:
		return doc.master_booking
	booking = reservations._create_booking(
		doc.property,
		{
			"booking_source": doc.booking_source,
			"booker_customer": doc.customer,
			"sales_partner": doc.sales_partner,
			"market_segment": doc.market_segment,
			"notes": _("Group: {0}").format(doc.block_name),
		},
	)
	frappe.db.set_value(BOOKING, booking.name, "group_block", doc.name)
	doc.master_booking = booking.name
	_save(doc)
	log_event(BLOCK, doc.name, "Master Booking Created", data={"booking": booking.name})
	return booking.name


# --------------------------------------------------------------------------- master folio


def open_master_folio(block_name: str) -> str:
	"""Open the group's master folio, billed to the group's Customer. Returns the folio."""
	from frappoint.vuna_hospitality.services import folio

	_require(BLOCK_ROLES, _("You are not allowed to manage group blocks."))
	booking = master_booking(block_name)
	doc = _lock(block_name)
	if doc.master_folio:
		return doc.master_folio
	if not doc.customer:
		frappe.throw(
			_("Choose the group's account (Customer) before opening its master folio."), GroupBlockError
		)
	folio_doc = folio.create_folio(
		folio.BOOKING,
		booking,
		label=_("Master: {0}").format(doc.block_name),
		payee_customer=doc.customer,
	)
	doc.master_folio = folio_doc.name
	_save(doc)
	log_event(BLOCK, doc.name, "Master Folio Opened", data={"folio": folio_doc.name})
	_apply_master_routing(doc)
	return folio_doc.name


def is_master_folio_for(stay_name: str, folio_name: str) -> bool:
	"""Whether `folio_name` is the master folio of the block the stay was booked from."""
	booking = frappe.db.get_value(STAY, stay_name, "hotel_booking")
	block_name = block_of(booking)
	return bool(block_name) and frappe.db.get_value(BLOCK, block_name, "master_folio") == folio_name


def _apply_master_routing(doc) -> None:
	_route_to_master(doc, _block_stays(doc.name))


def _route_to_master(doc, stays: list[str]) -> None:
	from frappoint.vuna_hospitality.services import routing

	if not doc.master_folio or doc.master_charges in (None, "", "None"):
		return
	for stay in stays:
		if frappe.db.get_value(STAY, stay, "status") not in ACTIVE_STAY_STATUSES:
			continue
		try:
			routing.add_rule(stay, doc.master_folio, doc.master_charges, notes=_("Group master folio"))
		except routing.RoutingConflictError:
			# The stay already sends those charges elsewhere: staff chose that, so it stays.
			log_event(STAY, stay, "Master Folio Routing Skipped", data={"block": doc.name})


def _block_stays(block_name: str) -> list[str]:
	bookings = frappe.get_all(BOOKING, filters={"group_block": block_name}, pluck="name")
	if not bookings:
		return []
	return frappe.get_all(
		STAY,
		filters={"hotel_booking": ["in", bookings], "status": ["in", ACTIVE_STAY_STATUSES]},
		pluck="name",
		order_by="arrival_date asc, creation asc",
	)


# --------------------------------------------------------------------------- cutoff


def due_nights(doc, business_date) -> list:
	"""The block's nights whose unpicked rooms are due back on sale by `business_date`."""
	business_date = getdate(business_date)
	due = []
	for row in doc.days:
		if row.release_done:
			continue
		night = getdate(row.block_date)
		if night < business_date:
			due.append(row)  # the night has passed
		elif doc.release_policy == ROLLING and business_date >= add_days(night, -cint(doc.release_days)):
			due.append(row)
		elif doc.release_policy != ROLLING and business_date >= getdate(doc.cutoff_date):
			due.append(row)
	return due


def _release_nights(doc, rows: list, reason: str | None = None, finish: bool = False) -> dict:
	from frappoint.vuna_hospitality.services.status_commands import transition

	released = 0
	for row in rows:
		released += cint(row.unpicked)
		row.released = cint(row.released) + cint(row.unpicked)
		row.release_done = 1
	_sync(doc)
	if rows:
		log_event(
			BLOCK,
			doc.name,
			"Block Rooms Released",
			reason=reason,
			data={"nights": len(rows), "rooms": released},
		)
	if (finish or all(row.release_done for row in doc.days)) and doc.status in (TENTATIVE, DEFINITE):
		transition(
			doc,
			RELEASED,
			reason=reason or _("Cutoff reached"),
			updates={"released_at": now_datetime()},
			event_type="Block Status Changed",
			ignore_permissions=True,
		)
	return {"nights": len(rows), "rooms": released}


def release_due(block_name: str) -> dict | None:
	"""Release the block's nights that are due by its property's business date, and actualize the
	block when its dates are over. Running it again releases nothing twice. Returns what it
	released, or None."""
	from frappoint.vuna_hospitality.services.status_commands import transition

	doc = _lock(block_name)
	business_date = getdate(frappe.db.get_value("Hotel Property", doc.property, "business_date"))
	result = None
	if doc.status in (TENTATIVE, DEFINITE):
		due = due_nights(doc, business_date)
		if due:
			result = _release_nights(doc, due)
			doc.reload()
	if doc.status in (DEFINITE, RELEASED) and getdate(doc.end_date) <= business_date:
		transition(doc, ACTUALIZED, event_type="Block Status Changed", ignore_permissions=True)
	return result


@hospitality_job
def release_due_blocks() -> int:
	"""Hourly: release the unpicked rooms of every block past its cutoff, and actualize blocks
	whose dates are over, each block in its own transaction. Returns the blocks released."""
	released = 0
	for name in frappe.get_all(
		BLOCK, filters={"status": ["in", (TENTATIVE, DEFINITE, RELEASED)]}, pluck="name"
	):
		try:
			released += bool(inventory.run_with_inventory_retry(lambda name=name: release_due(name)))
			frappe.db.commit()  # nosemgrep
		except Exception:
			frappe.db.rollback()
			frappe.log_error(
				title=f"Group block release failed: {name}", reference_doctype=BLOCK, reference_name=name
			)
	return released


# --------------------------------------------------------------------------- reading


def summary(block_name: str) -> dict:
	"""The block page: terms, the allotment grid with pickup, its stays and the master folio."""
	doc = frappe.get_doc(BLOCK, block_name)
	type_names = dict(
		frappe.get_all(
			"Room Type",
			filters={"name": ["in", list({row.room_type for row in doc.days}) or [""]]},
			fields=["name", "room_type_name"],
			as_list=True,
		)
	)
	grid: dict = {}
	for row in sorted(doc.days, key=lambda r: (r.room_type, getdate(r.block_date))):
		grid.setdefault(
			row.room_type,
			{"room_type": row.room_type, "room_type_name": type_names.get(row.room_type), "nights": []},
		)
		grid[row.room_type]["nights"].append(
			{
				"date": row.block_date,
				"allotted": cint(row.allotted),
				"picked_up": cint(row.picked_up),
				"released": cint(row.released),
				"unpicked": cint(row.unpicked),
				"release_done": bool(row.release_done),
			}
		)
	bookings = frappe.get_all(BOOKING, filters={"group_block": doc.name}, pluck="name")
	stays = (
		frappe.get_all(
			STAY,
			filters={"hotel_booking": ["in", bookings]},
			fields=[
				"name",
				"hotel_booking",
				"lead_guest_name",
				"status",
				"room_type",
				"arrival_date",
				"departure_date",
				"adults",
				"children",
				"total_amount",
				"currency",
				"block_overflow_reason",
			],
			order_by="arrival_date asc, creation asc",
		)
		if bookings
		else []
	)
	for stay in stays:
		stay["room_type_name"] = type_names.get(stay.room_type) or frappe.db.get_value(
			"Room Type", stay.room_type, "room_type_name"
		)
	master = (
		frappe.db.get_value(
			"Guest Folio",
			doc.master_folio,
			["name", "status", "balance", "pending_total", "currency", "payee_name"],
			as_dict=True,
		)
		if doc.master_folio
		else None
	)
	from frappoint.vuna_hospitality.services.status_commands import get_transition_table

	roles = set(frappe.get_roles())
	business_date = frappe.db.get_value("Hotel Property", doc.property, "business_date")
	return {
		"block": {
			field: doc.get(field)
			for field in (
				"name",
				"block_name",
				"property",
				"status",
				"customer",
				"sales_partner",
				"booking_source",
				"market_segment",
				"start_date",
				"end_date",
				"rate_plan",
				"cutoff_date",
				"release_policy",
				"release_days",
				"deducts_inventory",
				"master_booking",
				"master_folio",
				"master_charges",
				"allotted_total",
				"picked_up_total",
				"released_total",
				"notes",
				"released_at",
			)
		},
		"customer_name": frappe.db.get_value("Customer", doc.customer, "customer_name")
		if doc.customer
		else None,
		"rate_plan_name": frappe.db.get_value("Rate Plan", doc.rate_plan, "rate_plan_name"),
		"business_date": business_date,
		"holds_rooms": holds_rooms(doc),
		"pickup_percent": round(100 * doc.picked_up_total / doc.allotted_total, 1)
		if doc.allotted_total
		else 0,
		"grid": list(grid.values()),
		"stays": stays,
		"master_folio": master,
		"actions": {
			"can_edit": doc.status in EDITABLE and bool(roles & set(BLOCK_ROLES)),
			"can_book": doc.status == DEFINITE and bool(roles & set(RESERVATION_ROLES)),
			"can_book_beyond": bool(roles & set(RESERVATION_MANAGER_ROLES)),
			"can_release": doc.status in (TENTATIVE, DEFINITE) and bool(roles & set(BLOCK_MANAGER_ROLES)),
			"can_cancel": doc.status in EDITABLE and bool(roles & set(BLOCK_MANAGER_ROLES)),
			# The negotiation steps from here; releasing and cancelling are their own actions.
			"statuses": [
				status
				for status in (INQUIRY, TENTATIVE, DEFINITE)
				if get_transition_table(BLOCK).allows(doc.status, status)
			]
			if roles & set(BLOCK_ROLES)
			else [],
			"can_open_master_folio": not doc.master_folio
			and doc.status in EDITABLE
			and bool(roles & set(BLOCK_ROLES)),
		},
	}


def master_folio_details(block_name: str) -> dict:
	"""The Folio Workspace for a group's master folio: the same shape as a House Account's."""
	from frappoint.vuna_hospitality.services import folio
	from frappoint.vuna_hospitality.services.money import from_minor, to_minor

	doc = frappe.get_doc(BLOCK, block_name)
	names = frappe.get_all(
		folio.FOLIO,
		filters={"owner_type": folio.BOOKING, "owner_reference": doc.master_booking or ""},
		pluck="name",
		order_by="creation asc",
	)
	folios = [folio.folio_details(name) for name in names]
	currency = frappe.db.get_value("Hotel Property", doc.property, "currency")
	open_folios = [
		entry
		for entry in folios
		if entry["folio"]["status"] in (*folio.POSTABLE_STATUSES, "Settlement Pending")
	]
	return {
		"stay": {
			"name": doc.name,
			"property": doc.property,
			"status": doc.status,
			"lead_guest_name": doc.block_name,
			"currency": currency,
			"default_folio": doc.master_folio,
			"hotel_booking": doc.master_booking,
		},
		"group_block": {"name": doc.name, "block_name": doc.block_name, "master_folio": doc.master_folio},
		"business_date": frappe.db.get_value("Hotel Property", doc.property, "business_date"),
		"folios": folios,
		"pending_nights": [],
		"guests": [],
		"totals": {
			"balance": from_minor(
				sum(to_minor(entry["folio"]["balance"], currency) for entry in open_folios), currency
			),
			"pending": from_minor(
				sum(to_minor(entry["folio"].get("pending_total") or 0, currency) for entry in open_folios),
				currency,
			),
		},
	}


def form_options(property_name: str) -> dict:
	"""Room types, rate plans and booking sources for the new-block form."""
	from frappoint.vuna_hospitality.services.reservations import booking_sources

	return {
		"room_types": frappe.get_all(
			"Room Type",
			filters={"property": property_name},
			fields=["name", "room_type_name", "max_adults", "max_children"],
			order_by="room_type_name asc",
		),
		"rate_plans": frappe.get_all(
			"Rate Plan",
			filters={"property": property_name, "is_active": 1},
			fields=["name", "rate_plan_name"],
			order_by="rate_plan_name asc",
		),
		"booking_sources": booking_sources(),
		"business_date": frappe.db.get_value("Hotel Property", property_name, "business_date"),
		"can_manage": bool(set(frappe.get_roles()) & set(BLOCK_ROLES)),
	}


def list_blocks(property_name: str, status: str | None = None) -> list[dict]:
	filters = {"property": property_name}
	if status:
		filters["status"] = status
	rows = frappe.get_all(
		BLOCK,
		filters=filters,
		fields=[
			"name",
			"block_name",
			"status",
			"start_date",
			"end_date",
			"cutoff_date",
			"customer",
			"allotted_total",
			"picked_up_total",
			"released_total",
		],
		order_by="start_date asc",
		limit_page_length=200,
	)
	for row in rows:
		row["pickup_percent"] = (
			round(100 * row.picked_up_total / row.allotted_total, 1) if row.allotted_total else 0
		)
	return rows


# --------------------------------------------------------------------------- checks


def _check_editable(doc) -> None:
	if doc.status not in EDITABLE:
		frappe.throw(
			_("Block {0} is {1} and can't change.").format(doc.block_name, _(doc.status)), GroupBlockError
		)


def _check_dates(property_name: str, start, end, cutoff) -> None:
	if end <= start:
		frappe.throw(_("The block needs at least one night."), GroupBlockError)
	if cutoff >= end:
		frappe.throw(_("The cutoff date must be before the block ends."), GroupBlockError)


def _check_rate_plan(property_name: str, rate_plan: str) -> None:
	if frappe.db.get_value("Rate Plan", rate_plan, "property") != property_name:
		frappe.throw(_("Choose a rate plan of this property."), GroupBlockError)


def _check_room_type(property_name: str, room_type: str) -> None:
	if not room_type or frappe.db.get_value("Room Type", room_type, "property") != property_name:
		frappe.throw(_("Choose a room type of this property."), GroupBlockError)


def _plain(item: dict) -> dict:
	return {key: str(value) for key, value in item.items()}
