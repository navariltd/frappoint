# Copyright (c) 2026, Navari LTD and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from frappoint.vuna_hospitality.services.status_commands import (
	TRANSITION_FLAG,
	guard_status_change,
	register_transitions,
)

SERVICE_FLAG = "from_lost_and_found_service"

register_transitions(
	"Lost and Found Item",
	{
		"Stored": {"Claimed", "Returned", "Shipped", "Disposed", "Donated"},
		"Claimed": {"Stored", "Returned", "Shipped"},
	},
	initial_statuses={"Stored"},
)


class LostandFoundItem(Document):
	"""A found item and its chain of custody (design §14.5; plan R2-6). Changed only through
	services/front_office.py."""

	def validate(self):
		if not (self.flags.get(SERVICE_FLAG) or self.flags.get(TRANSITION_FLAG)):
			frappe.throw(
				_("Lost and Found Item records change only through the desk's actions."),
				frappe.PermissionError,
			)
		guard_status_change(self)
