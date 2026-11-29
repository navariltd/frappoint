"""Remove the sample data: exactly what it made, never anything else.

1. ERPNext's Transaction Deletion Record deletes every document of the sample company: invoices,
   payments, ledger entries, and the hotel and spa documents that carry the company.
2. Hotel records that belong to the sample property without a company field (stays, folios,
   night audits, inventory) are deleted by property.
3. Every logged Sample Data Record is deleted, newest first: guests, items, charge codes, customers,
   and whatever else the sample inserted. Documents another record still uses are skipped and
   reported, never forced.
4. ERPNext deletes the company, with its chart of accounts, cost centres and warehouses.
"""

import frappe
from frappe import _

from frappoint.sample_data.tracker import RECORD, recorded

# Company masters ERPNext deletes with the company (step 4).
COMPANY_MASTERS = ("Company", "Account", "Cost Center", "Warehouse", "Department")


def _delete_rows(doctype: str, filters: dict) -> int:
	"""Delete matching rows and their child rows, without the documents' own rules: everything
	here is sample data, and its rules would refuse deleting posted records."""
	if not frappe.db.table_exists(doctype):
		return 0
	names = frappe.get_all(doctype, filters=filters, pluck="name")
	if not names:
		return 0
	for field in frappe.get_meta(doctype).get_table_fields():
		frappe.db.delete(field.options, {"parenttype": doctype, "parent": ["in", names]})
	frappe.db.delete(doctype, {"name": ["in", names]})
	return len(names)


def _property_doctypes() -> list[str]:
	from frappoint.vuna_hospitality.constants import (
		OPTIONAL_PROPERTY_DOCTYPES,
		PROPERTY_DOCTYPE,
		PROPERTY_SCOPED_DOCTYPES,
	)

	extra = frappe.get_all(
		"DocField",
		filters={"fieldname": "property", "fieldtype": "Link", "options": PROPERTY_DOCTYPE},
		pluck="parent",
		distinct=True,
	)
	doctypes = [*PROPERTY_SCOPED_DOCTYPES, *OPTIONAL_PROPERTY_DOCTYPES, *extra]
	return [
		doctype
		for doctype in dict.fromkeys(doctypes)
		if frappe.db.exists("DocType", doctype) and not frappe.get_meta(doctype).istable
	]


def remove(company: str | None, property_name: str | None, progress=None) -> dict:
	"""Delete the sample. Returns {"deleted", "kept"}: kept lists documents still in use."""
	deleted = 0
	if company and frappe.db.exists("Company", company):
		from erpnext.setup.demo import create_transaction_deletion_record

		create_transaction_deletion_record(company)
		if progress:
			progress(_("Deleted the sample company's transactions"))
	if property_name:
		for doctype in _property_doctypes():
			deleted += _delete_rows(doctype, {"property": property_name})
		deleted += _delete_rows("Hotel Property", {"name": property_name})
		if progress:
			progress(_("Deleted the sample hotel's records"))

	kept = []
	records = recorded()
	for row in reversed(records):
		if row.reference_doctype in COMPANY_MASTERS or not frappe.db.exists(
			row.reference_doctype, row.reference_name
		):
			continue
		if _in_use_elsewhere(row.reference_doctype, row.reference_name, {r.reference_name for r in records}):
			kept.append(f"{row.reference_doctype} {row.reference_name}")
			continue
		deleted += _delete_rows(row.reference_doctype, {"name": row.reference_name})
	if company and frappe.db.exists("Company", company):
		frappe.db.set_value("Global Defaults", None, "demo_company", "")
		frappe.delete_doc("Company", company, ignore_permissions=True, force=True)
		deleted += 1
	# Whatever of the company the deletion left (an account another company's record referred to).
	for row in reversed(records):
		if row.reference_doctype in COMPANY_MASTERS and frappe.db.exists(
			row.reference_doctype, row.reference_name
		):
			kept.append(f"{row.reference_doctype} {row.reference_name}")
	frappe.db.delete(RECORD)
	return {"deleted": deleted, "kept": kept}


# Masters a site's own records may come to use after the sample made them.
SHARED_MASTERS = ("Item", "Item Group", "Customer", "Guest Profile", "Mode of Payment", "UTM Source")


def _in_use_elsewhere(doctype: str, name: str, sample_names: set) -> bool:
	"""Does a document the sample didn't make link to this shared master?"""
	if doctype not in SHARED_MASTERS:
		return False
	for link in frappe.get_all(
		"DocField",
		filters={"fieldtype": "Link", "options": doctype},
		fields=["parent", "fieldname"],
	):
		meta = frappe.get_meta(link.parent)
		if meta.issingle or meta.is_virtual or not frappe.db.table_exists(link.parent):
			continue
		parent_field = "parent" if meta.istable else "name"
		users = frappe.get_all(link.parent, filters={link.fieldname: name}, pluck=parent_field, limit=50)
		if any(user not in sample_names for user in users):
			return True
	return False
