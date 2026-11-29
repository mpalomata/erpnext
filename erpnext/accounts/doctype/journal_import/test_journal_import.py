# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# See license.txt

import frappe
from frappe.utils import add_days, getdate

from erpnext.accounts.doctype.journal_import.journal_import import read_lines
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Company PH"
HEADER = "Entry Ref,Posting Date,Account,Debit,Credit,Party Type,Party,Cost Center,Remarks"


def attach_csv(lines, name="journal.csv"):
	content = "\n".join([HEADER, *lines]) + "\n"
	return (
		frappe.get_doc({"doctype": "File", "file_name": name, "content": content.encode(), "is_private": 1})
		.insert()
		.file_url
	)


def make_import(lines, **kwargs):
	return frappe.get_doc(
		{"doctype": "Journal Import", "company": COMPANY, "import_file": attach_csv(lines), **kwargs}
	).insert()


class TestJournalImport(ERPNextTestSuite):
	def setUp(self):
		self.day = add_days(getdate(), -1).isoformat()

	def test_clean_file_imports_balanced_entries(self):
		ji = make_import(
			[
				f'_JI-1,{self.day},1101,"1,500.00",,,,,Opening cash',
				f"_JI-1,{self.day},Capital Stocks,,1500,,,,",
				f"_JI-2,{self.day},Cash in Bank - Checking Account,200,,,,Main,Bank interest",
				f"_JI-2,{self.day},Interest Income Bank - _TCPH,,200,,,,",
			],
			submit_entries=1,
		)
		problems = ji.check_file()
		self.assertEqual(problems, 0, [(r.row_no, r.error) for r in ji.rows if r.error])
		ji.reload()
		self.assertEqual(ji.status, "Ready")
		self.assertEqual((ji.entry_count, ji.line_count, ji.total_debit), (2, 4, 1700))
		self.assertEqual(ji.rows[0].account, "1101 - Cash on Hand - _TCPH")
		self.assertEqual(ji.rows[2].cost_center, "Main - _TCPH")

		created = ji.import_entries()
		self.assertEqual(len(created), 2)
		je = frappe.get_doc("Journal Entry", created[0])
		self.assertEqual(je.docstatus, 1)
		self.assertEqual(je.cheque_no, "_JI-1")
		self.assertEqual(je.total_debit, 1500)

		# the same entry refs cannot come in twice
		again = make_import([f"_JI-1,{self.day},1101,10,,,,,", f"_JI-1,{self.day},Capital Stocks,,10,,,,"])
		self.assertEqual(again.check_file(), 2)
		again.reload()
		self.assertIn("already imported", again.rows[0].error)

	def test_problems_are_reported_per_line(self):
		ji = make_import(
			[
				f"_JX-1,{self.day},1101,100,,,,,",
				f"_JX-1,{self.day},Capital Stocks,,90,,,,",  # does not balance
				f"_JX-2,{self.day},No Such Account,50,,,,,",
				f"_JX-2,{self.day},Accounts Receivable - Trade,,50,,,,",  # needs a party
				"_JX-3,not a date,1101,10,,,,,",
				f"_JX-3,{self.day},Current Assets,,10,,,,",  # group account
				f"_JX-4,{self.day},1101,10,10,,,,",  # both sides
				f"_JX-4,{self.day},Capital Stocks,,abc,Supplier,_Nobody,,",
			]
		)
		problems = ji.check_file()
		ji.reload()
		self.assertEqual(ji.status, "Has Problems")
		self.assertEqual(problems, 8)
		errors = {r.row_no: r.error for r in ji.rows}
		self.assertIn("does not balance", errors[2])
		self.assertIn("not found", errors[4])
		self.assertIn("needs a Party", errors[5])
		self.assertIn("not a date", errors[6])
		self.assertIn("is a group", errors[7])
		self.assertIn("not both", errors[8])
		self.assertIn("not a number", errors[9])
		self.assertIn("does not exist", errors[9])
		self.assertRaisesRegex(frappe.ValidationError, "fix every problem", ji.import_entries)

	def test_closed_period_and_missing_columns(self):
		frappe.get_doc(
			{
				"doctype": "Accounting Period",
				"period_name": "_Test JI Lock",
				"company": COMPANY,
				"start_date": self.day,
				"end_date": self.day,
			}
		).insert()
		ji = make_import([f"_JC-1,{self.day},1101,5,,,,,", f"_JC-1,{self.day},Capital Stocks,,5,,,,"])
		self.assertEqual(ji.check_file(), 2)
		ji.reload()
		self.assertIn("closed period", ji.rows[0].error)

		url = (
			frappe.get_doc(
				{"doctype": "File", "file_name": "bad.csv", "content": b"Ref,Date\nA,B\n", "is_private": 1}
			)
			.insert()
			.file_url
		)
		self.assertRaisesRegex(frappe.ValidationError, "Missing", read_lines, url)
