# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Journal Import: bring journal entries in from an Excel or CSV sheet.

"Check File" reads every line into the Lines table and records any problem against it; nothing
is posted. "Import" is only allowed once the check finds no problems, and creates one Journal
Entry per Entry Ref (draft, or submitted when "Submit Entries After Import" is ticked) in a
single transaction: if any entry fails, none are kept.
"""

import datetime
from collections import OrderedDict

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cstr, flt, getdate

TEMPLATE_COLUMNS = (
	"Entry Ref",
	"Posting Date",
	"Account",
	"Debit",
	"Credit",
	"Party Type",
	"Party",
	"Cost Center",
	"Remarks",
)
REQUIRED_COLUMNS = ("Entry Ref", "Posting Date", "Account", "Debit", "Credit")
PARTY_TYPES = ("Customer", "Supplier", "Employee", "Shareholder")
MAX_LINES = 5000


class JournalImport(Document):
	def validate(self):
		if self.has_value_changed("import_file") or self.has_value_changed("company"):
			if self.status == "Imported":
				frappe.throw(_("This import is done; create a new Journal Import for another file"))
			self.status = "Not Checked"

	@frappe.whitelist()
	def check_file(self):
		self.check_permission("write")
		if self.status == "Imported":
			frappe.throw(_("This file has already been imported"))
		lines = read_lines(self.import_file)
		self.set("rows", [])
		for line in lines:
			self.append("rows", line)
		problems = JournalChecker(self.company, self.name).check(self.rows)
		self.update_summary(problems)
		# Rows keep what the sheet says (e.g. a party that does not exist) so the problem can be shown.
		self.flags.ignore_links = True
		self.save()
		return problems

	def update_summary(self, problems):
		self.line_count = len(self.rows)
		self.entry_count = len({r.entry_ref for r in self.rows if r.entry_ref})
		self.problem_count = problems
		self.total_debit = sum(flt(r.debit) for r in self.rows)
		self.status = "Has Problems" if problems or not self.rows else "Ready"

	@frappe.whitelist()
	def import_entries(self):
		self.check_permission("write")
		if self.status != "Ready":
			frappe.throw(_("Check the file and fix every problem before importing"), title=_("Not Ready"))
		if not frappe.has_permission("Journal Entry", "create"):
			frappe.throw(_("You are not allowed to create Journal Entries"), frappe.PermissionError)

		# Re-check: accounts, periods or earlier imports may have changed since the last check.
		problems = JournalChecker(self.company, self.name).check(self.rows)
		if problems:
			frappe.throw(
				_("{0} lines now have problems. Run Check File again to see them.").format(problems),
				title=_("Not Ready"),
			)

		created = []
		for entry_ref, rows in group_by_entry(self.rows).items():
			je = make_journal_entry(self.company, entry_ref, rows, self.name)
			je.insert()
			if self.submit_entries:
				je.submit()
			for row in rows:
				row.journal_entry = je.name
			created.append(je.name)

		self.status = "Imported"
		self.save()
		return created


def group_by_entry(rows):
	grouped = OrderedDict()
	for row in rows:
		grouped.setdefault(row.entry_ref, []).append(row)
	return grouped


def make_journal_entry(company, entry_ref, rows, import_name):
	je = frappe.new_doc("Journal Entry")
	je.company = company
	je.voucher_type = "Journal Entry"
	je.posting_date = rows[0].posting_date
	je.cheque_no = entry_ref
	je.cheque_date = rows[0].posting_date
	remarks = [r.remarks for r in rows if r.remarks]
	je.user_remark = (
		remarks[0] if remarks else _("Imported from {0}, entry {1}").format(import_name, entry_ref)
	)
	for row in rows:
		je.append(
			"accounts",
			{
				"account": row.account,
				"party_type": row.party_type or None,
				"party": row.party or None,
				"cost_center": row.cost_center or None,
				"debit_in_account_currency": flt(row.debit),
				"credit_in_account_currency": flt(row.credit),
				"user_remark": row.remarks,
			},
		)
	return je


# ---------------------------------------------------------------------- reading


def read_lines(file_url):
	"""Return one dict per non-empty sheet line, keyed by Journal Import Row fieldnames."""
	if not file_url:
		frappe.throw(_("Attach a file first"))
	sheet = read_sheet(file_url)
	if not sheet:
		frappe.throw(_("The file is empty"))

	header_idx = next(
		(i for i, row in enumerate(sheet) if any(cstr(c).strip() for c in row)),
		None,
	)
	if header_idx is None:
		frappe.throw(_("The file is empty"))
	headers = [cstr(c).strip().lower() for c in sheet[header_idx]]
	missing = [c for c in REQUIRED_COLUMNS if c.lower() not in headers]
	if missing:
		frappe.throw(
			_("The first row must be the column headings. Missing: {0}").format(", ".join(missing)),
			title=_("Wrong Columns"),
		)
	index = {c: headers.index(c.lower()) for c in TEMPLATE_COLUMNS if c.lower() in headers}

	def cell(row, column):
		i = index.get(column)
		return row[i] if i is not None and i < len(row) else None

	lines = []
	for sheet_row_no, row in enumerate(sheet[header_idx + 1 :], start=header_idx + 2):
		if not any(cstr(c).strip() for c in row):
			continue
		lines.append(
			{
				"row_no": sheet_row_no,
				"entry_ref": cstr(cell(row, "Entry Ref")).strip(),
				"posting_date": cell(row, "Posting Date"),
				"account_text": cstr(cell(row, "Account")).strip(),
				"debit": cell(row, "Debit"),
				"credit": cell(row, "Credit"),
				"party_type": cstr(cell(row, "Party Type")).strip(),
				"party": cstr(cell(row, "Party")).strip(),
				"cost_center": cstr(cell(row, "Cost Center")).strip(),
				"remarks": cstr(cell(row, "Remarks")).strip(),
			}
		)
	if len(lines) > MAX_LINES:
		frappe.throw(_("A file can hold at most {0} lines; split it into smaller files").format(MAX_LINES))
	return lines


def read_sheet(file_url):
	from frappe.utils.csvutils import read_csv_content
	from frappe.utils.xlsxutils import read_xlsx_file_from_attached_file

	file_doc = frappe.get_doc("File", {"file_url": file_url})
	extension = (file_doc.file_name or file_url).rsplit(".", 1)[-1].lower()
	if extension == "xlsx":
		return read_xlsx_file_from_attached_file(fcontent=file_doc.get_content())
	if extension == "csv":
		return read_csv_content(file_doc.get_content())
	frappe.throw(_("Use an .xlsx or .csv file"), title=_("Wrong File Type"))


# ---------------------------------------------------------------------- checking


class JournalChecker:
	def __init__(self, company, import_name=None):
		self.company = company
		self.import_name = import_name
		self.abbr = frappe.get_cached_value("Company", company, "abbr")
		self.company_currency = frappe.get_cached_value("Company", company, "default_currency")

	def check(self, rows):
		"""Normalise each row in place and set its `error`. Returns the number of rows with problems."""
		for row in rows:
			errors = []
			self.check_row(row, errors)
			row.error = "; ".join(errors) or None
		self.check_entries(rows)
		return sum(1 for r in rows if r.error)

	def check_row(self, row, errors):
		if not row.entry_ref:
			errors.append(_("Entry Ref is empty"))

		row.posting_date = parse_date(row.posting_date, errors)

		row.debit = parse_amount(row.debit, _("Debit"), errors)
		row.credit = parse_amount(row.credit, _("Credit"), errors)
		if row.debit and row.credit:
			errors.append(_("Put an amount in Debit or Credit, not both"))
		elif not row.debit and not row.credit and not errors:
			errors.append(_("Debit and Credit are both empty"))

		account = self.resolve_account(row.account_text or row.account, errors)
		row.account = account.name if account else None

		if row.posting_date:
			self.check_date(row.posting_date, errors)

		if account:
			needs_party = account.account_type in ("Receivable", "Payable")
			if needs_party and not (row.party_type and row.party):
				errors.append(_("Account {0} needs a Party Type and Party").format(account.name))
			if account.account_currency and account.account_currency != self.company_currency:
				errors.append(
					_("Account {0} is in {1}; only {2} accounts can be imported").format(
						account.name, account.account_currency, self.company_currency
					)
				)

		if row.party_type or row.party:
			if row.party_type not in PARTY_TYPES:
				errors.append(_("Party Type must be one of {0}").format(", ".join(PARTY_TYPES)))
			elif not row.party:
				errors.append(_("Party is empty"))
			elif not frappe.db.exists(row.party_type, row.party):
				errors.append(_("{0} {1} does not exist").format(_(row.party_type), row.party))

		if row.cost_center:
			row.cost_center = self.resolve_cost_center(row.cost_center, errors)

	def resolve_account(self, text, errors):
		if not text:
			errors.append(_("Account is empty"))
			return None
		fields = ["name", "is_group", "disabled", "account_type", "account_currency", "freeze_account"]
		suffix = f" - {self.abbr}"
		candidates = [
			{"name": text, "company": self.company},
			{"name": f"{text}{suffix}", "company": self.company},
			{"account_number": text, "company": self.company},
			{"account_name": text, "company": self.company},
		]
		if text.endswith(suffix):
			# "Interest Income Bank - ABC" for "4101 - Interest Income Bank - ABC"
			candidates.append({"account_name": text[: -len(suffix)], "company": self.company})
		for filters in candidates:
			matches = frappe.get_all("Account", filters=filters, fields=fields, limit=5)
			if len(matches) > 1:
				# Charts often name a group and its only ledger alike; the ledger is the one meant.
				ledgers = [m for m in matches if not m.is_group]
				if len(ledgers) == 1:
					matches = ledgers
			if len(matches) == 1:
				account = matches[0]
				break
			if len(matches) > 1:
				errors.append(_("Account {0} matches more than one account; use its full name").format(text))
				return None
		else:
			errors.append(_("Account {0} not found in {1}").format(text, self.company))
			return None

		if account.is_group:
			errors.append(_("Account {0} is a group; use one of its ledger accounts").format(account.name))
		if account.disabled:
			errors.append(_("Account {0} is disabled").format(account.name))
		if account.freeze_account == "Yes":
			errors.append(_("Account {0} is frozen").format(account.name))
		return account

	def resolve_cost_center(self, text, errors):
		for name in (text, f"{text} - {self.abbr}"):
			cc = frappe.db.get_value(
				"Cost Center", {"name": name, "company": self.company}, ["name", "is_group"], as_dict=1
			)
			if cc:
				if cc.is_group:
					errors.append(_("Cost Center {0} is a group").format(cc.name))
				return cc.name
		errors.append(_("Cost Center {0} not found in {1}").format(text, self.company))
		return None

	def check_date(self, posting_date, errors):
		from erpnext.accounts.utils import get_fiscal_years

		if not get_fiscal_years(posting_date, company=self.company, raise_on_missing=False):
			errors.append(_("No fiscal year covers {0}").format(frappe.format(posting_date, "Date")))
			return

		ap = frappe.qb.DocType("Accounting Period")
		cd = frappe.qb.DocType("Closed Document")
		closed = (
			frappe.qb.from_(ap)
			.join(cd)
			.on(cd.parent == ap.name)
			.select(ap.name)
			.where(
				(ap.company == self.company)
				& (ap.disabled == 0)
				& (cd.document_type == "Journal Entry")
				& (cd.closed == 1)
				& (ap.start_date <= posting_date)
				& (ap.end_date >= posting_date)
			)
		).run(pluck=True)
		if closed:
			errors.append(
				_("{0} falls in the closed period {1}").format(frappe.format(posting_date, "Date"), closed[0])
			)

	def check_entries(self, rows):
		"""Checks that need every line of an entry: balance, one date, and not imported before."""
		for entry_ref, entry_rows in group_by_entry(rows).items():
			if not entry_ref:
				continue
			problems = []
			debit = flt(sum(flt(r.debit) for r in entry_rows), 2)
			credit = flt(sum(flt(r.credit) for r in entry_rows), 2)
			if debit != credit:
				problems.append(
					_("Entry {0} does not balance: debits {1}, credits {2}").format(entry_ref, debit, credit)
				)
			if len(entry_rows) < 2:
				problems.append(_("Entry {0} has only one line").format(entry_ref))
			dates = {r.posting_date for r in entry_rows if r.posting_date}
			if len(dates) > 1:
				problems.append(_("Entry {0} has lines on different dates").format(entry_ref))
			previous = self.previously_imported(entry_ref)
			if previous:
				problems.append(_("Entry {0} was already imported as {1}").format(entry_ref, previous))
			if problems:
				for r in entry_rows:
					r.error = "; ".join(filter(None, [r.error, *problems]))

	def previously_imported(self, entry_ref):
		jir = frappe.qb.DocType("Journal Import Row")
		ji = frappe.qb.DocType("Journal Import")
		je = frappe.qb.DocType("Journal Entry")
		query = (
			frappe.qb.from_(jir)
			.join(ji)
			.on(ji.name == jir.parent)
			.join(je)
			.on(je.name == jir.journal_entry)
			.select(je.name)
			.where(
				(jir.parenttype == "Journal Import")
				& (ji.company == self.company)
				& (jir.entry_ref == entry_ref)
				& (je.docstatus < 2)
			)
			.limit(1)
		)
		if self.import_name:
			query = query.where(ji.name != self.import_name)
		found = query.run(pluck=True)
		return found[0] if found else None


def parse_date(value, errors):
	if value in (None, ""):
		errors.append(_("Posting Date is empty"))
		return None
	if isinstance(value, datetime.datetime):
		return value.date()
	if isinstance(value, datetime.date):
		return value
	try:
		return getdate(cstr(value).strip())
	except Exception:
		errors.append(_("Posting Date {0} is not a date").format(value))
		return None


def parse_amount(value, label, errors):
	if value in (None, ""):
		return 0
	if isinstance(value, int | float):
		amount = float(value)
	else:
		text = cstr(value).strip().replace(",", "").replace("₱", "")
		negative = text.startswith("(") and text.endswith(")")
		text = text.strip("()")
		try:
			amount = float(text) if text else 0
		except ValueError:
			errors.append(_("{0} {1} is not a number").format(label, value))
			return 0
		if negative:
			amount = -amount
	if amount < 0:
		errors.append(_("{0} cannot be negative").format(label))
		return 0
	return flt(amount, 2)


@frappe.whitelist()
def download_template():
	from frappe.utils.xlsxutils import build_xlsx_response

	data = [
		list(TEMPLATE_COLUMNS),
		["JV-0001", "2026-01-31", "Cash on Hand", 1000, "", "", "", "", "Opening cash"],
		["JV-0001", "2026-01-31", "Capital Stocks", "", 1000, "", "", "", "Opening cash"],
	]
	build_xlsx_response(data, "journal_import_template")
