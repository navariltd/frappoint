"""Log every document inserted while sample data is generated, so removal deletes exactly those."""

from contextlib import contextmanager

import frappe

RECORD = "Sample Data Record"
STATE = "Sample Data"
FLAG = "sample_data_recording"


@contextmanager
def recording():
	previous = frappe.flags.get(FLAG)
	frappe.flags[FLAG] = True
	try:
		yield
	finally:
		frappe.flags[FLAG] = previous


def record(doc, method=None) -> None:
	"""doc_events "*" after_insert: log the document while sample data is being generated."""
	if not frappe.flags.get(FLAG) or doc.doctype in (RECORD, STATE) or doc.meta.istable:
		return
	frappe.get_doc({"doctype": RECORD, "reference_doctype": doc.doctype, "reference_name": doc.name}).insert(
		ignore_permissions=True
	)


def recorded(doctype: str | None = None) -> list[frappe._dict]:
	"""The logged documents, oldest first."""
	filters = {"reference_doctype": doctype} if doctype else {}
	return frappe.get_all(
		RECORD, filters=filters, fields=["name", "reference_doctype", "reference_name"], order_by="name asc"
	)
