"""Names shared across the Vuna Hospitality module.

Keep role and DocType names here so services, permissions, tests, and fixtures refer to one
spelling.
"""

MODULE = "Vuna Hospitality"
SETTINGS_DOCTYPE = "Hospitality Settings"
EVENT_LOG_DOCTYPE = "Hospitality Event Log"

# The DocType that scopes hotel data. Users are restricted to properties with User Permissions.
PROPERTY_DOCTYPE = "Hotel Property"
PROPERTY_FIELD = "property"

# Roles. Maintenance work reuses ERPNext's "Maintenance User" and
# "Maintenance Manager" roles instead of defining new ones.
HOSPITALITY_MANAGER = "Hospitality Manager"
RESERVATIONS_AGENT = "Reservations Agent"
FRONT_DESK_AGENT = "Front Desk Agent"
FRONT_DESK_MANAGER = "Front Desk Manager"
CASHIER = "Cashier"
NIGHT_AUDITOR = "Night Auditor"
HOUSEKEEPING_ATTENDANT = "Housekeeping Attendant"
HOUSEKEEPING_SUPERVISOR = "Housekeeping Supervisor"
REVENUE_MANAGER = "Revenue Manager"
HOTEL_ACCOUNTANT = "Hotel Accountant"
GUEST_SERVICES_AGENT = "Guest Services Agent"
DATA_PROTECTION_OFFICER = "Data Protection Officer"

HOSPITALITY_ROLES = (
	HOSPITALITY_MANAGER,
	RESERVATIONS_AGENT,
	FRONT_DESK_AGENT,
	FRONT_DESK_MANAGER,
	CASHIER,
	NIGHT_AUDITOR,
	HOUSEKEEPING_ATTENDANT,
	HOUSEKEEPING_SUPERVISOR,
	REVENUE_MANAGER,
	HOTEL_ACCOUNTANT,
	GUEST_SERVICES_AGENT,
	DATA_PROTECTION_OFFICER,
)

# Roles that see every property regardless of User Permissions.
UNRESTRICTED_ROLES = ("System Manager", "Administrator")

# DocTypes that carry a required `property` field and are filtered by property.
# Each feature appends its DocTypes here; hooks.py builds the permission hooks from this list.
PROPERTY_SCOPED_DOCTYPES: tuple[str, ...] = (
	# F1 Property and rooms
	"Room Type",
	"Hotel Room",
	"Room State Period",
	# F2 Room inventory engine
	"Room Type Inventory Day",
	# F3 Charge codes, rates, and quote
	"Hotel Policy",
	"Rate Plan",
	"Room Rate Day",
	"Rate Season",
	# F5 Booking, hold, and confirm
	"Hotel Booking",
	"Stay Reservation",
	"Room Occupancy",
	"Occupancy Membership",
	"Stay Rate Night",
	# F6 Stay guests, room assignment, check-in and check-out
	"Stay Guest",
	"Room Assignment",
	# F7 Folio and posting engine
	"Guest Folio",
	"Folio Transaction",
	# F8 Night audit (minimal)
	"Night Audit Run",
	# F9 Taxes, packages, and occupancy pricing
	"Occupancy Pricing Rule",
	"Hotel Package",
	"Package Allowance Entry",
	# F10 Payments and cashier shifts
	"Cashier Shift",
	"Folio Payment",
	"Folio Payment Allocation",
	# F12 Deposits, policies, routing, and house accounts
	"Guest Deposit",
	"Charge Routing Rule",
	"House Account",
	# F15 Services (appointments) to folio
	"Service Participant",
	# F17 Housekeeping and maintenance
	"Housekeeping Task",
	"Maintenance Request",
	# F18 Preference suggestions and ranked room assignment
	"Stay Request",
	# F13 Rate operations and restrictions (scoped late, in the F20 security review)
	"Rate Restriction Day",
	# F20 Guest communication, guest register, and security
	"Guest Notification Rule",
	"Guest Notification Log",
	"Guest Message",
	"Guest Trace",
	"Guest Register Entry",
	# R2-2 Groups and blocks
	"Group Block",
	# R2-4 Outlets
	"Guest Service Order",
	# R2-6 Front office extras
	"Wake-up Call",
	"Lost and Found Item",
	"Guest Incident",
	"Guest Relocation",
)

# DocTypes whose `property` may be empty, meaning "every property": a restricted user sees the
# rows of their properties and the rows with none (F20 security review).
OPTIONAL_PROPERTY_DOCTYPES: tuple[str, ...] = (
	"Hospitality Event Log",
	"Guest Preference",
	"Guest Suggestion Feedback",
	# Spa feedback has no property; hotel feedback is scoped to the stay's property.
	"Guest Feedback",
)

# Roles that post charges to a folio by hand (§23.1: front desk posts within limits).
FOLIO_POSTING_ROLES = (
	"System Manager",
	HOSPITALITY_MANAGER,
	FRONT_DESK_MANAGER,
	FRONT_DESK_AGENT,
	CASHIER,
)

# Roles that reverse a posted transaction or override a check-out balance (§23.1, §23.2).
FOLIO_MANAGER_ROLES = ("System Manager", HOSPITALITY_MANAGER, FRONT_DESK_MANAGER)

# Roles that rebuild cached folio balances from their transactions.
FOLIO_REBUILD_ROLES = ("System Manager", HOSPITALITY_MANAGER, HOTEL_ACCOUNTANT)

# Roles that take payments at the desk and run a cashier shift (§23.1).
CASHIER_ROLES = ("System Manager", HOSPITALITY_MANAGER, CASHIER, FRONT_DESK_MANAGER, FRONT_DESK_AGENT)

# Roles that review a closed shift and post its variances (§16.1), and approve refunds.
CASHIER_SUPERVISOR_ROLES = ("System Manager", HOSPITALITY_MANAGER, FRONT_DESK_MANAGER, HOTEL_ACCOUNTANT)

# Roles that start night audit (§23.1). It is always started by a person, never scheduled.
NIGHT_AUDIT_ROLES = ("System Manager", HOSPITALITY_MANAGER, NIGHT_AUDITOR)

# Roles that take reservations (hold, confirm, cancel).
RESERVATION_ROLES = (
	"System Manager",
	HOSPITALITY_MANAGER,
	RESERVATIONS_AGENT,
	FRONT_DESK_AGENT,
	FRONT_DESK_MANAGER,
)

# Roles that reinstate a cancelled or no-show stay (F12): it takes rooms back and reverses fees.
RESERVATION_MANAGER_ROLES = ("System Manager", HOSPITALITY_MANAGER, FRONT_DESK_MANAGER)

# Roles that settle a folio into a Sales Invoice (§17.3). Cashiers settle what they collect.
SETTLEMENT_ROLES = CASHIER_ROLES

# Roles that transfer a folio balance to a company's receivable, and issue credit notes for
# invoiced charges (§17.3, §17.4). Going over a credit limit also needs ERPNext's Credit Controller.
FOLIO_ACCOUNTING_ROLES = ("System Manager", HOSPITALITY_MANAGER, FRONT_DESK_MANAGER, HOTEL_ACCOUNTANT)

# Roles that charge a services booking to a hotel stay, or take it back to desk payment (F15).
SERVICE_CHARGE_ROLES = (
	"System Manager",
	HOSPITALITY_MANAGER,
	FRONT_DESK_MANAGER,
	FRONT_DESK_AGENT,
	RESERVATIONS_AGENT,
	GUEST_SERVICES_AGENT,
	CASHIER,
)

# Roles that see a guest's sensitive preferences (medical, accessibility, religious) and whose
# room ranking uses them (§19.4). The same roles read a Guest Profile's sensitive details.
SENSITIVE_PREFERENCE_ROLES = (
	"System Manager",
	HOSPITALITY_MANAGER,
	FRONT_DESK_MANAGER,
	FRONT_DESK_AGENT,
	DATA_PROTECTION_OFFICER,
)

# Roles that see a stay's folios and each occupant's personal services (F20, design §23.2): the
# people who take payments, post charges and book services. Others who can open a stay, such as
# reservations or housekeeping, see only who is in it.
PERSONAL_DATA_ROLES = (
	"System Manager",
	HOSPITALITY_MANAGER,
	FRONT_DESK_MANAGER,
	FRONT_DESK_AGENT,
	CASHIER,
	HOTEL_ACCOUNTANT,
	GUEST_SERVICES_AGENT,
)

# Front office extras (R2-6, design §14.4 to §14.7).
FRONT_OFFICE_ROLES = (
	"System Manager",
	HOSPITALITY_MANAGER,
	FRONT_DESK_MANAGER,
	FRONT_DESK_AGENT,
	GUEST_SERVICES_AGENT,
)
# Wake-up calls: the desk and guest services, and the night auditor on the night shift.
WAKE_UP_ROLES = (*FRONT_OFFICE_ROLES, NIGHT_AUDITOR)
# Lost and found: the desk and housekeeping, who find most things.
LOST_AND_FOUND_ROLES = (*FRONT_OFFICE_ROLES, HOUSEKEEPING_SUPERVISOR, HOUSEKEEPING_ATTENDANT, NIGHT_AUDITOR)
# Who confirms a high-value item's moves and approves disposal or donation.
LOST_AND_FOUND_SUPERVISOR_ROLES = (
	"System Manager",
	HOSPITALITY_MANAGER,
	FRONT_DESK_MANAGER,
	HOUSEKEEPING_SUPERVISOR,
)
# Who reports and updates incidents.
INCIDENT_ROLES = (*FRONT_OFFICE_ROLES, HOUSEKEEPING_SUPERVISOR)
# Who sees restricted incidents (injury, security). Compensation is a folio manager's (FOLIO_MANAGER_ROLES).
RESTRICTED_INCIDENT_ROLES = (
	"System Manager",
	HOSPITALITY_MANAGER,
	FRONT_DESK_MANAGER,
	DATA_PROTECTION_OFFICER,
)
# Who walks a guest to a partner hotel, and books into a room type's overbooking limit.
RELOCATION_ROLES = ("System Manager", HOSPITALITY_MANAGER, FRONT_DESK_MANAGER)
OVERBOOKING_ROLES = ("System Manager", HOSPITALITY_MANAGER, FRONT_DESK_MANAGER, REVENUE_MANAGER)
