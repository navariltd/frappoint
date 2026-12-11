"""Guest Service Orders: minibar, laundry, transport, room service and amenities (design §18;
plan R2-4).

An order belongs to a stay. Each line is an ERPNext Item with its quantity, rate and the guest who
consumed it (shared orders are split per guest), and is Chargeable, Complimentary or House Use.
Complimentary and house-use lines need a Front Desk or Hospitality Manager and a reason.

**Fulfilling** an order is the posting milestone (design §18.3):

- each chargeable line posts to the folio routing picks for its consumer (posting key
  `gso:<order>:<line>`, so a retry never posts twice), and a package allowance that covers the item
  offsets it;
- stock items are issued from the order's warehouse with one ERPNext Stock Entry (Material
  Issue), whatever the billing; moving a charge between folios later never moves stock again.

**Cancelling** an open order changes nothing else. Cancelling a fulfilled one (a manager's action)
reverses its folio lines (refused once invoiced: issue a credit note instead) and cancels its
Stock Entry.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, now_datetime

from frappoint.vuna_hospitality.constants import FOLIO_MANAGER_ROLES, FOLIO_POSTING_ROLES
from frappoint.vuna_hospitality.services.event_log import log_event
from frappoint.vuna_hospitality.services.money import from_minor, to_minor

ORDER = "Guest Service Order"
STAY = "Stay Reservation"
STAY_GUEST = "Stay Guest"
SERVICE_FLAG = "from_service_order_service"
OPEN, FULFILLED, CANCELLED = "Open", "Fulfilled", "Cancelled"
CHARGEABLE, COMPLIMENTARY, HOUSE_USE = "Chargeable", "Complimentary", "House Use"
ORDER_TYPES = ("Minibar", "Laundry", "Transport", "Room Service", "Amenities", "Other")
ORDERING_STATUSES = ("Confirmed", "Due In", "In House", "Due Out")
ACTIVE_GUEST_STATUSES = ("Expected", "Registered", "Checked In")
# Who takes and fulfils orders: the desk, guest services and housekeeping (minibar, laundry).
ORDER_ROLES = (
	*FOLIO_POSTING_ROLES,
	"Guest Services Agent",
	"Housekeeping Supervisor",
	"Housekeeping Attendant",
)


class ServiceOrderError(frappe.ValidationError):
	pass


def _require(roles, message: str) -> None:
	if not set(roles) & set(frappe.get_roles()):
		raise frappe.PermissionError(message)


def _lock(name: str):
	from frappoint.vuna_hospitality.services.reservations import _lock_row

	_lock_row(ORDER, name)
	return frappe.get_doc(ORDER, name)


def create_order(
	stay_name: str,
	lines: list[dict],
	order_type: str,
	requested_by: str | None = None,
	warehouse: str | None = None,
	external_reference: str | None = None,
	notes: str | None = None,
	authorization_reason: str | None = None,
	department: str | None = None,
) -> str:
	"""Take a guest's order. Returns the order (Open)."""
	from frappoint.vuna_hospitality.services import folio
	from frappoint.vuna_hospitality.services.folio import _room_snapshot

	_require(ORDER_ROLES, _("You are not allowed to take service orders."))
	stay = frappe.db.get_value(
		STAY, stay_name, ["name", "property", "status", "currency", "lead_guest_name"], as_dict=True
	)
	if not stay:
		frappe.throw(_("Stay Reservation {0} does not exist.").format(stay_name), frappe.DoesNotExistError)
	if stay.status not in ORDERING_STATUSES:
		frappe.throw(
			_("Stay {0} is {1} and takes no orders.").format(stay.name, _(stay.status)), ServiceOrderError
		)
	if order_type not in ORDER_TYPES:
		frappe.throw(_("Choose the service: {0}.").format(", ".join(ORDER_TYPES)), ServiceOrderError)
	if not lines:
		frappe.throw(_("Add at least one item."), ServiceOrderError)
	guests = {
		row.name: row
		for row in frappe.get_all(
			STAY_GUEST,
			filters={"stay_reservation": stay.name, "status": ["in", ACTIVE_GUEST_STATUSES]},
			fields=["name", "guest_name", "role"],
		)
	}
	primary = next((name for name, row in guests.items() if row.role == "Primary"), None)
	requested_by = requested_by or primary
	if requested_by not in guests:
		frappe.throw(_("Choose a guest of this stay who ordered."), ServiceOrderError)

	free_lines = False
	rows = []
	for line in lines:
		item = line.get("item")
		item_row = frappe.db.get_value("Item", item, ["item_name", "is_stock_item", "disabled"], as_dict=True)
		if not item_row or item_row.disabled:
			frappe.throw(_("Item {0} isn't available.").format(item), ServiceOrderError)
		qty = flt(line.get("qty") or 1)
		if qty <= 0:
			frappe.throw(
				_("The quantity of {0} must be more than zero.").format(item_row.item_name), ServiceOrderError
			)
		billing = line.get("billing") or CHARGEABLE
		if billing not in (CHARGEABLE, COMPLIMENTARY, HOUSE_USE):
			frappe.throw(_("Billing is Chargeable, Complimentary or House Use."), ServiceOrderError)
		free_lines = free_lines or billing != CHARGEABLE
		consumer = line.get("consumer") or requested_by
		if consumer not in guests:
			frappe.throw(
				_("{0} is for a guest of another stay.").format(item_row.item_name), ServiceOrderError
			)
		rate = line.get("rate")
		rate = flt(rate) if rate not in (None, "") else folio.get_item_rate(item, stay.property)
		if billing == CHARGEABLE:
			code = folio.resolve_charge_code(item)
			if code.accounting_mode != "Deferred to Folio Invoice":
				frappe.throw(
					_("{0} is accounted outside the folio and can't be charged on an order.").format(
						item_row.item_name
					),
					ServiceOrderError,
				)
		amount = from_minor(to_minor(rate * qty, stay.currency), stay.currency)
		rows.append(
			{
				"item": item,
				"description": (line.get("description") or item_row.item_name)[:140],
				"qty": qty,
				"rate": rate,
				"amount": amount,
				"consumer": consumer,
				"billing": billing,
				"currency": stay.currency,
			}
		)
		if item_row.is_stock_item and not warehouse:
			frappe.throw(
				_("{0} is a stock item. Choose the warehouse it is issued from.").format(item_row.item_name),
				ServiceOrderError,
			)
	reason = (authorization_reason or "").strip()
	if free_lines:
		_require(FOLIO_MANAGER_ROLES, _("Only a Front Desk or Hospitality Manager can give items free."))
		if not reason:
			frappe.throw(_("Give the reason for the complimentary or house-use items."), ServiceOrderError)

	doc = frappe.get_doc(
		{
			"doctype": ORDER,
			"property": stay.property,
			"stay_reservation": stay.name,
			"room_number": _room_snapshot(stay.name).room_number,
			"requested_by": requested_by,
			"guest_name": guests[requested_by].guest_name,
			"order_type": order_type,
			"status": OPEN,
			"department": department,
			"external_reference": (external_reference or "").strip() or None,
			"warehouse": warehouse,
			"currency": stay.currency,
			"lines": rows,
			"total": sum(flt(row["amount"]) for row in rows if row["billing"] == CHARGEABLE),
			"ordered_at": now_datetime(),
			"business_date": frappe.db.get_value("Hotel Property", stay.property, "business_date"),
			"authorized_by": frappe.session.user if free_lines else None,
			"authorization_reason": reason or None,
			"notes": (notes or "").strip() or None,
		}
	)
	doc.flags[SERVICE_FLAG] = True
	doc.insert(ignore_permissions=True)
	log_event(
		STAY,
		stay.name,
		"Service Ordered",
		data={"order": doc.name, "service": order_type, "total": doc.total},
	)
	return doc.name


def fulfil(order_name: str) -> dict:
	"""The order is delivered: charge its chargeable lines and issue its stock. Returns the result."""
	from frappoint.vuna_hospitality.services import allowances, folio, routing
	from frappoint.vuna_hospitality.services.status_commands import transition

	_require(ORDER_ROLES, _("You are not allowed to fulfil service orders."))
	doc = _lock(order_name)
	if doc.status == FULFILLED:
		return {"order": doc.name, "posted": [], "stock_entry": doc.stock_entry}
	if doc.status != OPEN:
		frappe.throw(_("Order {0} is {1}.").format(doc.name, _(doc.status)), ServiceOrderError)
	stay = frappe.db.get_value(STAY, doc.stay_reservation, ["name", "status"], as_dict=True)
	if stay.status not in ("In House", "Due Out", "Confirmed", "Due In"):
		frappe.throw(
			_("Stay {0} is {1}, so the order can't be charged to it.").format(stay.name, _(stay.status)),
			ServiceOrderError,
		)
	business_date = getdate(frappe.db.get_value("Hotel Property", doc.property, "business_date"))
	rules = routing.stay_rules(stay.name)
	codes: dict = {}
	posted = []
	for line in doc.lines:
		if line.billing != CHARGEABLE or not to_minor(line.amount, doc.currency):
			continue
		code = folio.resolve_charge_code(line.item)
		target = routing.destination(stay.name, code.name, None, rules, codes, stay_guest=line.consumer)
		if frappe.db.get_value(folio.FOLIO, target, "status") not in folio.POSTABLE_STATUSES:
			target = folio.postable_stay_folio(stay.name)
		result = folio.post(
			target,
			code.name,
			line.amount,
			posting_key=f"gso:{doc.name}:{line.name}",
			quantity=line.qty,
			unit_rate=line.rate,
			item=line.item,
			description=_("{0}: {1}").format(_(doc.order_type), line.description)[:140],
			business_date=business_date,
			service_date=business_date,
			source_doctype=ORDER,
			source_name=doc.name,
			source_line=line.name,
			stay_guest=line.consumer,
		)
		line.folio_transaction = result["name"]
		posted.append(result["name"])
		if result["created"]:
			allowances.offset_charge(result["name"])
	doc.stock_entry = _issue_stock(doc)
	doc.flags[SERVICE_FLAG] = True
	doc.save(ignore_permissions=True)
	transition(
		doc,
		FULFILLED,
		updates={
			"fulfilled_at": now_datetime(),
			"fulfilled_by": frappe.session.user,
			"business_date": business_date,
		},
		event_type="Service Order Fulfilled",
		ignore_permissions=True,
	)
	folio.refresh_stay_pending(stay.name)
	log_event(
		STAY,
		stay.name,
		"Service Delivered",
		data={"order": doc.name, "lines": posted, "stock_entry": doc.stock_entry},
	)
	return {"order": doc.name, "posted": posted, "stock_entry": doc.stock_entry}


def _issue_stock(doc) -> str | None:
	"""One Material Issue for the order's stock items, from its warehouse."""
	stock = [line for line in doc.lines if cint(frappe.db.get_value("Item", line.item, "is_stock_item"))]
	if not stock:
		return None
	company = frappe.db.get_value("Hotel Property", doc.property, "company")
	cost_center = frappe.db.get_value("Hotel Property", doc.property, "default_cost_center")
	entry = frappe.get_doc(
		{
			"doctype": "Stock Entry",
			"stock_entry_type": "Material Issue",
			"purpose": "Material Issue",
			"company": company,
			"remarks": _("{0} {1} for room {2}").format(_(doc.order_type), doc.name, doc.room_number or "-"),
			"items": [
				{
					"item_code": line.item,
					"qty": line.qty,
					"s_warehouse": doc.warehouse,
					"cost_center": cost_center,
				}
				for line in stock
			],
		}
	)
	entry.flags.ignore_permissions = True
	entry.insert()
	entry.submit()
	return entry.name


def cancel(order_name: str, reason: str) -> None:
	"""Cancel an order. A fulfilled one (a manager's action) takes its charges off the folio and
	puts its stock back."""
	from frappoint.vuna_hospitality.services import allowances, folio
	from frappoint.vuna_hospitality.services.status_commands import transition

	_require(ORDER_ROLES, _("You are not allowed to cancel service orders."))
	reason = (reason or "").strip()
	if not reason:
		frappe.throw(_("Give the reason for cancelling the order."), ServiceOrderError)
	doc = _lock(order_name)
	if doc.status == CANCELLED:
		return
	if doc.status == FULFILLED:
		_require(
			FOLIO_MANAGER_ROLES, _("Only a Front Desk or Hospitality Manager can cancel a delivered order.")
		)
		for line in doc.lines:
			if not line.folio_transaction:
				continue
			invoice = frappe.db.get_value(folio.TRANSACTION, line.folio_transaction, "sales_invoice")
			if invoice:
				frappe.throw(
					_("{0} is already on invoice {1}. Issue a credit note on the folio instead.").format(
						line.description, invoice
					),
					ServiceOrderError,
				)
			if not frappe.db.exists(folio.TRANSACTION, {"reverses": line.folio_transaction, "docstatus": 1}):
				allowances.restore_for_reversal(line.folio_transaction, reason)
				folio.reverse_transaction(line.folio_transaction, reason)
		if doc.stock_entry and frappe.db.get_value("Stock Entry", doc.stock_entry, "docstatus") == 1:
			entry = frappe.get_doc("Stock Entry", doc.stock_entry)
			entry.flags.ignore_permissions = True
			entry.cancel()
	transition(
		doc,
		CANCELLED,
		reason=reason,
		updates={"cancellation_reason": reason},
		event_type="Service Order Cancelled",
		ignore_permissions=True,
	)
	folio.refresh_stay_pending(doc.stay_reservation)


# --------------------------------------------------------------------------- reading


ORDER_FIELDS = [
	"name",
	"stay_reservation",
	"room_number",
	"guest_name",
	"order_type",
	"status",
	"total",
	"currency",
	"ordered_at",
	"fulfilled_at",
	"external_reference",
	"warehouse",
	"stock_entry",
	"notes",
]


def list_orders(
	property_name: str, status: str | None = None, order_type: str | None = None, stay: str | None = None
) -> dict:
	filters = {"property": property_name}
	if status:
		filters["status"] = status
	if order_type:
		filters["order_type"] = order_type
	if stay:
		filters["stay_reservation"] = stay
	orders = frappe.get_all(
		ORDER, filters=filters, fields=ORDER_FIELDS, order_by="ordered_at desc", limit_page_length=200
	)
	lines = frappe.get_all(
		"Guest Service Order Line",
		filters={"parenttype": ORDER, "parent": ["in", [order.name for order in orders] or [""]]},
		fields=["parent", "item", "description", "qty", "rate", "amount", "billing", "consumer"],
		order_by="idx asc",
	)
	for order in orders:
		order["lines"] = [line for line in lines if line.parent == order.name]
	roles = set(frappe.get_roles())
	return {
		"orders": orders,
		"order_types": list(ORDER_TYPES),
		"can_order": bool(roles & set(ORDER_ROLES)),
		"can_authorize": bool(roles & set(FOLIO_MANAGER_ROLES)),
		"warehouses": frappe.get_all(
			"Warehouse",
			filters={
				"company": frappe.db.get_value("Hotel Property", property_name, "company"),
				"is_group": 0,
				"disabled": 0,
			},
			pluck="name",
			order_by="name asc",
		),
	}


def orderable_stays(property_name: str) -> list[dict]:
	"""Stays that take orders, with their guests, for the new-order form."""
	stays = frappe.get_all(
		STAY,
		filters={"property": property_name, "status": ["in", ("In House", "Due Out")]},
		fields=["name", "lead_guest_name", "status", "arrival_date", "departure_date"],
		order_by="lead_guest_name asc",
		limit_page_length=500,
	)
	from frappoint.vuna_hospitality.services.folio import _room_snapshot

	guests = frappe.get_all(
		STAY_GUEST,
		filters={
			"stay_reservation": ["in", [stay.name for stay in stays] or [""]],
			"status": ["in", ACTIVE_GUEST_STATUSES],
		},
		fields=["name", "stay_reservation", "guest_name", "role"],
		order_by="creation asc",
	)
	for stay in stays:
		stay["room_number"] = _room_snapshot(stay.name).room_number
		stay["guests"] = [guest for guest in guests if guest.stay_reservation == stay.name]
	return sorted(stays, key=lambda stay: (stay.room_number or "~", stay.lead_guest_name or ""))
