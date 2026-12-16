"""Web form submissions: keep Frappe's one-time key checks for the feedback form.

The Payments app replaces Frappe's `web_form.accept` with its own copy (for payment web forms).
That copy predates Web Form Requests: it ignores `web_form_request_key`, so it neither checks the
key nor applies the values the key carries. The guest feedback form depends on both, so it goes
to Frappe's own `accept`. Every other web form goes to the Payments version, exactly as before.
"""

import frappe

from frappoint.frappoint.services.feedback import WEB_FORM as FEEDBACK_WEB_FORM


# Replaces the guest-accessible web_form.accept, as the Payments app's override does. It adds no
# access of its own: each branch calls an accept that does its own checks (for the feedback form,
# Frappe's, which requires a valid one-time key).
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
def accept(web_form: str, data: str, web_form_request_key: str | None = None, **kwargs):
	if web_form == FEEDBACK_WEB_FORM:
		from frappe.website.doctype.web_form.web_form import accept as frappe_accept

		return frappe_accept(web_form, data, web_form_request_key=web_form_request_key)

	try:
		from payments.overrides.payment_webform import accept as payments_accept
	except ImportError:
		from frappe.website.doctype.web_form.web_form import accept as frappe_accept

		return frappe_accept(web_form, data, web_form_request_key=web_form_request_key)

	return payments_accept(
		web_form, data, docname=kwargs.get("docname"), for_payment=kwargs.get("for_payment", False)
	)
