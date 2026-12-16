"""Test endpoints for the Playwright UI tests (`bench run-ui-tests frappoint`).

They only answer in test mode, or on a development server (`bench start`) with `allow_tests` on
(Frappe's `whitelist_for_tests`), and only to a System Manager. They work on the sample data
(Settings > Sample Data): Sample Lakeside Hotel and Frappoint Sample Company. Everything a test
makes is removed again by `feedback_cleanup`.
"""

from datetime import timedelta
from urllib.parse import urlparse

import frappe
from frappe import _
from frappe.model.naming import set_new_name
from frappe.tests.utils import whitelist_for_tests
from frappe.utils import now_datetime, random_string
from frappe.utils.password import update_password

from frappoint.frappoint.services import feedback

STAY = "Stay Reservation"
APPOINTMENT = "Service Appointment"
PORTAL_USER = "frappoint.e2e.portal@example.com"


def _only_system_managers() -> None:
	frappe.only_for("System Manager")


def _sample() -> frappe._dict:
	state = frappe._dict(
		{
			field: frappe.db.get_single_value("Sample Data", field)
			for field in ("status", "company", "property")
		}
	)
	if not state or state.status != "Ready" or not state.company:
		frappe.throw(_("Generate the sample data first (Settings > Sample Data)."))
	return state


def _path(url: str) -> str:
	"""The link without its host, so the test opens it on the site it runs against."""
	parsed = urlparse(url)
	return f"{parsed.path}?{parsed.query}"


@whitelist_for_tests()
def feedback_stay_fixture() -> dict:
	"""A checked-out sample stay nobody has rated, and its lead guest's one-time feedback link."""
	_only_system_managers()
	state = _sample()
	if not state.property:
		frappe.throw(_("Generate the sample hotel first."))
	# Leave alone stays that already have a link: someone may be about to use it, and cleanup
	# removes the links of the stays the tests use.
	linked = " ".join(
		frappe.get_all("Web Form Request", filters={"web_form": feedback.WEB_FORM}, pluck="doc_values")
	)
	for stay in frappe.get_all(
		STAY,
		filters={"property": state.property, "status": "Checked Out", "lead_guest": ["is", "set"]},
		fields=["name", "lead_guest", "lead_guest_name"],
		order_by="departure_date desc",
	):
		if f'"{stay.name}"' in linked:
			continue
		url = feedback.feedback_link(STAY, stay.name, guest_profile=stay.lead_guest, source="Email")
		if url:
			return {
				"stay": stay.name,
				"guest_name": stay.lead_guest_name,
				"property_name": frappe.db.get_value("Hotel Property", state.property, "property_name"),
				"link": _path(url),
			}
	frappe.throw(_("Every checked-out sample stay has been rated."))


@whitelist_for_tests()
def feedback_appointment_fixture(for_portal: int = 0) -> dict:
	"""A completed sample appointment, made for the test, and its one-time feedback link.

	A real completed appointment needs a booking, a slot, a check-in and an invoice. The feedback
	tests only need the record, so a submitted sample appointment is copied straight into the
	database as Completed today, without running its booking, payment or message hooks.
	With `for_portal`, the copy belongs to a portal user of the sample customer, whose password
	is returned for the test to log in with.
	"""
	_only_system_managers()
	state = _sample()
	source = frappe.db.get_value(
		APPOINTMENT, {"company": state.company, "docstatus": 1}, "name", order_by="creation asc"
	)
	if not source:
		frappe.throw(_("The services sample has no submitted appointments to copy."))

	ended = now_datetime() - timedelta(minutes=30)
	doc = frappe.copy_doc(frappe.get_doc(APPOINTMENT, source))
	doc.update(
		{
			"status": "Completed",
			"appointment_date": ended.date(),
			"actual_start_time": (ended - timedelta(hours=1)).strftime("%H:%M:%S"),
			"actual_end_time": ended.strftime("%H:%M:%S"),
			# Marked as asked, with no contact details, so the hourly request job never messages it.
			"feedback_requested_on": now_datetime(),
			"email": None,
			"mobile_no": None,
			"docstatus": 1,
		}
	)
	portal = None
	if int(for_portal):
		portal = _portal_user(doc.customer)
		doc.owner = portal["user"]
	set_new_name(doc)
	doc.set_parent_in_children()
	doc.db_insert()
	for child in doc.get_all_children():
		set_new_name(child)
		child.docstatus = 1
		child.db_insert()
	if portal:
		# db_insert stamps the session user as owner; the portal only lists a customer's own.
		frappe.db.set_value(APPOINTMENT, doc.name, "owner", portal["user"], update_modified=False)

	result = {
		"appointment": doc.name,
		"service_type": doc.appointment_type,
		"service_provider": doc.appointment_provider,
		"customer": doc.customer,
	}
	if portal:
		result.update(portal)
	else:
		result["link"] = _path(feedback.feedback_link(APPOINTMENT, doc.name, source="SMS"))
	return result


def _portal_user(customer: str) -> dict:
	"""A website user with the Customer role, added as a Portal User of `customer`."""
	password = random_string(16) + "aA1!"
	if not frappe.db.exists("User", PORTAL_USER):
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": PORTAL_USER,
				"first_name": "E2E",
				"last_name": "Portal",
				"user_type": "Website User",
				"send_welcome_email": 0,
			}
		)
		user.append("roles", {"role": "Customer"})
		user.insert(ignore_permissions=True)
	update_password(PORTAL_USER, password)
	customer_doc = frappe.get_doc("Customer", customer)
	if not any(row.user == PORTAL_USER for row in customer_doc.get("portal_users", [])):
		customer_doc.append("portal_users", {"user": PORTAL_USER})
		customer_doc.save(ignore_permissions=True)
	return {"user": PORTAL_USER, "password": password}


@whitelist_for_tests()
def feedback_cleanup(references=None, appointments=None) -> dict:
	"""Remove what the tests made: feedback and links for `references`, the copied
	`appointments`, and the portal user."""
	_only_system_managers()
	references = frappe.parse_json(references) if isinstance(references, str) else references or []
	appointments = frappe.parse_json(appointments) if isinstance(appointments, str) else appointments or []

	removed = {"feedback": 0, "links": 0, "appointments": 0}
	for reference in {*references, *appointments}:
		for name in frappe.get_all("Guest Feedback", filters={"reference_name": reference}, pluck="name"):
			frappe.delete_doc("Guest Feedback", name, ignore_permissions=True, force=True)
			removed["feedback"] += 1
		for name in frappe.get_all(
			"Web Form Request",
			filters={"web_form": feedback.WEB_FORM, "doc_values": ["like", f'%"{reference}"%']},
			pluck="name",
		):
			frappe.delete_doc("Web Form Request", name, ignore_permissions=True, force=True)
			removed["links"] += 1

	# The copies were written straight to the database; remove them the same way.
	table_fields = frappe.get_meta(APPOINTMENT).get_table_fields()
	for name in appointments:
		if frappe.db.exists(APPOINTMENT, name):
			for field in table_fields:
				frappe.db.delete(field.options, {"parent": name, "parenttype": APPOINTMENT})
			frappe.db.delete(APPOINTMENT, {"name": name})
			removed["appointments"] += 1

	for row in frappe.get_all("Portal User", filters={"user": PORTAL_USER}, fields=["name"]):
		frappe.db.delete("Portal User", {"name": row.name})
	if frappe.db.exists("User", PORTAL_USER):
		frappe.delete_doc("User", PORTAL_USER, ignore_permissions=True, force=True)
	return removed


def prepare_site() -> None:
	"""Get a fresh test site ready for the UI tests. CI runs it once, after `before_tests`:

	    bench --site test_site execute frappoint.tests.ui_test_helpers.prepare_site

	It turns hospitality on and makes the hotel sample (with the services sample) in this process,
	not as a background job. Not whitelisted: only `bench execute` can call it.
	"""
	from frappoint.sample_data import api as sample_data

	settings = frappe.get_single("Hospitality Settings")
	if not settings.enable_hospitality:
		settings.enable_hospitality = 1
		settings.default_company = settings.default_company or frappe.db.get_value("Company", {}, "name")
		settings.save(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep - bench execute; the sample job below reads the saved flag.

	if frappe.db.get_single_value("Sample Data", "status") != "Ready":
		sample_data.run_generation(sample_data.HOTEL)
	if frappe.db.get_single_value("Sample Data", "status") != "Ready":
		message = frappe.db.get_single_value("Sample Data", "message")
		raise RuntimeError(f"Sample data could not be generated: {message}")
	state = _sample()
	print(f"Sample data ready: {state.company}, property {state.property}")
