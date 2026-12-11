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

SERVICE_FLAG = "from_incident_service"

register_transitions(
	"Guest Incident",
	{"Open": {"Resolved"}, "Resolved": {"Open"}},
	initial_statuses={"Open"},
	reason_required={("Resolved", "Open")},
)


class GuestIncident(Document):
	"""A complaint, injury, security event or damage (design §14.6; plan R2-6). Changed only through
	services/front_office.py."""

	def validate(self):
		if not (self.flags.get(SERVICE_FLAG) or self.flags.get(TRANSITION_FLAG)):
			frappe.throw(
				_("Guest Incident records change only through the desk's actions."), frappe.PermissionError
			)
		guard_status_change(self)
