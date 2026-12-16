from frappoint.vuna_hospitality.constants import HOSPITALITY_ROLES as _HOSPITALITY_ROLES
from frappoint.vuna_hospitality.constants import OPTIONAL_PROPERTY_DOCTYPES as _OPTIONAL_PROPERTY_DOCTYPES
from frappoint.vuna_hospitality.constants import PROPERTY_SCOPED_DOCTYPES as _PROPERTY_SCOPED_DOCTYPES

app_name = "frappoint"
app_title = "Frappe Appointments"
app_publisher = "Navari LTD"
app_description = "Frappe Appointments"
app_email = "solutions@navari.co.ke"
app_license = "agpl-3.0"

# Apps
# ------------------

required_apps = ["frappe/erpnext", "frappe/hrms", "frappe/payments"]

export_python_type_annotations = True

before_tests = "frappoint.setup.utils.before_tests"


# Each item in the list will be shown as an app in the apps page
add_to_apps_screen = [
	{
		"name": "frappoint",
		"logo": "/assets/frappoint/images/frappoint_icon.png",
		"title": "Frappoint",
		"route": "/app/frappoint",
		"has_permission": "frappoint.check_app_permission",
	}
]

website_route_rules = [
	{"from_route": "/frappoint/<path:app_path>", "to_route": "frappoint"},
	{"from_route": "/portal/<path:app_path>", "to_route": "portal"},
	{"from_route": "/booking_desk/<path:app_path>", "to_route": "booking_desk"},
]

fixtures = [
	{
		"doctype": "Service Appointment Lost Reason",
		"filters": [
			[
				"name",
				"in",
				[
					"Schedule Conflict",
					"Personal Emergency",
					"Service No Longer Needed",
					"Found Better Price",
					"Booking Error",
					"Other",
				],
			]
		],
	},
	{
		"doctype": "Role",
		"filters": [
			[
				"name",
				"in",
				[
					"Service Provider",
					"Receptionist",
					"HR User",
					"HR Manager",
					"Service Manager",
					"Operations Manager",
					"Customer",
					*_HOSPITALITY_ROLES,
				],
			]
		],
	},
	{"doctype": "Custom HTML Block", "filters": [["name", "in", ["Booking Desk"]]]},
	{
		"doctype": "Custom Field",
		"filters": [
			[
				"name",
				"in",
				[
					"Customer-custom_visible_on_booking_desk",
					# Hotel settlement (F11)
					"Sales Invoice-custom_guest_folio",
					# Outlet room posting (R2-4)
					"POS Invoice-custom_room_post_stay_guest",
					"POS Invoice-custom_room_post_room",
					"Sales Invoice-custom_room_post_stay_guest",
					"Sales Invoice-custom_room_post_room",
					# Sales Partner commission payout
					"Sales Partner-custom_supplier",
					"Sales Invoice-custom_commission_purchase_invoice",
					"Selling Settings-custom_partner_commission_tab",
					"Selling Settings-custom_commission_payable_on",
					"Selling Settings-custom_commission_item",
					"Selling Settings-custom_commission_supplier_group",
				],
			]
		],
	},
]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/frappoint/css/frappoint.css"
app_include_js = ["/assets/frappoint/booking_desk/booking_desk.bundle.js"]

# include js, css files in header of web template
# web_include_css = "/assets/frappoint/css/frappoint.css"
# web_include_js = "/assets/frappoint/js/frappoint.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "frappoint/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
doctype_js = {
	"Sales Partner": "public/js/sales_partner.js",
	# Generate and remove sample data (frappoint/sample_data).
	"Booking Desk Settings": "public/js/sample_data.js",
	"Hospitality Settings": "public/js/sample_data.js",
}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "frappoint/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "frappoint.utils.jinja_methods",
# 	"filters": "frappoint.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "frappoint.install.before_install"
after_install = "frappoint.setup.setup.execute"
after_migrate = [
	"frappoint.vuna_hospitality.doctype.hospitality_settings.hospitality_settings.sync_hospitality_visibility",
	"frappoint.vuna_hospitality.services.reservations.install_hospitality_defaults",
	# A starting Email Template for After Stay feedback rules.
	"frappoint.vuna_hospitality.services.stay_feedback.install_default_template",
]

# Uninstallation
# ------------

# before_uninstall = "frappoint.uninstall.before_uninstall"
# after_uninstall = "frappoint.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "frappoint.utils.before_app_install"
# after_app_install = "frappoint.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "frappoint.utils.before_app_uninstall"
# after_app_uninstall = "frappoint.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "frappoint.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# Hotel data is filtered by Hotel Property. Each hospitality feature adds its
# DocTypes to PROPERTY_SCOPED_DOCTYPES in vuna_hospitality/constants.py.
permission_query_conditions = {
	**{
		doctype: "frappoint.vuna_hospitality.services.property_scope.get_permission_query_conditions"
		for doctype in _PROPERTY_SCOPED_DOCTYPES
	},
	**{
		doctype: "frappoint.vuna_hospitality.services.property_scope.get_optional_permission_query_conditions"
		for doctype in _OPTIONAL_PROPERTY_DOCTYPES
	},
	# Restricted incidents (injury, security) only for managers and the data protection officer.
	"Guest Incident": "frappoint.vuna_hospitality.services.incidents.get_permission_query_conditions",
}

has_permission = {
	**{
		doctype: "frappoint.vuna_hospitality.services.property_scope.has_permission"
		for doctype in _PROPERTY_SCOPED_DOCTYPES
	},
	**{
		doctype: "frappoint.vuna_hospitality.services.property_scope.has_optional_permission"
		for doctype in _OPTIONAL_PROPERTY_DOCTYPES
	},
	"Guest Incident": "frappoint.vuna_hospitality.services.incidents.has_permission",
}

# DocType Class
# ---------------
# Override standard doctype classes

# override_doctype_class = {
# 	"ToDo": "custom_app.overrides.CustomToDo"
# }

# Document Events
# ---------------
# Hook on document methods and events
doc_events = {
	# Sample data (frappoint/sample_data): while it is being generated, every inserted document is
	# logged so removing the sample deletes exactly what it made. Does nothing otherwise.
	"*": {
		"after_insert": "frappoint.sample_data.tracker.record",
	},
	# A cancelled or deleted commission Purchase Invoice makes its Sales Invoices payable again.
	"Purchase Invoice": {
		"on_cancel": "frappoint.frappoint.services.partner_commission.release_commission_invoices",
		"on_trash": "frappoint.frappoint.services.partner_commission.release_commission_invoices",
	},
	"Item": {
		"on_update": "frappoint.frappoint.services.item_integration.sync_service_type_item_group",
	},
	# Services charged to a hotel stay (F15): completion posts to the folio, cancellation and
	# no-show close the participants. Guarded by the hospitality flag; standalone appointments
	# have no participants and return at once.
	"Service Appointment": {
		"on_update": "frappoint.vuna_hospitality.services.service_charges.on_appointment_update",
		"on_update_after_submit": "frappoint.vuna_hospitality.services.service_charges.on_appointment_update",
		"on_cancel": "frappoint.vuna_hospitality.services.service_charges.on_appointment_update",
		"on_trash": "frappoint.vuna_hospitality.services.service_charges.on_appointment_trash",
	},
	# Outlets (R2-4): a POS sale paid with Room Post goes on the in-house guest's folio; a return
	# or cancellation reverses it. Guarded by the hospitality flag.
	"POS Invoice": {
		"validate": "frappoint.vuna_hospitality.services.outlets.validate_room_post",
		"on_submit": "frappoint.vuna_hospitality.services.outlets.on_submit",
		"on_cancel": "frappoint.vuna_hospitality.services.outlets.on_cancel",
	},
	"Sales Invoice": {
		"validate": "frappoint.vuna_hospitality.services.outlets.validate_room_post",
		"on_submit": "frappoint.vuna_hospitality.services.outlets.on_submit",
		"on_cancel": "frappoint.vuna_hospitality.services.outlets.on_cancel",
	},
	# A stay that ends cancels its scheduled wake-up calls (R2-6). Guarded by the hospitality flag.
	"Stay Reservation": {
		"on_update": "frappoint.vuna_hospitality.services.wake_up_calls.on_stay_update",
	},
	"Leave Application": {
		"on_submit": "frappoint.frappoint.services.hrms_integration.sync_leave_application_unavailability",
		"on_update_after_submit": "frappoint.frappoint.services.hrms_integration.sync_leave_application_unavailability",
		"on_cancel": "frappoint.frappoint.services.hrms_integration.sync_leave_application_unavailability",
	},
}


# Hospitality inventory: functions that count demand (held/sold rooms) per room type and night.
hospitality_inventory_demand_sources = [
	"frappoint.vuna_hospitality.services.reservations.occupancy_demand",
	# Rooms group blocks keep off general sale until they are picked up or released.
	"frappoint.vuna_hospitality.services.group_blocks.block_demand",
]

# Scheduled Tasks
# ---------------

scheduler_events = {
	"all": [
		"frappoint.utils.expire_pending_payment_holds",
	],
	"cron": {
		# Release hotel holds as soon as they expire.
		"* * * * *": [
			"frappoint.vuna_hospitality.services.reservations.expire_holds",
		],
	},
	"hourly": [
		"frappoint.frappoint.scheduler.refresh_availability_counters.execute",
		# Ask customers to rate completed appointments (Service Appointment Settings > Feedback).
		"frappoint.frappoint.services.feedback.request_appointment_feedback",
		# Guest reminders before arrival and departure, and follow-ups after the stay.
		"frappoint.vuna_hospitality.services.notifications.send_timed",
		# Release group blocks' unpicked rooms at their cutoff, once the business date reaches it.
		"frappoint.vuna_hospitality.services.group_blocks.release_due_blocks",
	],
	"daily": [
		"frappoint.utils.purge_old_slots",
		"frappoint.utils.replenish_slot_window",
		"frappoint.vuna_hospitality.services.rooms.refresh_all_sellability",
		"frappoint.vuna_hospitality.services.inventory.daily_inventory_maintenance",
		# Propose Guest Profiles for guests on completed appointments; staff confirm them.
		"frappoint.vuna_hospitality.services.guest_history.propose_matches",
		# Propose look-alike Guest Profiles for review; nothing is merged automatically.
		"frappoint.vuna_hospitality.services.guest_dedup.propose_duplicates",
		# Remove ID documents whose retention period ended.
		"frappoint.vuna_hospitality.services.data_retention.purge_expired_id_documents",
	],
	# "weekly": [
	# 	"frappoint.tasks.weekly"
	# ],
	# "monthly": [
	# 	"frappoint.tasks.monthly"
	# ],
}

# Testing
# -------

# Overriding Methods
# ------------------------------
#
override_whitelisted_methods = {
	# The Payments app's override of web form saving ignores one-time keys; the guest feedback
	# form needs Frappe's own. Other web forms still go to the Payments version.
	"frappe.website.doctype.web_form.web_form.accept": "frappoint.frappoint.api.web_form.accept",
}
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "frappoint.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["frappoint.utils.before_request"]
# after_request = ["frappoint.utils.after_request"]

# Job Events
# ----------
# before_job = ["frappoint.utils.before_job"]
# after_job = ["frappoint.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"frappoint.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }
