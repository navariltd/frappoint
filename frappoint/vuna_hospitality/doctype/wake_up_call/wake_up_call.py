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

SERVICE_FLAG = "from_wake_up_call_service"

register_transitions(
	"Wake-up Call",
	{"Scheduled": {"Completed", "No Answer", "Cancelled"}},
	initial_statuses={"Scheduled"},
	reason_required={("Scheduled", "Cancelled")},
)


class WakeupCall(Document):
	"""A guest's wake-up call (design §14.4; plan R2-6). Changed only through services/front_office.py."""

	def validate(self):
		if not (self.flags.get(SERVICE_FLAG) or self.flags.get(TRANSITION_FLAG)):
			frappe.throw(
				_("Wake-up Call records change only through the desk's actions."), frappe.PermissionError
			)
		guard_status_change(self)
