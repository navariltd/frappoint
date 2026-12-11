# Copyright (c) 2026, Navari LTD and contributors
# For license information, please see license.txt

"""Group Block Pickup (design §13.2; plan R2-3): per block and room type, the room nights allotted,
picked up, released (the wash against the contract) and still held, and which blocks are past
their cutoff with rooms still unpicked."""

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import cint, getdate

from frappoint.vuna_hospitality.services.property_scope import assert_property_access


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.get("property"):
		return columns(), []
	assert_property_access(filters.property)
	business_date = getdate(frappe.db.get_value("Hotel Property", filters.property, "business_date"))
	block_filters = {"property": filters.property}
	if filters.get("status"):
		block_filters["status"] = filters.status
	if filters.get("from_date"):
		block_filters["end_date"] = [">", getdate(filters.from_date)]
	if filters.get("to_date"):
		block_filters["start_date"] = ["<=", getdate(filters.to_date)]
	blocks = frappe.get_all(
		"Group Block",
		filters=block_filters,
		fields=["name", "block_name", "status", "start_date", "end_date", "cutoff_date", "customer"],
		order_by="start_date asc",
	)
	type_names = dict(
		frappe.get_all(
			"Room Type",
			filters={"property": filters.property},
			fields=["name", "room_type_name"],
			as_list=True,
		)
	)
	totals = defaultdict(lambda: defaultdict(int))
	for row in frappe.get_all(
		"Group Block Day",
		filters={"parenttype": "Group Block", "parent": ["in", [block.name for block in blocks] or [""]]},
		fields=["parent", "room_type", "allotted", "picked_up", "released", "unpicked"],
	):
		counts = totals[(row.parent, row.room_type)]
		counts["allotted"] += cint(row.allotted)
		# Rooms booked beyond the allotment don't count as pickup of it.
		counts["picked_up"] += min(cint(row.picked_up), cint(row.allotted))
		counts["beyond"] += max(cint(row.picked_up) - cint(row.allotted), 0)
		counts["released"] += cint(row.released)
		counts["unpicked"] += cint(row.unpicked)

	data = []
	for block in blocks:
		past_cutoff = business_date > getdate(block.cutoff_date)
		for (parent, room_type), counts in sorted(totals.items()):
			if parent != block.name:
				continue
			allotted = counts["allotted"]
			if filters.get("past_cutoff_only") and not (past_cutoff and counts["unpicked"]):
				continue
			data.append(
				{
					"group_block": block.name,
					"block_name": block.block_name,
					"status": block.status,
					"customer": block.customer,
					"start_date": block.start_date,
					"end_date": block.end_date,
					"cutoff_date": block.cutoff_date,
					"past_cutoff": _("Yes") if past_cutoff else _("No"),
					"room_type": type_names.get(room_type, room_type),
					"allotted": allotted,
					"picked_up": counts["picked_up"],
					"beyond": counts["beyond"],
					"released": counts["released"],
					"unpicked": counts["unpicked"],
					"pickup_percent": round(100 * counts["picked_up"] / allotted, 1) if allotted else 0,
					"wash_percent": round(100 * counts["released"] / allotted, 1) if allotted else 0,
				}
			)
	return columns(), data


def columns() -> list[dict]:
	return [
		{
			"fieldname": "group_block",
			"label": _("Block"),
			"fieldtype": "Link",
			"options": "Group Block",
			"width": 150,
		},
		{"fieldname": "block_name", "label": _("Group"), "fieldtype": "Data", "width": 200},
		{"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 90},
		{
			"fieldname": "customer",
			"label": _("Account"),
			"fieldtype": "Link",
			"options": "Customer",
			"width": 160,
		},
		{"fieldname": "start_date", "label": _("First Night"), "fieldtype": "Date", "width": 100},
		{"fieldname": "end_date", "label": _("Departure"), "fieldtype": "Date", "width": 100},
		{"fieldname": "cutoff_date", "label": _("Cutoff"), "fieldtype": "Date", "width": 100},
		{"fieldname": "past_cutoff", "label": _("Past Cutoff"), "fieldtype": "Data", "width": 80},
		{"fieldname": "room_type", "label": _("Room Type"), "fieldtype": "Data", "width": 140},
		{"fieldname": "allotted", "label": _("Allotted"), "fieldtype": "Int", "width": 80},
		{"fieldname": "picked_up", "label": _("Picked Up"), "fieldtype": "Int", "width": 85},
		{"fieldname": "pickup_percent", "label": _("Pickup %"), "fieldtype": "Percent", "width": 85},
		{"fieldname": "released", "label": _("Released (Wash)"), "fieldtype": "Int", "width": 110},
		{"fieldname": "wash_percent", "label": _("Wash %"), "fieldtype": "Percent", "width": 80},
		{"fieldname": "unpicked", "label": _("Still Held"), "fieldtype": "Int", "width": 85},
		{"fieldname": "beyond", "label": _("Beyond Allotment"), "fieldtype": "Int", "width": 110},
	]
