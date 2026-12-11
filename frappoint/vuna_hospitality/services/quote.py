"""Quote a stay (design §10.7; features F3, F9 and F13).

For each night, in order:

1. the room type must be available (ignoring the overbooking allowance unless a manager overbooks,
   R2-6; `overbookable` says the allowance would cover a sold-out stay);
2. the stay must keep the night's restrictions: closed, closed to arrival or departure, minimum
   and maximum stay, booking lead time (F13). A broken restriction is listed in `restrictions`;
   unless it is overridden it makes the option unavailable, and `overridable` says the
   restrictions are all that stand in the way;
3. the rate plan must have a Room Rate Day for the room type and night;
4. occupancy pricing: extra adults and child bands (F9);
5. package components added to or carved out of the rate (F9);
6. tax on the stay, computed by ERPNext for display (F9);
7. per-night lines and a stay total are returned.

Group-block allotment (part of step 1) comes with group blocks in a later release. A quote reads
only: it never creates, locks or stores anything, and the same inputs and master data always give
the same quote. Amounts are summed in integer minor units. Each night carries its components,
which a hold snapshots onto the stay.
"""

from dataclasses import asdict, dataclass, field
from datetime import date, timedelta

import frappe
from frappe import _
from frappe.utils import cint, getdate

from frappoint.vuna_hospitality.services.inventory import nights_between, peek_rows
from frappoint.vuna_hospitality.services.money import from_minor, to_minor
from frappoint.vuna_hospitality.services.rates import get_rates
from frappoint.vuna_hospitality.services.restrictions import check as check_restrictions
from frappoint.vuna_hospitality.services.stay_pricing import (
	PricingError,
	normalize_child_ages,
	price_night,
	pricing_context,
)
from frappoint.vuna_hospitality.services.taxes import compute_lines

SOLD_OUT = "Sold Out"
NO_RATE = "No Rate"
TOO_MANY_GUESTS = "Too Many Guests"
PRICING_ERROR = "Pricing Error"


@dataclass
class QuoteNight:
	night: date
	available: int
	rate: float | None
	amount_minor: int
	sellable: bool
	reason: str | None = None
	room_rate_minor: int = 0
	extras_minor: int = 0
	package_minor: int = 0
	components: list[dict] = field(default_factory=list)


@dataclass
class Quote:
	property: str
	rate_plan: str
	rate_plan_name: str
	room_type: str
	room_type_name: str
	arrival: date
	departure: date
	adults: int
	children: int
	currency: str
	tax_inclusive: bool
	child_ages: list[int | None] = field(default_factory=list)
	nights: list[QuoteNight] = field(default_factory=list)
	total_minor: int = 0
	total: float = 0.0
	tax: float = 0.0
	grand_total: float = 0.0
	offered: bool = False
	reasons: list[str] = field(default_factory=list)
	# Restrictions the stay breaks (F13): [{"rule", "night", "reason"}].
	restrictions: list[dict] = field(default_factory=list)
	# True when the restrictions alone stop the option, so an authorized override can book it.
	overridable: bool = False
	# True when restrictions were broken and overridden for this quote.
	restrictions_overridden: bool = False
	# True when only "sold out" stops the option and the room type's overbooking limit covers every
	# night, so a manager can overbook it (R2-6).
	overbookable: bool = False

	def as_dict(self) -> dict:
		data = asdict(self)
		data["night_count"] = len(self.nights)
		data["average_rate"] = (
			round(self.total / len(self.nights), 2) if self.nights and self.offered else None
		)
		return data


def quote(
	property_name: str,
	arrival,
	departure,
	room_type: str,
	rate_plan: str,
	adults: int = 1,
	children: int = 0,
	child_ages=None,
	with_tax: bool = True,
	override_restrictions: bool = False,
	amendment: bool = False,
	extra_available: dict | None = None,
	day_use: bool = False,
	allow_overbooking: bool = False,
) -> Quote:
	"""Price one room type on one rate plan for the stay. Check `.offered` and `.reasons`.

	`child_ages` are the children's ages on the arrival date; children without an age are priced in
	the oldest child band. `override_restrictions` lists broken restrictions without refusing the
	stay (the caller checks who may do that). An `amendment` (new nights for an existing stay)
	isn't held to booking lead time. `extra_available` ({night: rooms}) are rooms kept off general
	sale for this caller, such as a group block's unpicked allotment.

	`day_use` quotes a day-use stay on a Day Use rate plan (R2-5): one day, the arrival date, priced
	at that day's rate and bounded by the room type's day-use capacity instead of its nights.

	`allow_overbooking` counts the room type's overbooking limit as rooms (a manager overbooking,
	R2-6; the caller checks who may).
	"""
	arrival, departure = getdate(arrival), getdate(departure)
	if day_use:
		departure = arrival + timedelta(days=1)
	nights = nights_between(arrival, departure)
	ages = normalize_child_ages(children, child_ages)
	adults, children = cint(adults), len(ages)
	if adults < 1:
		frappe.throw(_("A stay needs at least one adult."))

	plan = _get_rate_plan(rate_plan, property_name, day_use)
	room = _get_room_type(room_type, property_name)

	result = Quote(
		property=property_name,
		rate_plan=plan.name,
		rate_plan_name=plan.rate_plan_name,
		room_type=room.name,
		room_type_name=room.room_type_name,
		arrival=arrival,
		departure=departure,
		adults=adults,
		children=children,
		currency=plan.currency,
		tax_inclusive=bool(plan.tax_inclusive),
		child_ages=ages,
	)
	context = pricing_context(plan, room.name, arrival, departure, adults, ages)
	minor = lambda amount: to_minor(amount, plan.currency)  # noqa: E731

	if adults > room.max_adults or children > room.max_children or adults + children > room.max_occupancy:
		result.reasons.append(TOO_MANY_GUESTS)

	inventory = peek_rows([room.name], nights)
	rates = get_rates(plan.name, room.name, nights)

	overbook_room = not day_use
	for night in nights:
		row = inventory.get((room.name, night))
		if day_use:
			available = cint(row["day_use_capacity"]) - cint(row["day_use_sold"]) if row else 0
		else:
			available = cint(row["available"]) - cint(row["overbooking_limit"]) if row else 0
		available += cint((extra_available or {}).get(night))
		if not day_use and available < 1:
			with_limit = available + (cint(row["overbooking_limit"]) if row else 0)
			overbook_room = overbook_room and with_limit >= 1
			if allow_overbooking:
				available = with_limit
		rate = rates.get(night)
		reason = SOLD_OUT if available < 1 else NO_RATE if rate is None else None
		line = QuoteNight(
			night=night,
			available=max(available, 0),
			rate=rate,
			amount_minor=0,
			sellable=reason is None,
			reason=reason,
		)
		if rate is not None:
			try:
				line.components, totals = price_night(context, night, minor(rate), minor)
			except PricingError as error:
				line.reason, line.sellable = str(error), False
				reason = PRICING_ERROR
			else:
				line.amount_minor = totals["total"]
				line.room_rate_minor = totals["room_rate"]
				line.extras_minor = totals["extras"]
				line.package_minor = totals["package"]
		amount_minor = line.amount_minor
		result.nights.append(line)
		result.total_minor += amount_minor
		if reason and reason not in result.reasons:
			result.reasons.append(reason)

	# Step 2: restrictions, for the stay as a whole.
	result.restrictions = check_restrictions(
		property_name, plan.name, room.name, arrival, departure, amendment=amendment
	)
	if result.restrictions:
		if override_restrictions:
			result.restrictions_overridden = True
		else:
			result.overridable = not result.reasons
			for item in result.restrictions:
				if item["reason"] not in result.reasons:
					result.reasons.append(item["reason"])

	result.total = from_minor(result.total_minor, plan.currency)
	result.overbookable = (
		overbook_room and not allow_overbooking and result.reasons == [SOLD_OUT] and not result.restrictions
	)
	result.offered = not result.reasons
	result.grand_total = result.total
	if with_tax and result.offered:
		_add_tax(result, property_name)
	return result


def _add_tax(result: Quote, property_name: str) -> None:
	"""Step 6: the tax ERPNext will charge on the stay's lines, for display only."""
	items = {}
	for night in result.nights:
		for component in night.components:
			if component["amount_minor"]:
				item = items.setdefault(
					component["charge_code"],
					frappe.db.get_value("Charge Code", component["charge_code"], "item"),
				)
				component["item"] = item
	lines: dict[str, int] = {}
	for night in result.nights:
		for component in night.components:
			if component["amount_minor"]:
				lines[component["item"]] = lines.get(component["item"], 0) + component["amount_minor"]
	tax = compute_lines(
		property_name,
		[(item, from_minor(amount, result.currency), 1) for item, amount in lines.items()],
		inclusive=result.tax_inclusive,
		on_date=result.arrival,
	)
	result.tax = from_minor(tax.tax_minor, result.currency)
	result.grand_total = from_minor(
		result.total_minor + (0 if result.tax_inclusive else tax.tax_minor), result.currency
	)


def search(
	property_name: str,
	arrival,
	departure,
	adults: int = 1,
	children: int = 0,
	rate_plan: str | None = None,
	room_type: str | None = None,
	child_ages=None,
	day_use: bool = False,
) -> list[Quote]:
	"""Quote every active room type on every active nightly rate plan (or the ones given), or on
	every Day Use plan for a day-use stay on `arrival` (R2-5).

	Offered quotes come first, cheapest first.
	"""
	plan_filters = {
		"property": property_name,
		"is_active": 1,
		"rate_basis": "Day Use" if day_use else "Night",
	}
	if rate_plan:
		plan_filters["name"] = rate_plan
	room_filters = {"property": property_name, "is_active": 1}
	if room_type:
		room_filters["name"] = room_type

	plans = frappe.get_all("Rate Plan", filters=plan_filters, pluck="name", order_by="rate_plan_name")
	room_types = frappe.get_all(
		"Room Type", filters=room_filters, pluck="name", order_by="sort_order, room_type_name"
	)
	quotes = [
		quote(property_name, arrival, departure, rt, plan, adults, children, child_ages, day_use=day_use)
		for rt in room_types
		for plan in plans
	]
	return sorted(quotes, key=lambda q: (not q.offered, q.total_minor if q.offered else 0, q.room_type_name))


def _get_rate_plan(rate_plan: str, property_name: str, day_use: bool = False):
	plan = frappe.db.get_value(
		"Rate Plan",
		rate_plan,
		[
			"name",
			"property",
			"rate_plan_name",
			"currency",
			"tax_inclusive",
			"is_active",
			"rate_basis",
			"room_charge_code",
		],
		as_dict=True,
	)
	if not plan or plan.property != property_name:
		frappe.throw(_("Rate Plan {0} does not belong to property {1}.").format(rate_plan, property_name))
	if not plan.is_active:
		frappe.throw(_("Rate Plan {0} is inactive.").format(plan.rate_plan_name))
	if day_use and plan.rate_basis != "Day Use":
		frappe.throw(_("Rate Plan {0} is for nights, not day use.").format(plan.rate_plan_name))
	if not day_use and plan.rate_basis != "Night":
		frappe.throw(_("Rate Plan {0} is a day-use plan; book it as day use.").format(plan.rate_plan_name))
	return plan


def _get_room_type(room_type: str, property_name: str):
	room = frappe.db.get_value(
		"Room Type",
		room_type,
		["name", "property", "room_type_name", "is_active", "max_adults", "max_children", "max_occupancy"],
		as_dict=True,
	)
	if not room or room.property != property_name:
		frappe.throw(_("Room Type {0} does not belong to property {1}.").format(room_type, property_name))
	if not room.is_active:
		frappe.throw(_("Room Type {0} is inactive.").format(room.room_type_name))
	return room
