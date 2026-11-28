"""Group block endpoints for the booking desk (plan R2-2).

Commands that take or give back rooms run through `run_with_inventory_retry`, like reservations:
if another booking changed the same inventory rows meanwhile, they start again.
"""

import json

import frappe
from frappe import _

from frappoint.vuna_hospitality.services import group_blocks
from frappoint.vuna_hospitality.services.feature_flag import require_hospitality
from frappoint.vuna_hospitality.services.inventory import run_with_inventory_retry
from frappoint.vuna_hospitality.services.property_scope import assert_property_access


def _parse(value, default=None):
	if value in (None, ""):
		return default
	return json.loads(value) if isinstance(value, str) else value


def _check_block(block: str, permission: str = "read") -> None:
	property_name = frappe.db.get_value(group_blocks.BLOCK, block, "property")
	if not property_name:
		raise frappe.DoesNotExistError(_("Group Block {0} does not exist.").format(block))
	assert_property_access(property_name)
	if not frappe.has_permission(group_blocks.BLOCK, "read", doc=block):
		raise frappe.PermissionError(_("You are not allowed to open group block {0}.").format(block))


@frappe.whitelist()
@require_hospitality
def get_group_blocks(property: str, status: str | None = None) -> dict:
	"""The property's group blocks, soonest first, with their pickup, and the new-block form's options."""
	assert_property_access(property)
	frappe.has_permission(group_blocks.BLOCK, "read", throw=True)
	return {
		"blocks": group_blocks.list_blocks(property, status or None),
		**group_blocks.form_options(property),
	}


@frappe.whitelist()
@require_hospitality
def get_group_block(block: str) -> dict:
	"""A block's terms, its allotment with pickup per night, its stays and its master folio."""
	_check_block(block)
	return group_blocks.summary(block)


@frappe.whitelist(methods=["POST"])
@require_hospitality
def create_group_block(
	property: str,
	block_name: str,
	start_date: str,
	end_date: str,
	rate_plan: str,
	cutoff_date: str,
	booking_source: str,
	allotment: str | dict | None = None,
	details: str | dict | None = None,
) -> dict:
	"""Open an Inquiry block. `allotment` is {room type: rooms each night}."""
	name = group_blocks.create_block(
		property,
		block_name,
		start_date,
		end_date,
		rate_plan,
		cutoff_date,
		booking_source,
		allotment=_parse(allotment, {}),
		**_parse(details, {}),
	)
	return group_blocks.summary(name)


@frappe.whitelist(methods=["POST"])
@require_hospitality
def update_group_block(block: str, values: str | dict) -> dict:
	"""Change the block's terms or dates."""
	_check_block(block)
	run_with_inventory_retry(lambda: group_blocks.update_block(block, **_parse(values, {})))
	return group_blocks.summary(block)


@frappe.whitelist(methods=["POST"])
@require_hospitality
def set_group_block_allotment(block: str, rows: str | list) -> dict:
	"""Set rooms allotted: rows of {room_type, block_date or from_date and to_date, allotted}."""
	_check_block(block)
	run_with_inventory_retry(lambda: group_blocks.set_allotment(block, _parse(rows, [])))
	return group_blocks.summary(block)


@frappe.whitelist(methods=["POST"])
@require_hospitality
def set_group_block_status(block: str, status: str, reason: str | None = None) -> dict:
	"""Move the block to Inquiry, Tentative, Definite or Cancelled."""
	_check_block(block)
	run_with_inventory_retry(lambda: group_blocks.set_status(block, status, reason or None))
	return group_blocks.summary(block)


@frappe.whitelist(methods=["POST"])
@require_hospitality
def release_group_block(block: str, reason: str) -> dict:
	"""Give every unpicked room back to general sale now."""
	_check_block(block)
	run_with_inventory_retry(lambda: group_blocks.release(block, reason))
	return group_blocks.summary(block)


@frappe.whitelist(methods=["POST"])
@require_hospitality
def book_from_group_block(
	block: str, stays: str | list, booking: str | None = None, override_reason: str | None = None
) -> dict:
	"""Hold stays from the block, in its master booking unless another booking of the block is given."""
	_check_block(block)
	frappe.only_for(group_blocks.RESERVATION_ROLES)
	result = run_with_inventory_retry(
		lambda: group_blocks.book(block, _parse(stays, []), booking or None, override_reason or None)
	)
	return {"booking": result, "block": group_blocks.summary(block)}


@frappe.whitelist(methods=["POST"])
@require_hospitality
def open_group_master_folio(block: str) -> dict:
	"""Open the group's master folio, billed to its Customer."""
	_check_block(block)
	group_blocks.open_master_folio(block)
	return group_blocks.summary(block)
