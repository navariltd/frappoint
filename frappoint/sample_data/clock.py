"""Run the hotel's services at a moment in the sample's past.

The sample hotel starts two weeks back and lives each day through the desk's own services. They
stamp check-ins, check-outs, postings and payments with the current time; inside `at(moment)` that
time is the sample day's, so the history reads as it happened.
"""

import importlib
import pkgutil
import sys
from contextlib import ExitStack, contextmanager
from unittest.mock import patch

import frappe.utils
from frappe.utils import get_datetime

PACKAGES = ("frappoint.vuna_hospitality.services", "frappoint.vuna_hospitality.doctype")


def _load_all() -> None:
	"""Import every hospitality service and controller, so each one's clock can be set."""
	for package_name in PACKAGES:
		package = importlib.import_module(package_name)
		for module in pkgutil.walk_packages(package.__path__, f"{package_name}."):
			if not module.name.split(".")[-1].startswith("test_"):
				importlib.import_module(module.name)


@contextmanager
def at(moment):
	"""Every hospitality module that reads `now_datetime` sees `moment` instead."""
	from frappoint.vuna_hospitality.services import policies, stay_times

	moment = get_datetime(moment)
	_load_all()
	with ExitStack() as stack:
		for name, module in list(sys.modules.items()):
			if (
				module is not None
				and name.startswith("frappoint.vuna_hospitality.")
				and getattr(module, "now_datetime", None) is frappe.utils.now_datetime
			):
				stack.enter_context(patch.object(module, "now_datetime", lambda: moment))
		stack.enter_context(patch.object(policies, "local_now", lambda property_name=None: moment))
		stack.enter_context(patch.object(stay_times, "_local_now", lambda property_name=None: moment))
		yield moment
