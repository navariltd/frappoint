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

SERVICE_FLAG = "from_group_block_service"

# Design §13.1. Inquiry and Tentative are negotiations; Definite holds the rooms; Released means
# the unpicked rooms went back to sale; Actualized is a block whose dates are over.
register_transitions(
	"Group Block",
	{
		"Inquiry": {"Tentative", "Definite", "Cancelled"},
		"Tentative": {"Inquiry", "Definite", "Released", "Cancelled"},
		"Definite": {"Released", "Actualized", "Cancelled"},
		"Released": {"Actualized"},
	},
	initial_statuses={"Inquiry"},
	reason_required={("*", "Cancelled"), ("Definite", "Released")},
)


class GroupBlock(Document):
	"""A group's allotment (design §13; plan R2-2). Changed only through services/group_blocks.py,
	which keeps the inventory counters in step with it."""

	def validate(self):
		if not (self.flags.get(SERVICE_FLAG) or self.flags.get(TRANSITION_FLAG)):
			frappe.throw(
				_("Group blocks change only through the group block actions."), frappe.PermissionError
			)
		guard_status_change(self)
