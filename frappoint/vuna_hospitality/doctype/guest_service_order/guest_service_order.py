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

SERVICE_FLAG = "from_service_order_service"

register_transitions(
	"Guest Service Order",
	{"Open": {"Fulfilled", "Cancelled"}, "Fulfilled": {"Cancelled"}},
	initial_statuses={"Open"},
	reason_required={("*", "Cancelled")},
)


class GuestServiceOrder(Document):
	"""A guest's order for goods or services (design §18.1; plan R2-4). Changed only through
	services/service_orders.py, which charges the folio and issues stock when it is fulfilled."""

	def validate(self):
		if not (self.flags.get(SERVICE_FLAG) or self.flags.get(TRANSITION_FLAG)):
			frappe.throw(
				_("Service orders change only through the service order actions."), frappe.PermissionError
			)
		guard_status_change(self)
