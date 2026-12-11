# Copyright (c) 2026, Navari LTD and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class ChargeRoutingTemplate(Document):
	"""A company's or group's billing agreement (design §15.6 tier 4; plan R2-3). Copied to each
	stay booked for the Customer when it is confirmed (services/routing.py `apply_template`)."""

	def validate(self):
		seen = set()
		for row in self.rules:
			key = (
				row.route,
				row.charge_code if row.route == "Charge Code" else None,
				row.item_group if row.route == "Item Group" else None,
			)
			if key in seen:
				frappe.throw(_("Row {0} repeats an earlier rule.").format(row.idx))
			seen.add(key)
			if row.route != "Charge Code":
				row.charge_code = None
			if row.route != "Item Group":
				row.item_group = None
