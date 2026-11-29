"""Guest Service Order endpoints for the booking desk (plan R2-4)."""

import json

import frappe
from frappe import _

from frappoint.vuna_hospitality.services import service_orders
from frappoint.vuna_hospitality.services.feature_flag import require_hospitality
from frappoint.vuna_hospitality.services.inventory import run_with_inventory_retry
from frappoint.vuna_hospitality.services.property_scope import assert_property_access


def _parse(value, default=None):
	if value in (None, ""):
		return default
	return json.loads(value) if isinstance(value, str) else value


def _check_order(order: str) -> str:
	property_name = frappe.db.get_value(service_orders.ORDER, order, "property")
	if not property_name:
		raise frappe.DoesNotExistError(_("Guest Service Order {0} does not exist.").format(order))
	assert_property_access(property_name)
	return property_name


@frappe.whitelist()
@require_hospitality
def get_service_orders(
	property: str, status: str | None = None, order_type: str | None = None, stay: str | None = None
) -> dict:
	"""The property's service orders, newest first, with the form's choices."""
	assert_property_access(property)
	frappe.has_permission(service_orders.ORDER, "read", throw=True)
	return service_orders.list_orders(property, status or None, order_type or None, stay or None)


@frappe.whitelist()
@require_hospitality
def get_orderable_stays(property: str) -> list[dict]:
	"""In-house stays and their guests, for a new order."""
	assert_property_access(property)
	frappe.only_for(service_orders.ORDER_ROLES)
	return service_orders.orderable_stays(property)


@frappe.whitelist(methods=["POST"])
@require_hospitality
def create_service_order(
	stay: str,
	order_type: str,
	lines: str | list,
	requested_by: str | None = None,
	warehouse: str | None = None,
	external_reference: str | None = None,
	notes: str | None = None,
	authorization_reason: str | None = None,
	fulfil_now: int | bool = 0,
) -> dict:
	"""Take an order; with `fulfil_now`, deliver it at once (a minibar count, for example)."""
	from frappe.utils import cint

	assert_property_access(frappe.db.get_value("Stay Reservation", stay, "property"))

	def run():
		name = service_orders.create_order(
			stay,
			_parse(lines, []),
			order_type,
			requested_by or None,
			warehouse or None,
			external_reference,
			notes,
			authorization_reason,
		)
		if cint(fulfil_now):
			service_orders.fulfil(name)
		return name

	return {"order": run_with_inventory_retry(run)}


@frappe.whitelist(methods=["POST"])
@require_hospitality
def fulfil_service_order(order: str) -> dict:
	"""Deliver the order: charge the folio and issue the stock."""
	_check_order(order)
	return run_with_inventory_retry(lambda: service_orders.fulfil(order))


@frappe.whitelist(methods=["POST"])
@require_hospitality
def cancel_service_order(order: str, reason: str) -> dict:
	"""Cancel the order; a delivered one takes its charges off the folio and puts its stock back."""
	_check_order(order)
	run_with_inventory_retry(lambda: service_orders.cancel(order, reason))
	return {"order": order}


@frappe.whitelist()
@require_hospitality
def search_order_items(text: str = "") -> list[dict]:
	"""Items an order can include: sales Items that a charge code covers."""
	from frappoint.vuna_hospitality.services import folio

	frappe.only_for(service_orders.ORDER_ROLES)
	return folio.search_postable_items(text)


@frappe.whitelist()
@require_hospitality
def get_order_item(property: str, item: str) -> dict:
	"""An Item's default rate at the property, and whether it is a stock item."""
	from frappoint.vuna_hospitality.services import folio

	assert_property_access(property)
	frappe.only_for(service_orders.ORDER_ROLES)
	row = frappe.db.get_value("Item", item, ["item_name", "is_stock_item"], as_dict=True) or {}
	return {
		"item": item,
		"item_name": row.get("item_name"),
		"is_stock_item": bool(row.get("is_stock_item")),
		"rate": folio.get_item_rate(item, property),
	}
