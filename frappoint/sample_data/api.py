"""Generate and remove sample data from Booking Desk Settings and Hospitality Settings.

Both run as background jobs on the long queue; the settings forms show the state and refresh while
a job runs. Only a System Manager may start either: the sample adds a company.
"""

import frappe
from frappe import _
from frappe.utils import now_datetime

from frappoint.sample_data import tracker

STATE = tracker.STATE
SERVICES, HOTEL = "Services", "Hotel and Services"
GENERATING, READY, REMOVING, FAILED = "Generating", "Ready", "Removing", "Failed"
JOB_TIMEOUT = 3 * 60 * 60
EVENT = "frappoint_sample_data"


def _state() -> frappe._dict:
	return frappe._dict(frappe.get_single(STATE).as_dict())


def _set(**values) -> None:
	for field, value in values.items():
		frappe.db.set_single_value(STATE, field, value)


def _publish(message: str) -> None:
	_set(message=message)
	frappe.db.commit()  # nosemgrep - the job reports its progress to the settings form as it goes.
	frappe.publish_realtime(EVENT, {"message": message}, user=frappe.session.user)


@frappe.whitelist()
def get_status() -> dict:
	frappe.only_for(("System Manager", "Hospitality Manager"))
	state = _state()
	return {
		"status": state.status or "",
		"scope": state.scope or "",
		"company": state.company,
		"property": state.property,
		"generated_on": state.generated_on,
		"generated_by": state.generated_by,
		"message": state.message,
		"can_manage": "System Manager" in frappe.get_roles(),
		"hospitality_enabled": _hospitality_enabled(),
	}


def _hospitality_enabled() -> bool:
	from frappoint.vuna_hospitality.services.feature_flag import is_hospitality_enabled

	return bool(is_hospitality_enabled())


@frappe.whitelist(methods=["POST"])
def generate(scope: str = SERVICES) -> dict:
	"""Start making the sample: the services, or a hotel with the services."""
	frappe.only_for("System Manager")
	if scope not in (SERVICES, HOTEL):
		frappe.throw(_("Choose the services sample or the hotel sample."))
	state = _state()
	if state.status in (GENERATING, REMOVING):
		frappe.throw(_("Sample data is already being {0}.").format(_(state.status).lower()))
	# The hotel can be added to a services sample; anything else is removed first.
	add_hotel = state.status == READY and state.scope == SERVICES and scope == HOTEL
	if state.status in (READY, FAILED) and not add_hotel:
		frappe.throw(_("Remove the sample data there is first."))
	if scope == HOTEL and not _hospitality_enabled():
		frappe.throw(_("Enable hospitality in Hospitality Settings before making the hotel sample."))
	job_id = f"frappoint-sample-data-{frappe.generate_hash(length=8)}"
	_set(
		status=GENERATING,
		scope=scope,
		generated_by=frappe.session.user,
		generated_on=None,
		message=_("Starting…"),
		job_id=job_id,
	)
	frappe.enqueue(
		"frappoint.sample_data.api.run_generation",
		queue="long",
		timeout=JOB_TIMEOUT,
		job_id=job_id,
		enqueue_after_commit=True,
		scope=scope,
		add_hotel=add_hotel,
	)
	return get_status()


@frappe.whitelist(methods=["POST"])
def remove() -> dict:
	"""Start removing the sample data and its company."""
	frappe.only_for("System Manager")
	state = _state()
	if state.status not in (READY, FAILED):
		frappe.throw(_("There is no sample data to remove."))
	job_id = f"frappoint-sample-removal-{frappe.generate_hash(length=8)}"
	_set(status=REMOVING, message=_("Starting…"), job_id=job_id)
	frappe.enqueue(
		"frappoint.sample_data.api.run_removal",
		queue="long",
		timeout=JOB_TIMEOUT,
		job_id=job_id,
		enqueue_after_commit=True,
	)
	return get_status()


def run_generation(scope: str, add_hotel: bool = False) -> None:
	"""The background job: make the sample. A failure is reported; what was made stays, logged,
	for Remove to take away."""
	try:
		build(scope, progress=_publish, add_hotel=add_hotel)
		_set(status=READY, generated_on=now_datetime(), message=_("Sample data is ready."))
	except Exception as error:
		frappe.db.rollback()
		frappe.log_error(title="Sample data generation failed")
		_set(status=FAILED, message=_("Generating stopped: {0}").format(str(error) or type(error).__name__))
	frappe.db.commit()  # nosemgrep - the job's outcome must be saved whatever happened.
	frappe.publish_realtime(EVENT, {"done": True}, user=frappe.session.user)


def build(scope: str, progress=None, add_hotel: bool = False) -> dict:
	"""Make the sample in this transaction. Returns what was made. `add_hotel` adds the hotel to
	a services sample made before."""
	from frappoint.sample_data import company, feedback, hotel, services

	with tracker.recording():
		name = company.ensure_company()
		_set(company=name)
		if progress:
			progress(_("Set up {0}").format(name))
		made = {"company": name}
		if not add_hotel:
			made["services"] = services.generate(name, progress=progress)
			made["appointment_feedback"] = feedback.for_appointments(name)
		if scope == HOTEL:
			property_name = hotel.setup(name, progress=progress)
			_set(property=property_name)
			made["property"] = property_name
			made["history"] = hotel.simulate(property_name, progress=progress)
			hotel.front_office(property_name, progress=progress)
			made["stay_feedback"] = feedback.for_stays(property_name)
	return made


def run_removal() -> None:
	from frappoint.sample_data import removal

	state = _state()
	try:
		result = removal.remove(state.company, state.property, progress=_publish)
		message = _("Sample data removed.")
		if result["kept"]:
			message += " " + _("Kept because other records use them: {0}").format(
				", ".join(result["kept"][:20])
			)
		for field in ("status", "scope", "company", "property", "generated_on", "generated_by", "job_id"):
			_set(**{field: None})
		_set(message=message)
	except Exception as error:
		frappe.db.rollback()
		frappe.log_error(title="Sample data removal failed")
		_set(status=FAILED, message=_("Removing stopped: {0}").format(str(error) or type(error).__name__))
	frappe.db.commit()  # nosemgrep - the job's outcome must be saved whatever happened.
	frappe.publish_realtime(EVENT, {"done": True}, user=frappe.session.user)
