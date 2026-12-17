"""Stay feedback: the `{{ feedback_url }}` a guest message can carry after check-out.

Turned on with Hospitality Settings > Collect Stay Feedback. Each guest gets their own one-time
link (see `frappoint.frappoint.services.feedback`). The link appears only in messages whose
template uses `feedback_url`, so other messages never create keys.
"""

import frappe
from frappe.utils import cint

from frappoint.frappoint.services.feedback import STAY, feedback_link
from frappoint.vuna_hospitality.constants import SETTINGS_DOCTYPE

TEMPLATE_NAME = "Stay Feedback Request"
TEMPLATE_SUBJECT = "How was your stay at {{ property.property_name }}?"
TEMPLATE_BODY = """<p>Dear {{ guest.first_name }},</p>
<p>Thank you for staying with us at {{ property.property_name }}{% if stay.departure_date %} until {{ stay.departure_date }}{% endif %}.</p>
<p>We'd love to hear how it went. It takes a minute:</p>
<p><a href="{{ feedback_url }}">Rate your stay</a></p>
<p>Kind regards,<br>{{ property.property_name }}</p>
"""


def collecting() -> bool:
	return bool(cint(frappe.db.get_single_value(SETTINGS_DOCTYPE, "collect_stay_feedback")))


def uses_feedback_url(rule) -> bool:
	"""Whether the rule's email template or SMS text asks for `feedback_url`."""
	if not rule:
		return False
	text = rule.get("sms_message") or ""
	if rule.get("email_template"):
		template = frappe.db.get_value(
			"Email Template", rule.email_template, ["subject", "response", "response_html"], as_dict=True
		)
		text += " ".join(value for value in (template or {}).values() if value)
	return "feedback_url" in text


def link_for(stay, guest_profile: str | None, channel: str | None = None) -> str:
	"""This guest's link to rate the stay, or "" when it isn't available."""
	if not (stay and guest_profile and collecting() and stay.get("status") == "Checked Out"):
		return ""
	days = cint(frappe.db.get_single_value(SETTINGS_DOCTYPE, "stay_feedback_link_valid_days")) or 14
	return (
		feedback_link(
			STAY,
			stay.name,
			guest_profile=guest_profile,
			source="SMS" if channel == "SMS" else "Email",
			valid_days=days,
		)
		or ""
	)


def install_default_template() -> None:
	"""A starting Email Template for After Stay feedback rules. Part of the hospitality defaults
	(`reservations.install_hospitality_defaults`), so it is made after migrate while hospitality is
	on, and when it is switched on."""
	if frappe.db.exists("Email Template", TEMPLATE_NAME):
		return
	frappe.get_doc(
		{
			"doctype": "Email Template",
			"name": TEMPLATE_NAME,
			"subject": TEMPLATE_SUBJECT,
			"use_html": 1,
			"response_html": TEMPLATE_BODY,
		}
	).insert(ignore_permissions=True)
