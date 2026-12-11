"""The hotel sample: a 20-room hotel that has traded for two weeks.

`setup` makes the property and what it sells: three room types and their rooms, items and charge
codes, VAT, a rate plan priced by a season, policies, payment methods, house accounts and guests.

`simulate` then lives the last two weeks day by day through the desk's own services, at each
day's time (clock.at): stays are booked ahead and confirmed, a few cancel or don't arrive; each
day the cashier opens a shift, guests pay, settle and check out, rooms are cleaned, arrivals get
a room and check in, in-house guests are charged for dinner, drinks and laundry, the shift closes
and night audit posts the rooms and moves the date. Today ends with arrivals still due, guests in
house, wake-up calls booked, lost property in the store and an incident or two, ready to work.

Everything is seeded, so the same site gets the same hotel.
"""

import random
from datetime import datetime, time, timedelta
from unittest.mock import patch

import frappe
from frappe.utils import add_days, cint, flt, getdate

from frappoint.sample_data import clock
from frappoint.sample_data.company import account, new_account
from frappoint.sample_data.services import ITEM_GROUP as SPA_GROUP
from frappoint.sample_data.services import ensure_customer, ensure_item, ensure_item_group

CODE = "SAMPLE"
PROPERTY_NAME = "Sample Lakeside Hotel"
HISTORY_DAYS = 14
FUTURE_DAYS = 21
TARGET_OCCUPANCY = 0.7
SEED = 20261129

# (code, name, rooms, max adults, max children, max occupancy, weekday rate, weekend rate)
ROOM_TYPES = (
	("STD", "Standard Room", 10, 2, 1, 3, 9000, 11000),
	("DLX", "Deluxe Lake View", 6, 2, 2, 4, 14000, 16500),
	("STE", "Garden Suite", 4, 3, 2, 4, 22000, 25000),
)
ROOMS_GROUP = "Sample Rooms"
FOOD_GROUP = "Sample Food and Beverage"
LAUNDRY_GROUP = "Sample Laundry"
FEES_GROUP = "Sample Hotel Fees"
# (item code, name, group, rate)
ITEMS = (
	("FSAMPLE-ROOM-NIGHT", "Room Night", ROOMS_GROUP, 0),
	("FSAMPLE-BREAKFAST", "Breakfast Buffet", FOOD_GROUP, 1500),
	("FSAMPLE-LUNCH", "Lunch", FOOD_GROUP, 1800),
	("FSAMPLE-DINNER", "Dinner", FOOD_GROUP, 2800),
	("FSAMPLE-SODA", "Soft Drink", FOOD_GROUP, 250),
	("FSAMPLE-WATER", "Mineral Water", FOOD_GROUP, 150),
	("FSAMPLE-WINE", "House Wine (Glass)", FOOD_GROUP, 900),
	("FSAMPLE-LAUNDRY", "Laundry (per piece)", LAUNDRY_GROUP, 300),
	("FSAMPLE-POLICY-FEE", "Cancellation and No-show Fee", FEES_GROUP, 0),
	("FSAMPLE-RELOCATION", "Guest Relocation", FEES_GROUP, 0),
)
EXTRAS = (
	("FSAMPLE-DINNER", 1),
	("FSAMPLE-WINE", 2),
	("FSAMPLE-SODA", 2),
	("FSAMPLE-WATER", 2),
	("FSAMPLE-LAUNDRY", 4),
)
CASH, CARD = "Sample Cash", "Sample Card"
FIRST_NAMES = (
	"Wanjiku",
	"Otieno",
	"Achieng",
	"Kamau",
	"Njeri",
	"Mutua",
	"Chebet",
	"Kiprono",
	"Halima",
	"Baraka",
	"Faith",
	"Kevin",
	"Mercy",
	"Samuel",
	"Grace",
	"Daniel",
	"Lucy",
	"Joseph",
	"Amani",
	"Zawadi",
	"Lukas",
	"Sophie",
	"Ravi",
	"Mei",
	"Thomas",
	"Aisha",
	"Pedro",
	"Hannah",
	"Omar",
	"Ingrid",
)
LAST_NAMES = (
	"Kamau",
	"Odhiambo",
	"Wambui",
	"Kiptoo",
	"Mwangi",
	"Njoroge",
	"Ouma",
	"Langat",
	"Abdi",
	"Atieno",
	"Becker",
	"Martin",
	"Patel",
	"Chen",
	"Müller",
	"Mohamed",
	"Silva",
	"Schmidt",
	"Hassan",
	"Larsen",
)


def _progress(progress, message):
	if progress:
		progress(message)


# --------------------------------------------------------------------------- setup


def setup(company: str, progress=None) -> str:
	"""The sample property and everything it sells. Returns the property."""
	currency = frappe.db.get_value("Company", company, "default_currency")
	income = frappe.db.get_value("Company", company, "default_income_account") or account(
		company, root_type="Income"
	)
	cost_center = frappe.db.get_value("Company", company, "cost_center")
	for group in (ROOMS_GROUP, FOOD_GROUP, LAUNDRY_GROUP, FEES_GROUP, SPA_GROUP):
		ensure_item_group(group)
	for code, name, group, rate in ITEMS:
		ensure_item(code, name, group, company, income, rate)

	_code("FSROOM", "Room", item="FSAMPLE-ROOM-NIGHT", is_room_revenue=1, print_group="Accommodation")
	_code("FSFNB", "Food and drink", item_group=FOOD_GROUP, print_group="Food and Beverage")
	_code("FSLAUNDRY", "Laundry", item_group=LAUNDRY_GROUP, print_group="Laundry")
	_code("FSSPA", "Spa treatments", item_group=SPA_GROUP, print_group="Spa")
	_code("FSFEE", "Policy fees", item="FSAMPLE-POLICY-FEE", print_group="Fees")
	# Compensation covers every item group; a site may have such a code already.
	compensation = frappe.db.get_value(
		"Charge Code",
		{
			"transaction_type": "Allowance",
			"item_group": "All Item Groups",
			"item": ["is", "not set"],
			"is_active": 1,
		},
		"name",
	) or _code(
		"FSCOMP",
		"Compensation",
		transaction_type="Allowance",
		item_group="All Item Groups",
		print_group="Compensation",
		allow_manual_posting=0,
	)
	_code("FSRELOC", "Guest relocation", transaction_type="Paid-out", item="FSAMPLE-RELOCATION")

	cash = account(company, account_type="Cash")
	bank = account(company, account_type="Bank") or new_account(
		company, "Sample Bank", "Bank", account_type="Bank", root_type="Asset"
	)
	_mode(CASH, "Cash", company, cash)
	_mode(CARD, "Bank", company, bank)
	_code("FSCASH", "Cash", transaction_type="Payment", mode_of_payment=CASH)
	_code("FSCARD", "Card", transaction_type="Payment", mode_of_payment=CARD)

	vat = new_account(company, "Sample VAT", "Tax", account_type="Tax", root_type="Liability", tax_rate=16)
	template = _tax_template(company, vat)
	over_short = new_account(
		company, "Sample Cash Over and Short", None, root_type="Expense", account_type="Expense Account"
	)
	walk_in = ensure_customer("Sample Walk-in Guest")

	prop = frappe.get_doc(
		{
			"doctype": "Hotel Property",
			"property_name": PROPERTY_NAME,
			"property_code": CODE,
			"company": company,
			"currency": currency,
			"time_zone": frappe.db.get_single_value("System Settings", "time_zone") or "Africa/Nairobi",
			"check_in_time": "14:00:00",
			"check_out_time": "10:00:00",
			"turnover_minutes": 60,
			"address": "Moi South Lake Road, Naivasha",
			"phone": "+254 700 000 000",
			"email": "frontdesk@sample-lakeside.example.com",
			"default_cost_center": cost_center,
			"walk_in_customer": walk_in,
			"cash_over_short_account": over_short,
			"sales_taxes_template": template,
			"prices_include_tax": 1,
			"policy_fee_charge_code": "FSFEE",
			"compensation_charge_code": compensation,
			"lost_and_found_retention_days": 90,
			"post_stay_window_days": 3,
		}
	).insert(ignore_permissions=True)

	for block, (code, name, rooms, adults, children, occupancy, _weekday, _weekend) in enumerate(
		ROOM_TYPES, 1
	):
		room_type = frappe.get_doc(
			{
				"doctype": "Room Type",
				"property": prop.name,
				"room_type_name": name,
				"code": code,
				"base_adults": 2,
				"max_adults": adults,
				"max_children": children,
				"max_occupancy": occupancy,
				"overbooking_limit": 1 if code == "DLX" else 0,
			}
		).insert(ignore_permissions=True)
		for number in range(1, rooms + 1):
			frappe.get_doc(
				{
					"doctype": "Hotel Room",
					"property": prop.name,
					"room_number": str(block * 100 + number),
					"room_type": room_type.name,
					"floor": block,
				}
			).insert(ignore_permissions=True)

	policies = {
		"cancellation_policy": _policy(
			prop.name,
			"Cancellation",
			"Free until 48 hours",
			free_until_hours_before_arrival=48,
			fee_type="First Night",
		),
		"deposit_policy": _policy(prop.name, "Deposit", "No deposit", deposit_type="None"),
		"no_show_policy": _policy(prop.name, "No-show", "First night", fee_type="First Night"),
	}
	plan = frappe.get_doc(
		{
			"doctype": "Rate Plan",
			"property": prop.name,
			"rate_plan_name": "Best Available Rate",
			"rate_plan_code": "BAR",
			"rate_basis": "Night",
			"currency": currency,
			"tax_inclusive": 1,
			"room_charge_code": "FSROOM",
			"description": "Room only, best rate of the day.",
			**policies,
		}
	)
	plan.insert(ignore_permissions=True)
	_season(prop.name, plan.name)

	from frappoint.vuna_hospitality.services import house_accounts

	house_accounts.create(prop.name, "Staff Meals", notes="Meals for staff on duty.")
	relocation = house_accounts.create(
		prop.name, "Guest relocation costs", notes="What walking a guest to a partner hotel costs."
	)
	prop.reload()
	prop.relocation_house_account = relocation
	prop.relocation_charge_code = "FSRELOC"
	prop.save(ignore_permissions=True)
	_progress(progress, f"Set up {PROPERTY_NAME}: {sum(row[2] for row in ROOM_TYPES)} rooms")
	return prop.name


def _code(code: str, description: str, **values) -> str:
	if not frappe.db.exists("Charge Code", code):
		frappe.get_doc(
			{
				"doctype": "Charge Code",
				"code": code,
				"description": description,
				"transaction_type": values.pop("transaction_type", "Revenue"),
				"allow_manual_posting": values.pop("allow_manual_posting", 1),
				**values,
			}
		).insert(ignore_permissions=True)
	return code


def _mode(name: str, mode_type: str, company: str, ledger: str) -> str:
	if not frappe.db.exists("Mode of Payment", name):
		frappe.get_doc(
			{
				"doctype": "Mode of Payment",
				"mode_of_payment": name,
				"type": mode_type,
				"enabled": 1,
				"accounts": [{"company": company, "default_account": ledger}],
			}
		).insert(ignore_permissions=True)
	return name


def _tax_template(company: str, vat: str) -> str:
	title = "Sample VAT 16%"
	name = frappe.db.get_value("Sales Taxes and Charges Template", {"title": title, "company": company})
	if name:
		return name
	return (
		frappe.get_doc(
			{
				"doctype": "Sales Taxes and Charges Template",
				"title": title,
				"company": company,
				"taxes": [
					{
						"charge_type": "On Net Total",
						"account_head": vat,
						"description": "VAT 16%",
						"rate": 16,
						"included_in_print_rate": 1,
					}
				],
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


def _policy(property_name: str, policy_type: str, name: str, **values) -> str:
	return (
		frappe.get_doc(
			{
				"doctype": "Hotel Policy",
				"property": property_name,
				"policy_name": name,
				"policy_type": policy_type,
				"is_active": 1,
				**values,
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


def _season(property_name: str, plan: str) -> None:
	from frappoint.vuna_hospitality.services.rates import generate_from_season

	today = getdate()
	season = frappe.get_doc(
		{
			"doctype": "Rate Season",
			"property": property_name,
			"season_name": "Sample Season",
			"rate_plan": plan,
			"from_date": add_days(today, -HISTORY_DAYS - 1),
			"to_date": add_days(today, FUTURE_DAYS + 30),
			"rates": [
				{"room_type": f"{property_name}-{code}", "weekday_rate": weekday, "weekend_rate": weekend}
				for code, _name, _rooms, _a, _c, _o, weekday, weekend in ROOM_TYPES
			],
		}
	).insert(ignore_permissions=True)
	generate_from_season(season.name)


def make_guests(count: int = 40) -> list[str]:
	rng = random.Random(SEED)
	guests = []
	for index in range(count):
		first = FIRST_NAMES[index % len(FIRST_NAMES)]
		last = LAST_NAMES[(index * 7 + rng.randrange(len(LAST_NAMES))) % len(LAST_NAMES)]
		email = f"{first}.{last}.{index}".lower().replace("ü", "u") + "@example.com"
		existing = frappe.db.get_value("Guest Profile", {"email": email}, "name")
		guests.append(
			existing
			or frappe.get_doc(
				{
					"doctype": "Guest Profile",
					"first_name": first,
					"last_name": last,
					"email": email,
					"mobile_no": f"+2547{rng.randrange(10**7, 10**8)}",
				}
			)
			.insert(ignore_permissions=True)
			.name
		)
	return guests


# --------------------------------------------------------------------------- the booking plan


def plan_stays(start, end) -> list[dict]:
	"""Stays arriving from `start` until `end`, filling each room type to about the target
	occupancy. Each says when it was booked, and whether it cancels or doesn't arrive."""
	rng = random.Random(SEED)
	nights_total = (end - start).days + 4
	stays = []
	for code, _name, rooms, max_adults, _c, _o, _w, _we in ROOM_TYPES:
		occupied = [0] * nights_total
		for day in range((end - start).days):
			arrival = add_days(start, day)
			# Arrivals today: enough to bring tonight up to the target, give or take.
			want = round(rooms * TARGET_OCCUPANCY) - occupied[day] + rng.choice((-1, 0, 0, 1))
			for _index in range(max(want, 0)):
				nights = rng.choice((1, 2, 2, 3, 3, 4, 5))
				if any(occupied[day + n] >= rooms for n in range(nights) if day + n < nights_total):
					nights = 1
					if occupied[day] >= rooms:
						break
				for n in range(nights):
					if day + n < nights_total:
						occupied[day + n] += 1
				fate = rng.random()
				stays.append(
					{
						"room_type": code,
						"arrival": arrival,
						"nights": nights,
						"adults": rng.choice((1, 2, 2, min(2, max_adults))),
						"booked": add_days(arrival, -rng.choice((0, 1, 2, 3, 5, 7, 10, 14))),
						"cancel": 0.02 < fate < 0.08,
						"no_show": fate <= 0.02,
					}
				)
	return sorted(stays, key=lambda stay: (stay["booked"], stay["arrival"]))


# --------------------------------------------------------------------------- living the days


def simulate(property_name: str, progress=None) -> dict:
	"""Two weeks of trading up to today, through the desk's services. Returns counts."""
	from frappoint.vuna_hospitality.services import reservations

	today = getdate()
	start = add_days(today, -HISTORY_DAYS)
	frappe.db.set_value("Hotel Property", property_name, "business_date", start)
	guests = make_guests()
	plan = plan_stays(start, add_days(today, FUTURE_DAYS))
	source = (reservations.booking_sources() or [None])[0] or _booking_source()
	counts = {"booked": 0, "cancelled": 0, "checked_in": 0, "checked_out": 0, "audits": 0}
	rng = random.Random(SEED + 1)
	pending = list(plan)
	for offset in range(HISTORY_DAYS + 1):
		day = add_days(start, offset)
		last = day == today
		# Bookings made by today: those booked on or before this day (the first day takes the
		# ones booked earlier).
		due = [stay for stay in pending if stay["booked"] <= day]
		pending = [stay for stay in pending if stay["booked"] > day]
		with clock.at(datetime.combine(day, time(9, 15))):
			for index, stay in enumerate(due):
				stay["name"] = _book(
					property_name, stay, guests[(counts["booked"] + index) % len(guests)], source
				)
			counts["booked"] += len(due)
		_cancel_some(property_name, day, plan, counts)
		with clock.at(datetime.combine(day, time(7, 30))):
			shift = _open_shift(property_name)
		with clock.at(datetime.combine(day, time(9, 45))):
			counts["checked_out"] += _check_outs(property_name, day, rng, leave=2 if last else 0)
		with clock.at(datetime.combine(day, time(11, 30))):
			_clean_rooms(property_name)
		with clock.at(datetime.combine(day, time(14, 40))):
			counts["checked_in"] += _check_ins(property_name, day, plan, leave=3 if last else 0)
		with clock.at(datetime.combine(day, time(19, 30))):
			_charge_extras(property_name, rng)
		if last:
			break
		with clock.at(datetime.combine(day, time(22, 45))):
			_close_shift(shift)
		with clock.at(datetime.combine(day, time(23, 30))):
			_night_audit(property_name, plan, day)
		counts["audits"] += 1
		_progress(progress, f"Lived {frappe.format(day, 'Date')}: {counts['checked_in']} check-ins so far")
	return counts


def _booking_source() -> str:
	if not frappe.db.exists("UTM Source", "Sample Website"):
		frappe.get_doc({"doctype": "UTM Source", "name": "Sample Website"}).insert(ignore_permissions=True)
	return "Sample Website"


def _book(property_name: str, stay: dict, guest: str, source: str) -> str | None:
	from frappoint.vuna_hospitality.services import reservations
	from frappoint.vuna_hospitality.services.inventory import InventoryUnavailableError

	arrival = stay["arrival"]
	try:
		summary = reservations.hold(
			property_name,
			[
				{
					"room_type": f"{property_name}-{stay['room_type']}",
					"rate_plan": f"{property_name}-BAR",
					"arrival": arrival,
					"departure": add_days(arrival, stay["nights"]),
					"lead_guest": guest,
					"adults": stay["adults"],
				}
			],
			booking_details={"booking_source": source, "booker_guest_profile": guest},
		)
	except InventoryUnavailableError:
		frappe.clear_last_message()
		return None
	name = summary["created"][0]
	reservations.confirm(name)
	return name


def _cancel_some(property_name: str, day, plan: list[dict], counts: dict) -> None:
	"""Guests who cancel, two days before they were due."""
	from frappoint.vuna_hospitality.services import reservations

	with clock.at(datetime.combine(day, time(12, 10))):
		for stay in plan:
			if stay.get("name") and stay["cancel"] and add_days(stay["arrival"], -2) == day:
				reservations.cancel(stay["name"], "Plans changed")
				stay["name"] = None
				counts["cancelled"] += 1


def _open_shift(property_name: str) -> str:
	from frappoint.vuna_hospitality.services import cashiering

	return cashiering.current_shift(property_name) or cashiering.open_shift(property_name, opening_float=5000)


def _close_shift(shift: str) -> None:
	from frappoint.vuna_hospitality.services import cashiering
	from frappoint.vuna_hospitality.services.money import from_minor

	currency = frappe.db.get_value("Cashier Shift", shift, "currency")
	counted = {
		mode: from_minor(amount, currency) for mode, amount in cashiering.expected_totals(shift).items()
	}
	cashiering.close_shift(shift, counted)
	cashiering.review_shift(shift, notes="Counted and banked")


def _stays(property_name: str, **filters) -> list[str]:
	return frappe.get_all(
		"Stay Reservation", filters={"property": property_name, **filters}, pluck="name", order_by="name asc"
	)


def _check_outs(property_name: str, day, rng, leave: int = 0) -> int:
	"""Departures pay what they owe, settle and leave. `leave` of them are still to come."""
	from frappoint.vuna_hospitality.services import cashiering, folio, front_desk, settlement

	departing = _stays(property_name, status=["in", ("In House", "Due Out")], departure_date=["<=", day])
	if leave:
		departing = departing[:-leave] if len(departing) > leave else []
	for stay in departing:
		for folio_name in folio.stay_folios(stay, folio.POSTABLE_STATUSES):
			balance = flt(frappe.db.get_value("Guest Folio", folio_name, "balance"))
			if balance > 0:
				cashiering.take_payment(
					property_name,
					[{"folio": folio_name, "amount": balance}],
					mode_of_payment=CARD if rng.random() < 0.6 else CASH,
				)
		front_desk.check_out(stay)
		for folio_name in folio.stay_folios(stay):
			if frappe.db.get_value(
				"Guest Folio", folio_name, "status"
			) in folio.POSTABLE_STATUSES and folio.has_billable_activity(folio_name):
				settlement.settle(folio_name)
	return len(departing)


def _clean_rooms(property_name: str) -> None:
	from frappoint.vuna_hospitality.services import housekeeping

	for task in frappe.get_all(
		"Housekeeping Task",
		filters={"property": property_name, "status": ["in", housekeeping.ACTIVE_STATUSES]},
		pluck="name",
	):
		housekeeping.finish(task, notes="Sample clean")


def _check_ins(property_name: str, day, plan: list[dict], leave: int = 0) -> int:
	"""Arrivals get the first free, ready room of their type and check in. Planned no-shows don't
	come; `leave` of them are still on their way."""
	from frappoint.vuna_hospitality.services import front_desk

	no_shows = {stay.get("name") for stay in plan if stay["no_show"]}
	arriving = [
		stay
		for stay in _stays(property_name, status=["in", ("Confirmed", "Due In")], arrival_date=day)
		if stay not in no_shows
	]
	if leave:
		arriving = arriving[:-leave] if len(arriving) > leave else []
	done = 0
	for stay in arriving:
		rooms = [
			room for room in front_desk.get_assignable_rooms(stay) if room["available"] and room["ready"]
		]
		if not rooms:
			continue
		front_desk.assign_room(stay, rooms[0]["name"])
		for guest in frappe.get_all("Stay Guest", filters={"stay_reservation": stay}, pluck="name"):
			front_desk.register_guest(guest, arrived_from="Nairobi")
		front_desk.check_in(stay)
		done += 1
	return done


def _charge_extras(property_name: str, rng) -> None:
	"""Dinner, drinks and laundry for about half the in-house guests."""
	from frappoint.vuna_hospitality.services import folio

	for stay in _stays(property_name, status=["in", ("In House", "Due Out")]):
		if rng.random() > 0.5:
			continue
		target = folio.postable_stay_folio(stay)
		for item, most in rng.sample(EXTRAS, k=rng.choice((1, 2))):
			folio.post_manual_charge(target, item, quantity=rng.randint(1, most))


def _night_audit(property_name: str, plan: list[dict], day) -> None:
	"""Night audit, run here rather than queued. Arrivals that never came are no-shows."""
	from frappoint.vuna_hospitality.services import audit_checks, night_audit

	checks = audit_checks.precheck(property_name, day)
	overrides = {
		check["key"]: "Sample hotel: guests who didn't arrive are no-shows."
		for check in audit_checks.blocking(checks)
		if check["key"] == audit_checks.ARRIVALS
	}
	with patch.object(frappe, "enqueue"):
		run = night_audit.start_night_audit(property_name, overrides)
	status = night_audit.execute_run(run)
	if status != "Completed":
		frappe.throw(
			frappe._("Night audit of the sample hotel stopped on {0}: {1}").format(
				frappe.format(day, "Date"), frappe.db.get_value("Night Audit Run", run, "error")
			)
		)


# --------------------------------------------------------------------------- today at the desk


def front_office(property_name: str, progress=None) -> None:
	"""Wake-up calls, lost property and incidents for today's desk."""
	from frappoint.vuna_hospitality.services import incidents, lost_and_found, wake_up_calls

	today = getdate()
	in_house = _stays(property_name, status=["in", ("In House", "Due Out")])
	with clock.at(datetime.combine(today, time(20, 0))):
		for index, stay in enumerate(in_house[:3]):
			departure = getdate(frappe.db.get_value("Stay Reservation", stay, "departure_date"))
			if add_days(today, 1) <= departure:
				wake_up_calls.schedule(
					stay,
					datetime.combine(add_days(today, 1), time(6, 15 + index * 15)),
					wake_up_calls.DAILY if index == 0 else wake_up_calls.ONCE,
					notes="Coffee with the call" if index == 0 else None,
				)
		left = _stays(property_name, status="Checked Out")
		lost_and_found.log_item(
			property_name,
			"Black phone charger",
			"Front office store, shelf A",
			category="Electronics",
			found_location="Room 104",
			found_by_name="Housekeeping",
			stay=left[-1] if left else None,
		)
		lost_and_found.log_item(
			property_name,
			"Silver bracelet",
			"Front office safe",
			category="Jewellery and Watches",
			found_location="Pool deck",
		)
		glasses = lost_and_found.log_item(
			property_name,
			"Sunglasses in a brown case",
			"Front office store, shelf B",
			category="Other",
			found_location="Restaurant",
		)
		lost_and_found.claim(glasses, "Sophie Martin", "Described the case and the scratch on the lens")
		if in_house:
			stay = in_house[0]
			incident = incidents.report(
				property_name,
				"Hot water ran cold in the morning",
				"Service Failure",
				severity="Medium",
				stay=stay,
				description="The guest's shower ran cold at 07:00; maintenance reset the boiler.",
			)
			incidents.add_update(incident, "Maintenance reset the boiler; water is hot again.")
			charge = frappe.db.get_value(
				"Folio Transaction",
				{
					"stay_reservation": stay,
					"transaction_type": "Revenue",
					"direction": "Debit",
					"docstatus": 1,
					"sales_invoice": ["is", "not set"],
					"reverses": ["is", "not set"],
				},
				["name", "gross_amount"],
				# A room night if there is one, else the largest charge; never more than it charged.
				order_by="is_room_revenue desc, gross_amount desc",
				as_dict=True,
			)
			if charge:
				incidents.compensate(
					incident, charge.name, min(1500, flt(charge.gross_amount)), "Cold shower"
				)
		incidents.report(property_name, "Breakfast eggs served cold", "Complaint", severity="Low")
	_progress(progress, "Front office: wake-up calls, lost property and incidents")
