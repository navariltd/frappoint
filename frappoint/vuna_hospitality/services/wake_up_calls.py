"""Wake-up calls (design §14.4; plan R2-6).

A call belongs to a stay and one of its guests, at a time in the hotel's local time. It is
**Once**, or **Daily until departure**: when a daily call is answered or given up, the next
morning's call is scheduled at the same time, up to the departure date.

The desk works a list: the calls due, oldest first. Each attempt is recorded. An answered call is
Completed; an unanswered one stays Scheduled for another try until `MAX_ATTEMPTS`, then it is No
Answer, which the list shows so someone goes to the room. Telephony automation is a later
integration; nothing here places a call.

A stay that ends (checked out, cancelled, no-show) cancels its scheduled calls.
"""

import frappe
from frappe import _
from frappe.utils import add_days, get_datetime, getdate, now_datetime

from frappoint.vuna_hospitality.constants import WAKE_UP_ROLES
from frappoint.vuna_hospitality.services.event_log import log_event
from frappoint.vuna_hospitality.services.feature_flag import hospitality_job

CALL = "Wake-up Call"
STAY = "Stay Reservation"
STAY_GUEST = "Stay Guest"
SERVICE_FLAG = "from_wake_up_call_service"
SCHEDULED, COMPLETED, NO_ANSWER, CANCELLED = "Scheduled", "Completed", "No Answer", "Cancelled"
ONCE, DAILY = "Once", "Daily until departure"
MAX_ATTEMPTS = 3
# Stays that take wake-up calls: booked ones (a call set before arrival) and in-house ones.
CALLABLE_STATUSES = ("Confirmed", "Due In", "In House", "Due Out")
ENDED_STATUSES = ("Checked Out", "Cancelled", "No Show", "Expired")


class WakeUpCallError(frappe.ValidationError):
	pass


def _require() -> None:
	if not set(WAKE_UP_ROLES) & set(frappe.get_roles()):
		raise frappe.PermissionError(_("You are not allowed to manage wake-up calls."))


def _lock(name: str):
	from frappoint.vuna_hospitality.services.reservations import _lock_row

	_lock_row(CALL, name)
	return frappe.get_doc(CALL, name)


def schedule(
	stay_name: str,
	call_at,
	recurrence: str = ONCE,
	stay_guest: str | None = None,
	notes: str | None = None,
	previous_call: str | None = None,
) -> str:
	"""Book a wake-up call for a guest of the stay. Returns the call."""
	from frappoint.vuna_hospitality.services.folio import _room_snapshot
	from frappoint.vuna_hospitality.services.policies import local_now

	_require()
	stay = frappe.db.get_value(
		STAY, stay_name, ["name", "property", "status", "arrival_date", "departure_date"], as_dict=True
	)
	if not stay:
		frappe.throw(_("Stay Reservation {0} does not exist.").format(stay_name), frappe.DoesNotExistError)
	if stay.status not in CALLABLE_STATUSES:
		frappe.throw(
			_("Stay {0} is {1}: it takes no wake-up calls.").format(stay.name, _(stay.status)),
			WakeUpCallError,
		)
	if recurrence not in (ONCE, DAILY):
		frappe.throw(_("A wake-up call is Once or Daily until departure."), WakeUpCallError)
	if not call_at:
		frappe.throw(_("Give the time of the call."), WakeUpCallError)
	call_at = get_datetime(call_at)
	if not previous_call and call_at <= local_now(stay.property):
		frappe.throw(_("The call time has passed. Choose a later time."), WakeUpCallError)
	if getdate(call_at) < getdate(stay.arrival_date) or getdate(call_at) > getdate(stay.departure_date):
		frappe.throw(
			_("The call must be between arrival on {0} and departure on {1}.").format(
				frappe.format(stay.arrival_date, "Date"), frappe.format(stay.departure_date, "Date")
			),
			WakeUpCallError,
		)
	guests = frappe.get_all(
		STAY_GUEST,
		filters={"stay_reservation": stay.name, "status": ["in", ("Expected", "Registered", "Checked In")]},
		fields=["name", "guest_name", "role"],
	)
	guest = next(
		(row for row in guests if row.name == stay_guest)
		if stay_guest
		else (row for row in guests if row.role == "Primary"),
		None,
	)
	if not guest:
		frappe.throw(_("Choose a guest of this stay for the call."), WakeUpCallError)
	if frappe.db.exists(
		CALL,
		{"stay_reservation": stay.name, "stay_guest": guest.name, "call_at": call_at, "status": SCHEDULED},
	):
		frappe.throw(_("{0} already has a call at that time.").format(guest.guest_name), WakeUpCallError)

	doc = frappe.get_doc(
		{
			"doctype": CALL,
			"property": stay.property,
			"stay_reservation": stay.name,
			"room_number": _room_snapshot(stay.name).room_number,
			"stay_guest": guest.name,
			"guest_name": guest.guest_name,
			"call_at": call_at,
			"recurrence": recurrence,
			"status": SCHEDULED,
			"attempts": 0,
			"previous_call": previous_call,
			"notes": (notes or "").strip() or None,
		}
	)
	doc.flags[SERVICE_FLAG] = True
	doc.insert(ignore_permissions=True)
	if not previous_call:
		log_event(
			STAY,
			stay.name,
			"Wake-up Call Scheduled",
			data={"call": doc.name, "at": str(call_at), "recurrence": recurrence},
		)
	return doc.name


def record(call_name: str, answered: bool, notes: str | None = None) -> dict:
	"""Record one attempt. Returns {"call", "status", "attempts", "next_call"}."""
	from frappoint.vuna_hospitality.services.status_commands import transition

	_require()
	doc = _lock(call_name)
	if doc.status != SCHEDULED:
		frappe.throw(_("Call {0} is {1}.").format(doc.name, _(doc.status)), WakeUpCallError)
	attempts = (doc.attempts or 0) + 1
	notes = (notes or "").strip()
	if notes:
		doc.notes = "\n".join(part for part in (doc.notes, notes) if part)
	if not answered and attempts < MAX_ATTEMPTS:
		doc.attempts = attempts
		doc.flags[SERVICE_FLAG] = True
		doc.save(ignore_permissions=True)
		return {"call": doc.name, "status": doc.status, "attempts": attempts, "next_call": None}

	status = COMPLETED if answered else NO_ANSWER
	transition(
		doc,
		status,
		updates={
			"attempts": attempts,
			"notes": doc.notes,
			"performed_at": now_datetime(),
			"performed_by": frappe.session.user,
		},
		event_type="Wake-up Call " + ("Answered" if answered else "Not Answered"),
		ignore_permissions=True,
	)
	next_call = _schedule_next(doc)
	return {"call": doc.name, "status": status, "attempts": attempts, "next_call": next_call}


def _schedule_next(doc) -> str | None:
	"""A daily call books the next morning's, until the departure date."""
	if doc.recurrence != DAILY:
		return None
	stay = frappe.db.get_value(STAY, doc.stay_reservation, ["status", "departure_date"], as_dict=True)
	next_at = add_days(get_datetime(doc.call_at), 1)
	if stay.status not in CALLABLE_STATUSES or getdate(next_at) > getdate(stay.departure_date):
		return None
	if frappe.db.get_value(STAY_GUEST, doc.stay_guest, "status") not in (
		"Expected",
		"Registered",
		"Checked In",
	):
		return None
	name = schedule(
		doc.stay_reservation,
		next_at,
		DAILY,
		stay_guest=doc.stay_guest,
		notes=doc.notes,
		previous_call=doc.name,
	)
	frappe.db.set_value(CALL, doc.name, "next_call", name, update_modified=False)
	return name


def cancel(call_name: str, reason: str) -> None:
	"""Cancel a scheduled call; a daily one stops repeating."""
	from frappoint.vuna_hospitality.services.status_commands import transition

	_require()
	reason = (reason or "").strip()
	if not reason:
		frappe.throw(_("Give the reason for cancelling the call."), WakeUpCallError)
	doc = _lock(call_name)
	if doc.status == CANCELLED:
		return
	if doc.status != SCHEDULED:
		frappe.throw(_("Call {0} is {1}.").format(doc.name, _(doc.status)), WakeUpCallError)
	transition(
		doc,
		CANCELLED,
		reason=reason,
		updates={"cancellation_reason": reason},
		event_type="Wake-up Call Cancelled",
		ignore_permissions=True,
	)


@hospitality_job
def on_stay_update(doc, method=None) -> None:
	"""A stay that ends cancels its scheduled calls (doc event on Stay Reservation)."""
	if doc.status not in ENDED_STATUSES or not doc.has_value_changed("status"):
		return
	from frappoint.vuna_hospitality.services.status_commands import transition

	for name in frappe.get_all(
		CALL, filters={"stay_reservation": doc.name, "status": SCHEDULED}, pluck="name"
	):
		call = frappe.get_doc(CALL, name)
		reason = _("The stay is {0}.").format(_(doc.status))
		transition(
			call,
			CANCELLED,
			reason=reason,
			updates={"cancellation_reason": reason},
			event_type="Wake-up Call Cancelled",
			ignore_permissions=True,
		)


# --------------------------------------------------------------------------- reading

CALL_FIELDS = [
	"name",
	"stay_reservation",
	"room_number",
	"stay_guest",
	"guest_name",
	"call_at",
	"recurrence",
	"status",
	"attempts",
	"performed_at",
	"performed_by",
	"notes",
	"cancellation_reason",
]


def list_calls(property_name: str, on_date=None) -> dict:
	"""The work list: every scheduled call (the due ones first), and the day's finished ones."""
	from frappoint.vuna_hospitality.services.policies import local_now

	now = local_now(property_name)
	day = getdate(on_date or now)
	scheduled = frappe.get_all(
		CALL,
		filters={"property": property_name, "status": SCHEDULED},
		fields=CALL_FIELDS,
		order_by="call_at asc",
		limit_page_length=500,
	)
	finished = frappe.get_all(
		CALL,
		filters={
			"property": property_name,
			"status": ["!=", SCHEDULED],
			"call_at": ["between", [f"{day} 00:00:00", f"{day} 23:59:59"]],
		},
		fields=CALL_FIELDS,
		order_by="call_at desc",
		limit_page_length=500,
	)
	for call in scheduled:
		call["due"] = get_datetime(call.call_at) <= now
	return {
		"now": now,
		"scheduled": scheduled,
		"finished": finished,
		"max_attempts": MAX_ATTEMPTS,
		"can_manage": bool(set(WAKE_UP_ROLES) & set(frappe.get_roles())),
	}
