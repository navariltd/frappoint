"""The services sample: a small spa's catalogue, rooms, therapists, shifts and a week of bookings."""

from contextlib import contextmanager
from unittest.mock import patch

import frappe
from frappe.utils import add_days, getdate

from frappoint.sample_data import tracker

SHIFT_MODULE = (
	"frappoint.frappoint.doctype.service_provider_shift_assignment.service_provider_shift_assignment"
)

UNIT_TYPE = "Sample Treatment Room"
ITEM_GROUP = "Sample Spa Treatments"
SHIFT = "Sample Spa Day"

# (service, minutes, price, item code, description)
SERVICES = (
	("Sample Swedish Massage", 60, 4500, "FSAMPLE-SWEDISH-MASSAGE", "A full-body relaxing massage."),
	("Sample Deep Tissue Massage", 90, 6500, "FSAMPLE-DEEP-TISSUE", "Firm pressure for tired muscles."),
	("Sample Hydra Facial", 60, 5000, "FSAMPLE-HYDRA-FACIAL", "Cleanse, exfoliate and hydrate."),
	("Sample Manicure", 45, 2000, "FSAMPLE-MANICURE", "Shape, cuticle care and polish."),
)
ROOMS = ("Sample Treatment Room 1", "Sample Treatment Room 2", "Sample Treatment Room 3")
# (first name, last name, gender, services by index)
THERAPISTS = (
	("Amina", "Wanjiru", "Female", (0, 1, 2)),
	("Brian", "Otieno", "Male", (0, 1)),
	("Cynthia", "Mutua", "Female", (2, 3)),
)
CUSTOMERS = (
	("Sample Joyce Akinyi", "joyce.akinyi@example.com", "+254700100201"),
	("Sample David Kamau", "david.kamau@example.com", "+254700100202"),
	("Sample Emily Clarke", "emily.clarke@example.com", "+447700900123"),
	("Sample Hassan Ali", "hassan.ali@example.com", "+254700100204"),
)
BOOKING_DAYS = 7


def _uom() -> str:
	return "Nos" if frappe.db.exists("UOM", "Nos") else frappe.db.get_value("UOM", {}, "name")


def ensure_item_group(name: str) -> str:
	if not frappe.db.exists("Item Group", name):
		frappe.get_doc(
			{"doctype": "Item Group", "item_group_name": name, "parent_item_group": "All Item Groups"}
		).insert(ignore_permissions=True)
	return name


def ensure_item(code: str, name: str, group: str, company: str, income_account: str | None, rate=0) -> str:
	if not frappe.db.exists("Item", code):
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": code,
				"item_name": name,
				"item_group": group,
				"stock_uom": _uom(),
				"is_stock_item": 0,
				"is_sales_item": 1,
				"standard_rate": rate,
				"item_defaults": [{"company": company, "income_account": income_account}]
				if income_account
				else [],
			}
		).insert(ignore_permissions=True)
	return code


def generate(company: str, progress=None) -> dict:
	"""The spa's catalogue and a week of bookings in `company`. Returns what it made."""
	from frappoint.sample_data.company import account

	currency = frappe.db.get_value("Company", company, "default_currency")
	income = frappe.db.get_value("Company", company, "default_income_account") or account(
		company, root_type="Income"
	)
	ensure_item_group(ITEM_GROUP)
	if not frappe.db.exists("Service Unit Type", UNIT_TYPE):
		frappe.get_doc(
			{
				"doctype": "Service Unit Type",
				"__newname": UNIT_TYPE,
				"company": company,
				"allow_appointments": 1,
			}
		).insert(ignore_permissions=True)
	for room in ROOMS:
		if not frappe.db.exists("Service Unit", room):
			frappe.get_doc(
				{
					"doctype": "Service Unit",
					"unit_name": room,
					"unit_type": UNIT_TYPE,
					"company": company,
					"capacity": 1,
					"allow_appointments": 1,
				}
			).insert(ignore_permissions=True)

	services = []
	for name, minutes, price, item, description in SERVICES:
		ensure_item(item, name.replace("Sample ", ""), ITEM_GROUP, company, income, price)
		if not frappe.db.exists("Service Type", name):
			frappe.get_doc(
				{
					"doctype": "Service Type",
					"appointment_type": name,
					"item": item,
					"company": company,
					"default_duration_in_minutes": minutes,
					"max_clients_per_slot": 1,
					"min_guests": 1,
					"max_guests": 1,
					"short_description": description,
					"service_unit_types": [{"service_unit_type": UNIT_TYPE}],
					"prices": [
						{
							"price_name": f"{minutes} Minutes",
							"currency": currency,
							"amount": price,
							"duration": minutes,
							"pricing_model": "Per Booking",
						}
					],
				}
			).insert(ignore_permissions=True)
		services.append(name)

	if not frappe.db.exists("Service Provider Shift Type", SHIFT):
		frappe.get_doc(
			{
				"doctype": "Service Provider Shift Type",
				"__newname": SHIFT,
				"start_time": "09:00:00",
				"end_time": "18:00:00",
				"break_start_time": "13:00:00",
				"break_end_time": "14:00:00",
			}
		).insert(ignore_permissions=True)

	today = getdate()
	providers = []
	for index, (first, last, gender, offered) in enumerate(THERAPISTS):
		provider = frappe.db.get_value(
			"Service Provider", {"first_name": first, "last_name": f"{last} (Sample)", "company": company}
		)
		if not provider:
			provider = (
				frappe.get_doc(
					{
						"doctype": "Service Provider",
						"first_name": first,
						"last_name": f"{last} (Sample)",
						"gender": gender if frappe.db.exists("Gender", gender) else None,
						"company": company,
						"active": 1,
						"services": [
							{"service_type": services[i], "default": int(i == offered[0])} for i in offered
						],
					}
				)
				.insert(ignore_permissions=True)
				.name
			)
		shift = frappe.get_doc(
			{
				"doctype": "Service Provider Shift Assignment",
				"provider": provider,
				"shift_type": SHIFT,
				"company": company,
				"start_date": today,
				"end_date": add_days(today, 60),
				"repeat_type": "Weekly",
				"service_unit": ROOMS[index % len(ROOMS)],
				**{
					day: 1
					for day in ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
				},
			}
		)
		shift.insert(ignore_permissions=True)
		# The shift would queue its availability refresh; it is worked out below instead, so a
		# worker doesn't wait on this job's locks to do the same.
		with patch(f"{SHIFT_MODULE}.enqueue_targeted_counter_refresh"):
			shift.submit()
		providers.append(provider)
	# The shifts queue their availability; the sample books now, so it is worked out here.
	from frappoint.frappoint.services.availability_projector import refresh_targeted_counters

	for index, provider in enumerate(providers):
		refresh_targeted_counters(
			start_date=str(today),
			end_date=str(add_days(today, BOOKING_DAYS + 1)),
			provider=provider,
			service_unit=ROOMS[index % len(ROOMS)],
		)
	customers = [ensure_customer(name, email, phone) for name, email, phone in CUSTOMERS]
	with working_in(company):
		appointments = book_week(services, customers, currency, progress)
	return {
		"services": services,
		"providers": providers,
		"rooms": list(ROOMS),
		"customers": customers,
		"appointments": appointments,
		"currency": currency,
	}


def ensure_customer(name: str, email: str | None = None, phone: str | None = None) -> str:
	if not frappe.db.exists("Customer", name):
		frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": name,
				"customer_type": "Individual",
				"customer_group": frappe.db.get_value("Customer Group", {"is_group": 0}, "name"),
				"territory": frappe.db.get_value("Territory", {"is_group": 0}, "name"),
				"email_id": email,
				"mobile_no": phone,
			}
		).insert(ignore_permissions=True)
	return name


@contextmanager
def working_in(company: str):
	"""The desk fills a new booking's and appointment's company from the user's default company.
	The sample's belong to the sample company, so it is the default while the sample books; the
	user's own default comes back after. The default is a setting, not sample data: not logged."""
	user = frappe.session.user
	previous = frappe.db.get_value("DefaultValue", {"parent": user, "defkey": "company"}, "defvalue")

	def set_default(value):
		recording = frappe.flags.get(tracker.FLAG)
		frappe.flags[tracker.FLAG] = False
		try:
			if value:
				frappe.defaults.set_user_default("company", value, user)
			else:
				frappe.defaults.clear_user_default("company", user)
		finally:
			frappe.flags[tracker.FLAG] = recording

	set_default(company)
	try:
		yield
	finally:
		set_default(previous)


def book_week(services: list[str], customers: list[str], currency: str, progress=None) -> list[str]:
	"""A week of bookings through the booking desk's own steps: a draft booking, an appointment on
	a free slot, then a payment at the desk for most of them."""
	from frappoint.frappoint.api import booking_desk
	from frappoint.frappoint.api.slot_availability import get_available_time_slots

	made = []
	today = getdate()
	for day_offset in range(1, BOOKING_DAYS + 1):
		day = add_days(today, day_offset)
		# Two or three bookings a day, at different times of day.
		for slot_index, hour_pick in enumerate((0, 6, 12)[: 2 + day_offset % 2]):
			service = services[(day_offset + slot_index) % len(services)]
			customer = customers[(day_offset * 3 + slot_index) % len(customers)]
			days = get_available_time_slots(service_type=service, date=str(day)) or []
			slots = days[0]["slots"] if days else []
			if not slots:
				continue
			slot = slots[min(hour_pick * 3, len(slots) - 1)]
			provider = slot["providers"][0]
			price = frappe.get_all(
				"Service Type Price",
				filters={"parent": service},
				fields=["price_name", "amount", "duration", "pricing_model"],
				limit=1,
			)[0]
			full_name = frappe.db.get_value("Customer", customer, "customer_name").replace("Sample ", "")
			booking = booking_desk.create_draft_service_booking(
				customer={"customer": customer, "fullName": full_name},
				items=[
					{
						"serviceType": service,
						"quantity": 1,
						"priceId": price.price_name,
						"rate": price.amount,
						"pricingModel": price.pricing_model,
						"duration": price.duration,
						"currency": currency,
					}
				],
				booked_by=frappe.session.user,
			)
			booking_id = booking.get("name") or booking.get("bookingId") or booking.get("id")
			result = booking_desk.upsert_draft_service_appointment(
				booking_id=booking_id,
				assignment={
					"serviceType": service,
					"date": str(day),
					"guest": {"fullName": full_name},
					"service": {
						"priceId": price.price_name,
						"price": price.amount,
						"duration": price.duration,
					},
					"slot": {
						"startTime": slot["start_time"],
						"endTime": slot["end_time"],
						"provider": provider["provider"],
						"serviceUnit": provider["service_unit"],
						"providers": slot["providers"],
					},
				},
			)
			made.append(result["appointment"]["name"])
			if progress:
				progress(f"Booked {service} on {day} at {slot['start_time']}")
			# Most are paid at the desk and confirmed; some wait for payment.
			if (day_offset + slot_index) % 4:
				outstanding = frappe.db.get_value("Service Booking", booking_id, "outstanding_amount")
				booking_desk.record_manual_checkout_payment(
					booking_id,
					outstanding,
					mode_of_payment=frappe.db.get_value("Mode of Payment", {"type": "Cash", "enabled": 1}),
				)
	return made
