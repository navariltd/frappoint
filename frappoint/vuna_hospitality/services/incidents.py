"""Guest incidents (design §14.6; plan R2-6).

An incident is a complaint, a service failure, an injury, a security event, damage by a guest or
damage to a guest's property, with its severity, what happened, the actions taken and how it was
resolved.

- **Restricted.** Injury and security incidents are restricted when reported, and staff may restrict
  any other. Only managers and the data protection officer see a restricted incident: the
  permission hooks below keep it out of lists, link searches and reports for everyone else.
- **Compensation** (a Front Desk or Hospitality Manager, with a reason) credits one charge on the
  guest's folio, up to what it charged, with the property's Compensation Charge Code (an
  Allowance). The credit carries that charge's Item, print group and its share of that charge's
  tax, so it nets against the charge on the invoice. A charge already invoiced takes a credit note instead.
- **Damage by a guest** is charged to the stay's folio with the Item staff pick, priced by them.
  After check-out it is a late charge: a manager's, on a folio still open for late charges.

Every folio line an incident causes records the incident as its source, so the incident lists
them and the folio shows where they came from.
"""

import frappe
from frappe import _
from frappe.utils import flt, now_datetime

from frappoint.vuna_hospitality.constants import (
	FOLIO_MANAGER_ROLES,
	FOLIO_POSTING_ROLES,
	INCIDENT_ROLES,
	RESTRICTED_INCIDENT_ROLES,
)
from frappoint.vuna_hospitality.services.event_log import log_event
from frappoint.vuna_hospitality.services.money import from_minor, to_minor

INCIDENT = "Guest Incident"
STAY = "Stay Reservation"
SERVICE_FLAG = "from_incident_service"
OPEN, RESOLVED = "Open", "Resolved"
CATEGORIES = (
	"Complaint",
	"Service Failure",
	"Injury",
	"Security",
	"Damage by Guest",
	"Damage to Guest Property",
)
RESTRICTED_CATEGORIES = ("Injury", "Security")
DAMAGE_BY_GUEST = "Damage by Guest"
SEVERITIES = ("Low", "Medium", "High", "Critical")


class IncidentError(frappe.ValidationError):
	pass


def _require(roles, message: str) -> None:
	if not set(roles) & set(frappe.get_roles()):
		raise frappe.PermissionError(message)


def can_see_restricted(user: str | None = None) -> bool:
	user = user or frappe.session.user
	return user == "Administrator" or bool(set(RESTRICTED_INCIDENT_ROLES) & set(frappe.get_roles(user)))


def _lock(name: str):
	from frappoint.vuna_hospitality.services.reservations import _lock_row

	_require(INCIDENT_ROLES, _("You are not allowed to handle incidents."))
	if not frappe.db.exists(INCIDENT, name):
		frappe.throw(_("Guest Incident {0} does not exist.").format(name), frappe.DoesNotExistError)
	_lock_row(INCIDENT, name)
	doc = frappe.get_doc(INCIDENT, name)
	if doc.restricted and not can_see_restricted():
		raise frappe.PermissionError(_("Incident {0} is restricted.").format(name))
	return doc


def _note(doc, text: str) -> None:
	"""Add a timestamped line to the incident's actions."""
	stamp = frappe.format(now_datetime(), "Datetime")
	who = frappe.db.get_value("User", frappe.session.user, "full_name") or frappe.session.user
	line = f"{stamp} · {who}: {text.strip()}"
	doc.actions_taken = f"{doc.actions_taken}\n{line}" if doc.actions_taken else line


def _save(doc) -> None:
	doc.flags[SERVICE_FLAG] = True
	doc.save(ignore_permissions=True)


def report(
	property_name: str,
	title: str,
	category: str,
	*,
	severity: str = "Medium",
	occurred_at=None,
	location: str | None = None,
	stay: str | None = None,
	description: str | None = None,
	assigned_to: str | None = None,
	restricted: bool = False,
) -> str:
	"""Report an incident. Returns it (Open)."""
	from frappoint.vuna_hospitality.services.folio import _room_snapshot

	_require(INCIDENT_ROLES, _("You are not allowed to report incidents."))
	title = (title or "").strip()
	if not title:
		frappe.throw(_("Sum up the incident in a line."), IncidentError)
	if category not in CATEGORIES:
		frappe.throw(_("Choose a category: {0}.").format(", ".join(CATEGORIES)), IncidentError)
	if severity not in SEVERITIES:
		frappe.throw(_("Severity is Low, Medium, High or Critical."), IncidentError)
	if not frappe.db.exists("Hotel Property", property_name):
		frappe.throw(_("Hotel Property {0} does not exist.").format(property_name), frappe.DoesNotExistError)
	guest = {}
	if stay:
		row = frappe.db.get_value(
			STAY, stay, ["name", "property", "lead_guest", "lead_guest_name", "currency"], as_dict=True
		)
		if not row or row.property != property_name:
			frappe.throw(_("Stay {0} is not at this property.").format(stay), IncidentError)
		guest = {
			"stay_reservation": row.name,
			"room_number": _room_snapshot(row.name).room_number,
			"guest_profile": row.lead_guest,
			"guest_name": row.lead_guest_name,
			"currency": row.currency,
		}
	elif category == DAMAGE_BY_GUEST:
		frappe.throw(_("Choose the stay of the guest who caused the damage."), IncidentError)
	doc = frappe.get_doc(
		{
			"doctype": INCIDENT,
			"property": property_name,
			"title": title[:140],
			"category": category,
			"severity": severity,
			"restricted": 1 if category in RESTRICTED_CATEGORIES or restricted else 0,
			"status": OPEN,
			"occurred_at": occurred_at or now_datetime(),
			"location": (location or "").strip() or None,
			"reported_by": frappe.session.user,
			"assigned_to": assigned_to or None,
			"description": (description or "").strip() or None,
			"currency": guest.get("currency")
			or frappe.db.get_value("Hotel Property", property_name, "currency"),
			**guest,
		}
	)
	doc.flags[SERVICE_FLAG] = True
	doc.insert(ignore_permissions=True)
	# The audit entry names the category only: a restricted incident's details stay on it.
	log_event(INCIDENT, doc.name, "Incident Reported", to_status=OPEN, data={"category": category})
	return doc.name


def add_update(incident: str, text: str, assigned_to: str | None = None) -> None:
	"""Record an action taken, or hand the incident to someone."""
	doc = _lock(incident)
	text = (text or "").strip()
	if not text and not assigned_to:
		frappe.throw(_("Say what was done."), IncidentError)
	if assigned_to and assigned_to != doc.assigned_to:
		doc.assigned_to = assigned_to
		name = frappe.db.get_value("User", assigned_to, "full_name") or assigned_to
		_note(doc, _("Handed to {0}.").format(name) + (f" {text}" if text else ""))
	else:
		_note(doc, text)
	_save(doc)


def compensate(incident: str, transaction: str, amount, reason: str, request_id: str | None = None) -> dict:
	"""Credit the guest for one charge on the folio. Returns {"transaction", "amount"}."""
	from frappoint.vuna_hospitality.services import folio

	_require(FOLIO_MANAGER_ROLES, _("Only a Front Desk or Hospitality Manager can give compensation."))
	doc = _lock(incident)
	if doc.status != OPEN:
		frappe.throw(_("Incident {0} is resolved. Reopen it first.").format(doc.name), IncidentError)
	reason = (reason or "").strip()
	if not reason:
		frappe.throw(_("Give the reason for the compensation."), IncidentError)
	code = frappe.db.get_value("Hotel Property", doc.property, "compensation_charge_code")
	if not code:
		frappe.throw(
			_("Set the property's Compensation Charge Code (an Allowance code) to give compensation."),
			IncidentError,
		)
	tx = frappe.db.get_value(
		folio.TRANSACTION,
		transaction,
		[
			"name",
			"guest_folio",
			"stay_reservation",
			"direction",
			"transaction_type",
			"item",
			"print_group",
			"gross_amount",
			"tax_amount",
			"tax_breakdown",
			"currency",
			"sales_invoice",
			"reverses",
			"stay_guest",
			"description_snapshot",
			"docstatus",
		],
		as_dict=True,
	)
	if not tx or tx.docstatus != 1 or not doc.stay_reservation or tx.stay_reservation != doc.stay_reservation:
		frappe.throw(_("Choose a charge on this guest's stay."), IncidentError)
	if tx.direction != folio.DEBIT or tx.transaction_type != folio.REVENUE or tx.reverses or not tx.item:
		frappe.throw(_("Compensation credits a charge: choose one."), IncidentError)
	if frappe.db.exists(folio.TRANSACTION, {"reverses": tx.name, "docstatus": 1}):
		frappe.throw(_("{0} was reversed already.").format(tx.description_snapshot), IncidentError)
	if tx.sales_invoice:
		frappe.throw(
			_("{0} is on invoice {1}. Issue a credit note on the folio instead.").format(
				tx.description_snapshot, tx.sales_invoice
			),
			IncidentError,
		)
	currency = tx.currency
	amount_minor = to_minor(flt(amount), currency)
	given = frappe.get_all(
		folio.TRANSACTION,
		filters={
			"source_doctype": INCIDENT,
			"source_line": tx.name,
			"docstatus": 1,
			"direction": folio.CREDIT,
		},
		fields=["gross_amount", "tax_amount", "tax_breakdown", "currency"],
	)
	left = to_minor(tx.gross_amount, currency) - sum(to_minor(row.gross_amount, currency) for row in given)
	if amount_minor <= 0:
		frappe.throw(_("The compensation must be more than zero."), IncidentError)
	if amount_minor > left:
		frappe.throw(
			_("{0} has {1} left to compensate.").format(
				tx.description_snapshot,
				frappe.format(from_minor(left, currency), {"fieldtype": "Currency", "options": currency}),
			),
			IncidentError,
		)
	tax_minor, breakdown = _tax_share(tx, given, amount_minor, left)
	key = (request_id or "").strip() or frappe.generate_hash(length=12)
	result = folio.post(
		tx.guest_folio,
		code,
		from_minor(amount_minor, currency),
		posting_key=f"inc:{doc.name}:{key}",
		item=tx.item,
		tax_amount=from_minor(tax_minor, currency),
		tax_breakdown=breakdown,
		print_group=tx.print_group,
		description=_("Compensation: {0}").format(tx.description_snapshot)[:140],
		source_doctype=INCIDENT,
		source_name=doc.name,
		source_line=tx.name,
		stay_guest=tx.stay_guest,
		reason=reason,
		approved_by=frappe.session.user,
	)
	if result["created"]:
		_note(
			doc,
			_("Compensation of {0} on {1}: {2}").format(
				frappe.format(
					from_minor(amount_minor, currency), {"fieldtype": "Currency", "options": currency}
				),
				tx.description_snapshot,
				reason,
			),
		)
		doc.compensation_total = from_minor(
			to_minor(doc.compensation_total or 0, currency) + amount_minor, currency
		)
		_save(doc)
		folio.refresh_stay_pending(doc.stay_reservation)
	return {"transaction": result["name"], "amount": from_minor(amount_minor, currency)}


def _tax_share(tx, given: list, amount_minor: int, left_minor: int) -> tuple[int, list[dict]]:
	"""The charge's own tax, in proportion to the part compensated: the credit takes back what the
	charge was taxed, whatever the tax rules are now. The last part takes exactly what is left, so
	the credits never come to more than the charge's tax."""
	from decimal import Decimal

	from frappoint.vuna_hospitality.services.settlement import _breakdown_minor, _breakdown_rows, _round

	currency = tx.currency
	tax_total = to_minor(tx.tax_amount, currency)
	breakdown_total = _breakdown_minor(tx, currency)
	if amount_minor == left_minor:
		tax = tax_total - sum(to_minor(row.tax_amount, currency) for row in given)
		breakdown = dict(breakdown_total)
		for row in given:
			for account, value in _breakdown_minor(row, currency).items():
				breakdown[account] -= value
		return tax, _breakdown_rows(tx, breakdown, currency)
	share = Decimal(amount_minor) / Decimal(to_minor(tx.gross_amount, currency))
	tax = _round(Decimal(tax_total) * share)
	breakdown = {account: _round(Decimal(value) * share) for account, value in breakdown_total.items()}
	if breakdown:
		# The per-account parts add up to the part's tax; the largest account absorbs rounding.
		largest = max(breakdown, key=lambda account: abs(breakdown_total[account]))
		breakdown[largest] += tax - sum(breakdown.values())
	return tax, _breakdown_rows(tx, breakdown, currency)


def charge_damage(
	incident: str,
	item: str,
	amount,
	description: str | None = None,
	request_id: str | None = None,
) -> dict:
	"""Charge the guest for damage they caused. Returns {"transaction", "folio"}."""
	from frappoint.vuna_hospitality.services import folio

	_require(FOLIO_POSTING_ROLES, _("You are not allowed to post charges."))
	doc = _lock(incident)
	if doc.category != DAMAGE_BY_GUEST:
		frappe.throw(_("Only damage by a guest is charged to them."), IncidentError)
	if doc.status != OPEN:
		frappe.throw(_("Incident {0} is resolved. Reopen it first.").format(doc.name), IncidentError)
	stay = frappe.db.get_value(STAY, doc.stay_reservation, ["name", "status", "currency"], as_dict=True)
	code = folio.resolve_charge_code(item)
	if code.accounting_mode != "Deferred to Folio Invoice":
		frappe.throw(_("Item {0} is accounted outside the folio.").format(item), IncidentError)
	amount_minor = to_minor(flt(amount), stay.currency)
	if amount_minor <= 0:
		frappe.throw(_("Give the amount to charge."), IncidentError)
	if stay.status in ("In House", "Due Out"):
		target = folio.postable_stay_folio(stay.name)
	else:
		# After check-out: a late charge, on a folio still open for late charges (F12).
		late = folio.stay_folios(stay.name, (folio.POST_STAY_OPEN,))
		if not late:
			frappe.throw(
				_("Stay {0} is {1} and has no folio open for late charges.").format(
					stay.name, _(stay.status)
				),
				IncidentError,
			)
		target = late[0]
	folio._check_manual_posting(target, _("Damage: incident {0}").format(doc.name))
	key = (request_id or "").strip() or frappe.generate_hash(length=12)
	label = (description or "").strip() or frappe.db.get_value("Item", item, "item_name")
	result = folio.post(
		target,
		code.name,
		from_minor(amount_minor, stay.currency),
		posting_key=f"dmg:{doc.name}:{key}",
		item=item,
		tax_inclusive=True,
		description=_("Damage: {0}").format(label)[:140],
		source_doctype=INCIDENT,
		source_name=doc.name,
		reason=_("Incident {0}").format(doc.name),
		approved_by=frappe.session.user,
		is_manual=True,
	)
	if result["created"]:
		_note(
			doc,
			_("Charged {0} for {1}.").format(
				frappe.format(
					from_minor(amount_minor, stay.currency),
					{"fieldtype": "Currency", "options": stay.currency},
				),
				label,
			),
		)
		doc.damage_total = from_minor(
			to_minor(doc.damage_total or 0, stay.currency) + amount_minor, stay.currency
		)
		_save(doc)
		folio.refresh_stay_pending(stay.name)
	return {"transaction": result["name"], "folio": target}


def resolve(incident: str, resolution: str) -> None:
	from frappoint.vuna_hospitality.services.status_commands import transition

	doc = _lock(incident)
	if doc.status == RESOLVED:
		return
	resolution = (resolution or "").strip()
	if not resolution:
		frappe.throw(_("Say how the incident was resolved."), IncidentError)
	transition(
		doc,
		RESOLVED,
		updates={
			"resolution": resolution,
			"resolved_at": now_datetime(),
			"resolved_by": frappe.session.user,
		},
		event_type="Incident Resolved",
		ignore_permissions=True,
	)


def reopen(incident: str, reason: str) -> None:
	from frappoint.vuna_hospitality.services.status_commands import transition

	doc = _lock(incident)
	if doc.status == OPEN:
		return
	reason = (reason or "").strip()
	if not reason:
		frappe.throw(_("Give the reason for reopening the incident."), IncidentError)
	_note(doc, _("Reopened: {0}").format(reason))
	transition(
		doc,
		OPEN,
		reason=reason,
		updates={"actions_taken": doc.actions_taken, "resolved_at": None, "resolved_by": None},
		event_type="Incident Reopened",
		ignore_permissions=True,
	)


# --------------------------------------------------------------------------- permissions


def get_permission_query_conditions(user: str | None = None, doctype: str | None = None) -> str:
	"""Property scope, and restricted incidents only for those who may see them."""
	from frappoint.vuna_hospitality.services import property_scope

	base = property_scope.get_permission_query_conditions(user, INCIDENT)
	if can_see_restricted(user):
		return base
	condition = f"ifnull(`tab{INCIDENT}`.`restricted`, 0) = 0"
	return f"({base}) and {condition}" if base else condition


def has_permission(doc, ptype: str | None = None, user: str | None = None) -> bool:
	from frappoint.vuna_hospitality.services import property_scope

	if not property_scope.has_permission(doc, ptype, user):
		return False
	return not (doc.get("restricted") and not can_see_restricted(user))


# --------------------------------------------------------------------------- reading

INCIDENT_FIELDS = [
	"name",
	"title",
	"category",
	"severity",
	"restricted",
	"status",
	"occurred_at",
	"location",
	"stay_reservation",
	"room_number",
	"guest_name",
	"reported_by",
	"assigned_to",
	"description",
	"actions_taken",
	"currency",
	"compensation_total",
	"damage_total",
	"resolution",
	"resolved_at",
]


def list_incidents(property_name: str, status: str | None = None, category: str | None = None) -> dict:
	filters = {"property": property_name}
	if status:
		filters["status"] = status
	if category:
		filters["category"] = category
	if not can_see_restricted():
		filters["restricted"] = 0
	incidents = frappe.get_all(
		INCIDENT, filters=filters, fields=INCIDENT_FIELDS, order_by="occurred_at desc", limit_page_length=300
	)
	roles = set(frappe.get_roles())
	return {
		"incidents": incidents,
		"categories": list(CATEGORIES),
		"restricted_categories": list(RESTRICTED_CATEGORIES),
		"severities": list(SEVERITIES),
		"can_report": bool(roles & set(INCIDENT_ROLES)),
		"can_compensate": bool(roles & set(FOLIO_MANAGER_ROLES)),
		"can_charge": bool(roles & set(FOLIO_POSTING_ROLES)),
		"can_see_restricted": can_see_restricted(),
	}


def incident_details(incident: str) -> dict:
	"""One incident, its folio lines, and the stay's charges compensation can credit."""
	from frappoint.vuna_hospitality.services import folio

	_require(INCIDENT_ROLES, _("You are not allowed to see incidents."))
	if not frappe.db.exists(INCIDENT, incident):
		frappe.throw(_("Guest Incident {0} does not exist.").format(incident), frappe.DoesNotExistError)
	doc = frappe.get_doc(INCIDENT, incident)
	if doc.restricted and not can_see_restricted():
		raise frappe.PermissionError(_("Incident {0} is restricted.").format(incident))
	postings = frappe.get_all(
		folio.TRANSACTION,
		filters={"source_doctype": INCIDENT, "source_name": doc.name, "docstatus": 1},
		fields=[
			"name",
			"guest_folio",
			"direction",
			"description_snapshot",
			"gross_amount",
			"currency",
			"business_date",
		],
		order_by="creation asc",
	)
	charges = []
	if doc.stay_reservation:
		lines = frappe.get_all(
			folio.TRANSACTION,
			filters={
				"stay_reservation": doc.stay_reservation,
				"docstatus": 1,
				"direction": folio.DEBIT,
				"transaction_type": folio.REVENUE,
				"reverses": ["is", "not set"],
				"sales_invoice": ["is", "not set"],
			},
			fields=[
				"name",
				"description_snapshot",
				"gross_amount",
				"currency",
				"business_date",
				"guest_folio",
			],
			order_by="business_date desc, creation desc",
			limit_page_length=200,
		)
		reversed_lines = set(
			frappe.get_all(
				folio.TRANSACTION,
				filters={"reverses": ["in", [line.name for line in lines] or [""]], "docstatus": 1},
				pluck="reverses",
			)
		)
		credited = {}
		for row in frappe.get_all(
			folio.TRANSACTION,
			filters={
				"source_doctype": INCIDENT,
				"source_line": ["in", [line.name for line in lines] or [""]],
				"docstatus": 1,
				"direction": folio.CREDIT,
			},
			fields=["source_line", "gross_amount"],
		):
			credited[row.source_line] = flt(credited.get(row.source_line)) + flt(row.gross_amount)
		for line in lines:
			if line.name in reversed_lines:
				continue
			line["left"] = flt(line.gross_amount) - flt(credited.get(line.name))
			if line["left"] > 0:
				charges.append(line)
	return {"incident": doc.as_dict(), "postings": postings, "charges": charges}
