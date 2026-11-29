# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# License: GNU General Public License v3. See license.txt

import datetime

import frappe
from frappe import _
from frappe.utils import cint, getdate

from erpnext import get_region

WITHHOLDING_PARENTS = ("Purchase Invoice", "Payment Entry", "Journal Entry")
# Tax Withholding Entry statuses that are real withholding (not reversed or a duplicate).
WITHHOLDING_STATUSES = ("Settled", "Over Withheld", "Under Withheld")


def validate_ph_company(filters):
	company = filters.get("company")
	if not company:
		frappe.throw(_("Company is required"), title=_("Missing Company"))
	frappe.has_permission("Company", doc=company, throw=True)
	if get_region(company) != "Philippines":
		frappe.throw(
			_(
				"{0} is not a company in the Philippines; this BIR report is only for Philippine companies."
			).format(frappe.bold(company))
		)
	if not frappe.get_meta("Sales Invoice Item").has_field("ph_vat_type"):
		frappe.throw(_("Philippines setup has not run on this site. Run bench migrate."))


def get_quarter_dates(year, quarter):
	"""Calendar quarter `quarter` (1-4) of `year` -> (first day, last day)."""
	year, quarter = cint(year), cint(quarter)
	if not year or quarter not in (1, 2, 3, 4):
		frappe.throw(_("Choose a year and a quarter (1 to 4)"))
	start = datetime.date(year, 3 * quarter - 2, 1)
	end_month = 3 * quarter
	end = (
		datetime.date(year + 1, 1, 1) if end_month == 12 else datetime.date(year, end_month + 1, 1)
	) - datetime.timedelta(days=1)
	return start, end


def get_period(filters):
	"""(from_date, to_date) from year+quarter filters, or from from_date/to_date filters."""
	if filters.get("quarter") and filters.get("year"):
		return get_quarter_dates(filters.get("year"), filters.get("quarter"))
	if not (filters.get("from_date") and filters.get("to_date")):
		frappe.throw(_("Choose a period"))
	from_date, to_date = getdate(filters.get("from_date")), getdate(filters.get("to_date"))
	if from_date > to_date:
		frappe.throw(_("From Date cannot be after To Date"))
	return from_date, to_date


def month_in_quarter(date, quarter_start):
	"""1, 2 or 3."""
	date = getdate(date)
	return (date.year - quarter_start.year) * 12 + date.month - quarter_start.month + 1


def format_tin(tin, branch_code=None):
	"""'123456789' + '00000' -> '123-456-789-00000'. Other input is returned unchanged."""
	digits = "".join(c for c in (tin or "") if c.isdigit())
	if len(digits) >= 9:
		branch = "".join(c for c in (branch_code or "") if c.isdigit()) or digits[9:] or "00000"
		return f"{digits[0:3]}-{digits[3:6]}-{digits[6:9]}-{branch}"
	return tin or ""


def get_withholding_rows(company, from_date, to_date, supplier=None):
	"""Expanded withholding tax withheld from suppliers in the period, one row per entry."""
	twe = frappe.qb.DocType("Tax Withholding Entry")
	twc = frappe.qb.DocType("Tax Withholding Category")
	query = (
		frappe.qb.from_(twe)
		.left_join(twc)
		.on(twc.name == twe.tax_withholding_category)
		.select(
			twe.party.as_("supplier"),
			twe.tax_withholding_category.as_("category"),
			twc.ph_atc_code.as_("atc"),
			twe.tax_rate,
			twe.taxable_amount,
			twe.withholding_amount,
			twe.withholding_date,
			twe.parenttype,
			twe.parent,
		)
		.where(
			(twe.company == company)
			& (twe.party_type == "Supplier")
			& (twe.docstatus == 1)
			& (twe.parenttype.isin(WITHHOLDING_PARENTS))
			& (twe.status.isin(WITHHOLDING_STATUSES))
			& (twe.withholding_date[from_date:to_date])
		)
		.orderby(twe.withholding_date)
	)
	if supplier:
		query = query.where(twe.party == supplier)
	return query.run(as_dict=True)


def get_party_details(doctype, names):
	if not names:
		return {}
	name_field = f"{frappe.scrub(doctype)}_name"
	fields = ["name", "tax_id", "ph_tin_branch_code", name_field]
	details = {}
	for d in frappe.get_all(doctype, filters={"name": ("in", list(names))}, fields=fields):
		d.party_name = d.get(name_field) or d.name
		details[d.name] = d
	return details


def year_options():
	this_year = getdate().year
	return [str(y) for y in range(this_year, this_year - 11, -1)]


def set_bir_item_fields(doc, method=None):
	"""Copy each line's VAT Type (and Purchase Category) from its item when the line has none.

	The form copies them through fetch_from, but documents made by code, import or the API do
	not, and the BIR reports need them on every line.
	"""
	item_meta = frappe.get_meta(f"{doc.doctype} Item")
	if not item_meta.has_field("ph_vat_type"):
		return
	fields = [f for f in ("ph_vat_type", "ph_purchase_category") if item_meta.has_field(f)]
	missing = {
		row.item_code for row in doc.get("items") if row.item_code and any(not row.get(f) for f in fields)
	}
	if not missing:
		return
	values = {
		d.name: d
		for d in frappe.get_all("Item", filters={"name": ("in", list(missing))}, fields=["name", *fields])
	}
	for row in doc.get("items"):
		item = values.get(row.item_code)
		if not item:
			continue
		for fieldname in fields:
			if not row.get(fieldname) and item.get(fieldname):
				row.set(fieldname, item.get(fieldname))
