"""Lost and found (design §14.5; plan R2-6).

A found item is logged with where it was found, where it is stored and its value class, and keeps
a **chain of custody**: every move, claim, hand-back and disposal is a row with who did it.

- **High value** (cash, jewellery and watches are always high value; staff mark others): every move
  after logging and the hand-back need a supervisor, who is recorded as confirming it.
- **Claimed**: the owner has come forward and shown it is theirs (the verification is required).
  A claim that falls through puts the item back in store.
- **Returned or Shipped**: only a claimed item goes back, handed over or sent by courier with its
  tracking.
- **Disposed or Donated**: only once the retention period has passed (the property's "Keep Lost
  Property For", from the business date the item was logged), and only with a supervisor's
  approval. The list shows which items are due.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, getdate, now_datetime

from frappoint.vuna_hospitality.constants import (
	LOST_AND_FOUND_ROLES,
	LOST_AND_FOUND_SUPERVISOR_ROLES,
)
from frappoint.vuna_hospitality.services.event_log import log_event

ITEM = "Lost and Found Item"
STAY = "Stay Reservation"
SERVICE_FLAG = "from_lost_and_found_service"
STORED, CLAIMED, RETURNED, SHIPPED, DISPOSED, DONATED = (
	"Stored",
	"Claimed",
	"Returned",
	"Shipped",
	"Disposed",
	"Donated",
)
ORDINARY, HIGH_VALUE = "Ordinary", "High Value"
CATEGORIES = (
	"Electronics",
	"Jewellery and Watches",
	"Clothing",
	"Bags and Luggage",
	"Documents and Cards",
	"Cash",
	"Keys",
	"Toiletries",
	"Other",
)
# Always high value, whatever staff choose.
HIGH_VALUE_CATEGORIES = ("Cash", "Jewellery and Watches")
DEFAULT_RETENTION_DAYS = 90


class LostAndFoundError(frappe.ValidationError):
	pass


def _require(roles, message: str) -> None:
	if not set(roles) & set(frappe.get_roles()):
		raise frappe.PermissionError(message)


def is_supervisor() -> bool:
	return bool(set(LOST_AND_FOUND_SUPERVISOR_ROLES) & set(frappe.get_roles()))


def _lock(name: str):
	from frappoint.vuna_hospitality.services.reservations import _lock_row

	_require(LOST_AND_FOUND_ROLES, _("You are not allowed to handle lost property."))
	_lock_row(ITEM, name)
	return frappe.get_doc(ITEM, name)


def _custody(doc, action: str, to_location=None, notes=None, confirmed_by=None) -> None:
	doc.append(
		"custody",
		{
			"moved_at": now_datetime(),
			"action": action,
			"from_location": doc.storage_location if doc.custody else None,
			"to_location": to_location,
			"moved_by": frappe.session.user,
			"confirmed_by": confirmed_by,
			"notes": (notes or "").strip() or None,
		},
	)


def _needs_supervisor(doc, what: str) -> str | None:
	"""A high-value item's custody changes need a supervisor. Returns who confirmed it."""
	if doc.value_class != HIGH_VALUE:
		return None
	if not is_supervisor():
		raise frappe.PermissionError(
			_("{0} is high value: a supervisor must {1}.").format(doc.description, what)
		)
	return frappe.session.user


def _save(doc) -> None:
	doc.flags[SERVICE_FLAG] = True
	doc.save(ignore_permissions=True)


def log_item(
	property_name: str,
	description: str,
	storage_location: str,
	*,
	category: str | None = None,
	value_class: str | None = None,
	found_at=None,
	found_location: str | None = None,
	room: str | None = None,
	found_by_name: str | None = None,
	stay: str | None = None,
	photo: str | None = None,
	notes: str | None = None,
) -> str:
	"""Log a found item. Returns it (Stored)."""
	_require(LOST_AND_FOUND_ROLES, _("You are not allowed to log lost property."))
	description = (description or "").strip()
	storage_location = (storage_location or "").strip()
	if not description:
		frappe.throw(_("Describe the item, so its owner can recognise it."), LostAndFoundError)
	if not storage_location:
		frappe.throw(_("Say where the item is stored."), LostAndFoundError)
	if category and category not in CATEGORIES:
		frappe.throw(_("Choose a category: {0}.").format(", ".join(CATEGORIES)), LostAndFoundError)
	value_class = HIGH_VALUE if category in HIGH_VALUE_CATEGORIES else (value_class or ORDINARY)
	if value_class not in (ORDINARY, HIGH_VALUE):
		frappe.throw(_("Value is Ordinary or High Value."), LostAndFoundError)
	prop = frappe.db.get_value(
		"Hotel Property",
		property_name,
		["name", "business_date", "lost_and_found_retention_days"],
		as_dict=True,
	)
	if not prop:
		frappe.throw(_("Hotel Property {0} does not exist.").format(property_name), frappe.DoesNotExistError)
	if room and frappe.db.get_value("Hotel Room", room, "property") != prop.name:
		frappe.throw(_("Room {0} is in another property.").format(room), LostAndFoundError)
	owner = _owner_of(stay, prop.name) if stay else {}
	retention = cint(prop.lost_and_found_retention_days) or DEFAULT_RETENTION_DAYS
	doc = frappe.get_doc(
		{
			"doctype": ITEM,
			"property": prop.name,
			"description": description[:140],
			"category": category or "Other",
			"value_class": value_class,
			"photo": photo or None,
			"status": STORED,
			"storage_location": storage_location,
			"retain_until": add_days(prop.business_date, retention),
			"found_at": found_at or now_datetime(),
			"found_location": (found_location or "").strip() or None,
			"room": room or owner.get("room"),
			"found_by_name": (found_by_name or "").strip() or None,
			"logged_by": frappe.session.user,
			**owner,
		}
	)
	_custody(doc, _("Found and stored"), storage_location, notes)
	doc.flags[SERVICE_FLAG] = True
	doc.insert(ignore_permissions=True)
	log_event(ITEM, doc.name, "Lost Property Logged", to_status=STORED, data={"value": value_class})
	return doc.name


def _owner_of(stay_name: str, property_name: str) -> dict:
	"""The stay a found item was left by: its lead guest, and its room."""
	stay = frappe.db.get_value(
		STAY, stay_name, ["name", "property", "lead_guest", "lead_guest_name"], as_dict=True
	)
	if not stay or stay.property != property_name:
		frappe.throw(_("Stay {0} is not at this property.").format(stay_name), LostAndFoundError)
	room = frappe.db.get_value(
		"Room Assignment",
		{"stay_reservation": stay.name, "status": ["in", ("Assigned", "Occupied", "Released")]},
		"hotel_room",
		order_by="creation desc",
	)
	return {
		"stay_reservation": stay.name,
		"guest_profile": stay.lead_guest,
		"guest_name": stay.lead_guest_name,
		"room": room,
	}


def move(item: str, to_location: str, notes: str | None = None) -> None:
	"""Move a stored item to another place: a high-value item only with a supervisor."""
	doc = _lock(item)
	if doc.status not in (STORED, CLAIMED):
		frappe.throw(_("{0} is {1}.").format(doc.description, _(doc.status)), LostAndFoundError)
	to_location = (to_location or "").strip()
	if not to_location or to_location == doc.storage_location:
		frappe.throw(_("Say where the item is moved to."), LostAndFoundError)
	confirmed = _needs_supervisor(doc, _("confirm the move"))
	_custody(doc, _("Moved"), to_location, notes, confirmed)
	doc.storage_location = to_location
	_save(doc)


def claim(
	item: str,
	claimed_by: str,
	verification: str,
	*,
	contact: str | None = None,
	stay: str | None = None,
) -> None:
	"""The owner came forward and showed it is theirs."""
	from frappoint.vuna_hospitality.services.status_commands import transition

	doc = _lock(item)
	if doc.status != STORED:
		frappe.throw(_("{0} is {1}.").format(doc.description, _(doc.status)), LostAndFoundError)
	claimed_by, verification = (claimed_by or "").strip(), (verification or "").strip()
	if not claimed_by:
		frappe.throw(_("Who is claiming the item?"), LostAndFoundError)
	if not verification:
		frappe.throw(_("Record how the owner proved the item is theirs."), LostAndFoundError)
	updates = {
		"claimed_by": claimed_by,
		"verification": verification,
		"claimant_contact": (contact or "").strip() or None,
	}
	if stay:
		updates.update(_owner_of(stay, doc.property))
		updates.pop("room", None)
	_custody(doc, _("Claimed by {0}").format(claimed_by), doc.storage_location)
	transition(doc, CLAIMED, updates=updates, event_type="Lost Property Claimed", ignore_permissions=True)


def release_claim(item: str, reason: str) -> None:
	"""The claim fell through: the item is back in store, waiting for its owner."""
	from frappoint.vuna_hospitality.services.status_commands import transition

	doc = _lock(item)
	if doc.status != CLAIMED:
		frappe.throw(_("{0} is {1}.").format(doc.description, _(doc.status)), LostAndFoundError)
	reason = (reason or "").strip()
	if not reason:
		frappe.throw(_("Give the reason the claim fell through."), LostAndFoundError)
	_custody(doc, _("Claim withdrawn"), doc.storage_location, reason)
	transition(
		doc,
		STORED,
		reason=reason,
		updates={"claimed_by": None, "verification": None, "claimant_contact": None},
		event_type="Lost Property Claim Withdrawn",
		ignore_permissions=True,
	)


def hand_back(
	item: str,
	method: str,
	handed_to: str | None = None,
	*,
	shipping_reference: str | None = None,
	notes: str | None = None,
) -> None:
	"""A claimed item goes back to its owner: handed over (Returned) or sent (Shipped)."""
	from frappoint.vuna_hospitality.services.status_commands import transition

	doc = _lock(item)
	if method not in (RETURNED, SHIPPED):
		frappe.throw(_("An item is Returned or Shipped."), LostAndFoundError)
	if doc.status != CLAIMED:
		frappe.throw(
			_("Record the owner's claim on {0} before it goes back.").format(doc.description),
			LostAndFoundError,
		)
	handed_to = (handed_to or "").strip() or doc.claimed_by
	shipping_reference = (shipping_reference or "").strip()
	if method == SHIPPED and not shipping_reference:
		frappe.throw(_("Give the courier and tracking number."), LostAndFoundError)
	approved = _needs_supervisor(doc, _("approve its return"))
	_custody(
		doc,
		_("Shipped to {0}").format(handed_to) if method == SHIPPED else _("Handed to {0}").format(handed_to),
		None,
		notes,
		approved,
	)
	transition(
		doc,
		method,
		updates={
			"returned_to": handed_to,
			"shipping_reference": shipping_reference or None,
			"closed_at": now_datetime(),
			"closed_by": frappe.session.user,
			"approved_by": approved,
			"closing_notes": (notes or "").strip() or None,
		},
		event_type=f"Lost Property {method}",
		ignore_permissions=True,
	)


def dispose(item: str, outcome: str, notes: str) -> None:
	"""An unclaimed item past its retention period is disposed of or donated, with a supervisor's
	approval."""
	from frappoint.vuna_hospitality.services.status_commands import transition

	doc = _lock(item)
	if outcome not in (DISPOSED, DONATED):
		frappe.throw(_("An unclaimed item is Disposed or Donated."), LostAndFoundError)
	if doc.status != STORED:
		frappe.throw(_("{0} is {1}.").format(doc.description, _(doc.status)), LostAndFoundError)
	_require(LOST_AND_FOUND_SUPERVISOR_ROLES, _("Only a supervisor can approve disposing of lost property."))
	notes = (notes or "").strip()
	if not notes:
		frappe.throw(_("Say how the item was disposed of, or who received it."), LostAndFoundError)
	business_date = getdate(frappe.db.get_value("Hotel Property", doc.property, "business_date"))
	if doc.retain_until and business_date <= getdate(doc.retain_until):
		frappe.throw(
			_("{0} is kept until {1}.").format(doc.description, frappe.format(doc.retain_until, "Date")),
			LostAndFoundError,
		)
	_custody(doc, _(outcome), None, notes, frappe.session.user)
	transition(
		doc,
		outcome,
		updates={
			"closed_at": now_datetime(),
			"closed_by": frappe.session.user,
			"approved_by": frappe.session.user,
			"closing_notes": notes,
		},
		event_type=f"Lost Property {outcome}",
		ignore_permissions=True,
	)


# --------------------------------------------------------------------------- reading

ITEM_FIELDS = [
	"name",
	"description",
	"category",
	"value_class",
	"status",
	"storage_location",
	"retain_until",
	"found_at",
	"found_location",
	"room",
	"found_by_name",
	"stay_reservation",
	"guest_name",
	"claimed_by",
	"verification",
	"claimant_contact",
	"returned_to",
	"shipping_reference",
	"closed_at",
	"closing_notes",
	"photo",
]


def list_items(property_name: str, status: str | None = None, text: str | None = None) -> dict:
	"""The property's lost property, newest first, with which items are due for disposal."""
	filters = {"property": property_name}
	if status == "Due":
		filters["status"] = STORED
	elif status == "Open":
		filters["status"] = ["in", (STORED, CLAIMED)]
	elif status:
		filters["status"] = status
	or_filters = None
	text = (text or "").strip()
	if text:
		like = f"%{text}%"
		or_filters = {
			"description": ["like", like],
			"guest_name": ["like", like],
			"claimed_by": ["like", like],
		}
	items = frappe.get_all(
		ITEM,
		filters=filters,
		or_filters=or_filters,
		fields=ITEM_FIELDS,
		order_by="found_at desc",
		limit_page_length=300,
	)
	business_date = getdate(frappe.db.get_value("Hotel Property", property_name, "business_date"))
	for row in items:
		row["due"] = (
			row.status == STORED and bool(row.retain_until) and business_date > getdate(row.retain_until)
		)
	if status == "Due":
		items = [row for row in items if row["due"]]
	return {
		"items": items,
		"categories": list(CATEGORIES),
		"high_value_categories": list(HIGH_VALUE_CATEGORIES),
		"business_date": business_date,
		"can_log": bool(set(LOST_AND_FOUND_ROLES) & set(frappe.get_roles())),
		"can_supervise": is_supervisor(),
	}


def item_custody(item: str) -> list[dict]:
	return frappe.get_all(
		"Lost and Found Custody",
		filters={"parenttype": ITEM, "parent": item},
		fields=["moved_at", "action", "from_location", "to_location", "moved_by", "confirmed_by", "notes"],
		order_by="idx asc",
	)
