"""The sample company: set up by ERPNext like any other, and owned by the sample alone."""

import frappe
from frappe import _
from frappe.utils import add_days, getdate

COMPANY = "Frappoint Sample Company"
ABBR = "FSC"


def _reference_company() -> frappe._dict:
	"""The site's own company: the sample takes its country and currency."""
	name = frappe.db.get_single_value("Global Defaults", "default_company") or frappe.db.get_value(
		"Company", {"name": ["!=", COMPANY]}, "name"
	)
	row = (
		frappe.db.get_value("Company", name, ["country", "default_currency"], as_dict=True) if name else None
	)
	return row or frappe._dict(country="Kenya", default_currency="KES")


def ensure_company() -> str:
	if frappe.db.exists("Company", COMPANY):
		return COMPANY
	reference = _reference_company()
	abbr = ABBR
	while frappe.db.exists("Company", {"abbr": abbr}):
		abbr = f"{ABBR}{frappe.generate_hash(length=2).upper()}"
	frappe.get_doc(
		{
			"doctype": "Company",
			"company_name": COMPANY,
			"abbr": abbr,
			"country": reference.country,
			"default_currency": reference.default_currency,
			"create_chart_of_accounts_based_on": "Standard Template",
			"chart_of_accounts": "Standard",
		}
	).insert(ignore_permissions=True)
	ensure_fiscal_years(COMPANY, add_days(getdate(), -30), add_days(getdate(), 120))
	return COMPANY


def ensure_fiscal_years(company: str, from_date, to_date) -> None:
	"""A fiscal year for each date the sample posts on."""
	from erpnext.accounts.utils import FiscalYearError, get_fiscal_year

	for day in (getdate(from_date), getdate(to_date)):
		try:
			get_fiscal_year(day, company=company)
		except FiscalYearError:
			frappe.clear_last_message()
			frappe.get_doc(
				{
					"doctype": "Fiscal Year",
					"year": _("Sample {0}").format(day.year),
					"year_start_date": f"{day.year}-01-01",
					"year_end_date": f"{day.year}-12-31",
					"companies": [{"company": company}],
				}
			).insert(ignore_permissions=True)


def account(
	company: str, account_type: str | None = None, root_type: str | None = None, name: str | None = None
):
	"""A ledger account of the sample company."""
	filters = {"company": company, "is_group": 0}
	if account_type:
		filters["account_type"] = account_type
	if root_type:
		filters["root_type"] = root_type
	if name:
		filters["account_name"] = name
	return frappe.db.get_value("Account", filters, "name", order_by="lft asc")


def new_account(company: str, account_name: str, parent_account_type: str | None, **values) -> str:
	existing = frappe.db.get_value("Account", {"company": company, "account_name": account_name})
	if existing:
		return existing
	filters = {"company": company, "is_group": 1}
	if parent_account_type:
		filters["account_type"] = parent_account_type
	if values.get("root_type"):
		filters["root_type"] = values["root_type"]
	parent = frappe.db.get_value("Account", filters, "name", order_by="lft desc")
	return (
		frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": account_name,
				"company": company,
				"parent_account": parent,
				**values,
			}
		)
		.insert(ignore_permissions=True)
		.name
	)
