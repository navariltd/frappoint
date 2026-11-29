# Copyright (c) 2026, Navari LTD and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

SERVICE_FLAG = "from_relocation_service"


class GuestRelocation(Document):
	"""A walked guest (design §14.7; plan R2-6). Created only through services/front_office.py."""

	def validate(self):
		if not self.flags.get(SERVICE_FLAG):
			frappe.throw(
				_("Guest Relocation records change only through the desk's actions."), frappe.PermissionError
			)
