"""Day use, early check-in and late check-out (design §11.6; plan R2-5).

**Day use.** A stay of `stay_type` Day Use has the room for part of one day: it arrives and leaves
on the same date, between explicit times inside the property's day-use window. It is booked on a
Day Use rate plan, takes one of the room type's day-use rooms (`day_use_sold`, bounded by its
`day_use_capacity`) rather than a night, holds its physical room only for those hours (so the
room can be sold for the night too), and is charged its day's rate once: at check-out, or by night
audit.

**Early check-in.** Checking in before the property's check-in time is allowed when the room is
free and ready. Past the property's Early Check-in policy's grace, the policy's fee is posted (a
Front Desk Manager may waive it with a reason).

**Late check-out.** A guest may keep the room past the check-out time on the departure day, if
the next guest's turnover allows: free within the Late Check-out policy's grace, for its fee up to
its latest time, and beyond that not at all (extend the stay by a night, or book day use).

Fees: a fixed amount, one night's rate (First Night: the first night for early check-in, the last
for late check-out), or a percentage of that night (Percentage of Stay). They post with the
property's Policy Fee Charge Code, once per stay.
"""

from datetime import datetime, timedelta

import frappe
from frappe import _
from frappe.utils import cint, get_datetime, get_time, getdate

from frappoint.vuna_hospitality.constants import FOLIO_MANAGER_ROLES
from frappoint.vuna_hospitality.services.event_log import log_event
from frappoint.vuna_hospitality.services.money import from_minor, to_minor

STAY = "Stay Reservation"
RATE_NIGHT = "Stay Rate Night"
DAY_USE = "Day Use"
EARLY_CHECK_IN, LATE_CHECK_OUT = "Early Check-in", "Late Check-out"
POLICY_FIELDS = {EARLY_CHECK_IN: "early_check_in_policy", LATE_CHECK_OUT: "late_check_out_policy"}
FEE_KEYS = {EARLY_CHECK_IN: "early-check-in", LATE_CHECK_OUT: "late-check-out"}
IN_HOUSE = ("In House", "Due Out")


class StayTimeError(frappe.ValidationError):
	pass


def is_day_use(stay) -> bool:
	return (stay.get("stay_type") if isinstance(stay, dict) else getattr(stay, "stay_type", None)) == DAY_USE


# --------------------------------------------------------------------------- day use


def day_use_times(property_name: str, day, start=None, end=None) -> tuple[datetime, datetime]:
	"""The day-use stay's start and end on `day`, inside the property's day-use window. Without
	times, the whole window."""
	window = frappe.db.get_value(
		"Hotel Property", property_name, ["day_use_start", "day_use_end"], as_dict=True
	)
	if not (window and window.day_use_start and window.day_use_end):
		frappe.throw(_("Set the property's day-use window before booking day use."), StayTimeError)
	day = getdate(day)
	opens = datetime.combine(day, get_time(window.day_use_start))
	closes = datetime.combine(day, get_time(window.day_use_end))
	start_at = datetime.combine(day, get_time(start)) if start else opens
	end_at = datetime.combine(day, get_time(end)) if end else closes
	if end_at <= start_at:
		frappe.throw(_("A day-use stay must end after it starts."), StayTimeError)
	if start_at < opens or end_at > closes:
		frappe.throw(
			_("Day use runs between {0} and {1}.").format(
				frappe.format(opens.time(), "Time"), frappe.format(closes.time(), "Time")
			),
			StayTimeError,
		)
	return start_at, end_at


# --------------------------------------------------------------------------- fees


def _policy(property_name: str, kind: str) -> frappe._dict | None:
	name = frappe.db.get_value("Hotel Property", property_name, POLICY_FIELDS[kind])
	if not name:
		return None
	return frappe.db.get_value(
		"Hotel Policy",
		{"name": name, "is_active": 1},
		["name", "policy_name", "fee_type", "fee_value", "grace_minutes", "latest_time"],
		as_dict=True,
	)


def _night_minor(stay, last: bool) -> int:
	"""The rate of the stay's first (or last) night, the base of a First Night or percentage fee."""
	total = frappe.db.get_value(
		RATE_NIGHT,
		{"stay_reservation": stay.name, "posting_state": ["!=", "Cancelled"]},
		"total",
		order_by=f"night_date {'desc' if last else 'asc'}",
	)
	return to_minor(total or 0, stay.currency)


def _fee_minor(stay, policy, last: bool) -> int:
	from frappoint.vuna_hospitality.services.policies import policy_amount

	if not policy or (policy.fee_type or "None") == "None":
		return 0
	return policy_amount(policy.fee_type, policy.fee_value, [_night_minor(stay, last)], stay.currency)


def _local_now(property_name: str) -> datetime:
	from frappoint.vuna_hospitality.services.policies import local_now

	return local_now(property_name)


def _times(property_name: str) -> frappe._dict:
	return frappe.db.get_value(
		"Hotel Property", property_name, ["check_in_time", "check_out_time", "turnover_minutes"], as_dict=True
	)


def early_check_in(stay, at: datetime | None = None) -> frappe._dict:
	"""Whether checking in now is early, and what it costs: {early, minutes, fee, policy, policy_name}."""
	result = frappe._dict(early=False, minutes=0, fee=0, fee_minor=0, policy=None, policy_name=None)
	if is_day_use(stay):
		return result
	at = at or _local_now(stay.property)
	scheduled = datetime.combine(
		getdate(stay.arrival_date), get_time(_times(stay.property).check_in_time or "14:00:00")
	)
	if at >= scheduled:
		return result
	result.early, result.minutes = True, int((scheduled - at).total_seconds() // 60)
	policy = _policy(stay.property, EARLY_CHECK_IN)
	if policy and result.minutes > cint(policy.grace_minutes):
		result.policy, result.policy_name = policy.name, policy.policy_name
		result.fee_minor = _fee_minor(stay, policy, last=False)
		result.fee = from_minor(result.fee_minor, stay.currency)
	return result


def post_fee(
	stay, kind: str, policy: str, policy_name: str, amount_minor: int, waive: bool = False, waive_reason=None
):
	"""Post an early check-in or late check-out fee, once per stay, or record why it was waived."""
	from frappoint.vuna_hospitality.services import folio
	from frappoint.vuna_hospitality.services.routing import destination

	if not amount_minor:
		return None
	amount = from_minor(amount_minor, stay.currency)
	if waive:
		if not set(FOLIO_MANAGER_ROLES) & set(frappe.get_roles()):
			raise frappe.PermissionError(
				_("Only a Front Desk Manager can waive a {0} fee.").format(_(kind).lower())
			)
		waive_reason = (waive_reason or "").strip()
		if not waive_reason:
			frappe.throw(_("Give a reason for waiving the fee."), StayTimeError)
		log_event(
			STAY,
			stay.name,
			"Policy Fee Waived",
			reason=waive_reason,
			data={"event": kind, "policy": policy, "amount": amount},
		)
		return None
	code = frappe.db.get_value("Hotel Property", stay.property, "policy_fee_charge_code")
	if not code:
		frappe.throw(
			_(
				"The {0} policy charges {1}, but the property has no Policy Fee Charge Code to post it with."
			).format(policy_name, amount),
			StayTimeError,
		)
	folio.ensure_default_folio(stay.name)
	result = folio.post(
		destination(stay.name, code),
		code,
		amount,
		posting_key=f"fee:{stay.name}:{policy}:{FEE_KEYS[kind]}",
		tax_inclusive=True,
		description=_("{0} fee: {1}").format(_(kind), policy_name)[:140],
		service_date=folio._business_date(stay.property),
		source_doctype=STAY,
		source_name=stay.name,
		source_line=FEE_KEYS[kind],
	)
	if result["created"]:
		log_event(
			STAY,
			stay.name,
			"Policy Fee Posted",
			data={"event": kind, "policy": policy, "amount": amount, "transaction": result["name"]},
		)
	return {"name": result["name"], "amount": amount}


# --------------------------------------------------------------------------- late check-out


def late_check_out(stay_name: str, until) -> frappe._dict:
	"""What keeping the room until `until` (a time on the departure day, or a datetime) would do:
	{until, status ("not late", "free", "fee" or "refused"), fee, reason, policy}."""
	from frappoint.vuna_hospitality.services import front_desk

	stay = frappe.get_doc(STAY, stay_name)
	if stay.status not in IN_HOUSE:
		frappe.throw(
			_("Stay {0} is {1}; only an in-house guest checks out late.").format(stay.name, _(stay.status)),
			StayTimeError,
		)
	if is_day_use(stay):
		frappe.throw(
			_("A day-use stay ends by the day-use window; book another stay to keep the room."), StayTimeError
		)
	departure = getdate(stay.departure_date)
	until = (
		get_datetime(until)
		if " " in str(until) or "T" in str(until)
		else datetime.combine(departure, get_time(until))
	)
	if until.date() != departure:
		frappe.throw(
			_("A late check-out ends on the departure day. To stay longer, extend the stay by a night."),
			StayTimeError,
		)
	times = _times(stay.property)
	scheduled = datetime.combine(departure, get_time(times.check_out_time or "10:00:00"))
	plan = frappe._dict(
		stay=stay.name,
		until=until,
		scheduled=scheduled,
		status="not late",
		fee=0,
		fee_minor=0,
		reason=None,
		policy=None,
		policy_name=None,
	)
	if until <= scheduled:
		return plan
	policy = _policy(stay.property, LATE_CHECK_OUT)
	grace = timedelta(minutes=cint(policy.grace_minutes)) if policy else timedelta(0)
	assignment = front_desk.current_assignment(stay.room_occupancy)
	if assignment:
		conflict = front_desk.find_conflict(
			assignment.hotel_room,
			assignment.start_datetime,
			until,
			times.turnover_minutes,
			stay.room_occupancy,
		)
		if conflict:
			other = frappe.db.get_value(
				"Room Assignment", conflict, ["stay_reservation", "start_datetime"], as_dict=True
			)
			plan.status = "refused"
			plan.reason = _(
				"Room {0} is needed for stay {1} from {2}. Move one of the stays to keep it longer."
			).format(
				assignment.room_number,
				other.stay_reservation,
				frappe.format(other.start_datetime, "Datetime"),
			)
			return plan
	if until <= scheduled + grace:
		plan.status = "free"
		return plan
	if not policy:
		plan.status = "refused"
		plan.reason = _("The property sells no late check-outs. Extend the stay by a night, or book day use.")
		return plan
	if policy.latest_time and until.time() > get_time(policy.latest_time):
		plan.status = "refused"
		plan.reason = _(
			"A late check-out runs to {0} at the latest. Extend the stay by a night, or book day use."
		).format(frappe.format(get_time(policy.latest_time), "Time"))
		return plan
	plan.status = "fee"
	plan.policy, plan.policy_name = policy.name, policy.policy_name
	plan.fee_minor = _fee_minor(stay, policy, last=True)
	plan.fee = from_minor(plan.fee_minor, stay.currency)
	return plan


def set_late_check_out(stay_name: str, until, waive: bool = False, waive_reason: str | None = None) -> dict:
	"""Keep the room for the guest until `until` on the departure day: the room's booked time moves
	under the room lock, and the late check-out fee posts (or is waived by a manager)."""
	from frappoint.vuna_hospitality.services import front_desk
	from frappoint.vuna_hospitality.services.reservations import _lock_row, _lock_stay

	stay = _lock_stay(stay_name)
	assignment = front_desk.current_assignment(stay.room_occupancy)
	if assignment:
		_lock_row(front_desk.HOTEL_ROOM, assignment.hotel_room)
	plan = late_check_out(stay_name, until)
	if plan.status == "refused":
		frappe.throw(plan.reason, StayTimeError)
	if plan.status == "not late":
		frappe.throw(
			_("{0} is not after the check-out time.").format(frappe.format(plan.until, "Datetime")),
			StayTimeError,
		)
	fee = None
	if plan.status == "fee":
		fee = post_fee(
			stay, LATE_CHECK_OUT, plan.policy, plan.policy_name, plan.fee_minor, waive, waive_reason
		)
	if assignment:
		frappe.db.set_value("Room Assignment", assignment.name, "end_datetime", plan.until)
	frappe.db.set_value(STAY, stay.name, "late_check_out_until", plan.until)
	log_event(
		STAY,
		stay.name,
		"Late Check-out Agreed",
		reason=waive_reason if waive else None,
		data={
			"until": str(plan.until),
			"fee": fee["amount"] if fee else 0,
			"waived": bool(waive and plan.fee_minor),
		},
	)
	return {"stay": stay.name, "until": plan.until, "status": plan.status, "fee": fee}
