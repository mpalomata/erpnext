# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""The month-end bookkeeping process flow, step by step.

Each step lists its owner and its control points. A control point with a check name is checked
automatically (see month_end_checks.py); the others are ticked by their owner. "Reviewer" is the
supervisor who reviews the close (Accounts Manager, not the bookkeeper).
"""

BOOKKEEPER = "Bookkeeper"
REVIEWER = "Reviewer"

# (step, phase, owner, key activities, [(check_name or None, control point), ...])
STEPS = (
	(
		"1",
		"Start",
		BOOKKEEPER,
		"Start the month-end close.",
		[("schedule_set", "Closing schedule set (closing deadline and reviewer)")],
	),
	(
		"2",
		"Collect & Validate Source Documents",
		BOOKKEEPER,
		"Gather vouchers, invoices, official receipts, payroll summaries and bank statements.",
		[
			(None, "Physical completeness check: every source document for the month is on hand"),
			(
				"supporting_documents",
				"Supporting vouchers attached to purchase invoices, payments, journal entries and investment transactions",
			),
		],
	),
	(
		"3",
		"Record in Books of Original Entry",
		BOOKKEEPER,
		"Record the month's transactions; they appear in the Cash Receipts, Cash Disbursements, "
		"Sales, Purchase and General Journals (BIR Books of Accounts).",
		[
			("draft_documents", "Every transaction recorded and submitted (no drafts left)"),
			("voucher_sequence", "Sequential voucher numbers (no gaps)"),
			("voucher_balance", "Debit = credit on every voucher"),
		],
	),
	(
		"4",
		"Post Journals to General Ledger",
		BOOKKEEPER,
		"Submitted entries post to the General Ledger automatically; check the journals against it.",
		[
			(None, "Cross-footing: journal column totals agree with the General Ledger"),
			("posting_references", "Posting references: every ledger line traces to a submitted voucher"),
		],
	),
	(
		"5",
		"Prepare Unadjusted Trial Balance",
		BOOKKEEPER,
		"Run the Trial Balance before adjustments.",
		[("tb_unadjusted", "Unadjusted trial balance: total debits = total credits")],
	),
	(
		"6",
		"Perform Reconciliations & Record Adjustments",
		BOOKKEEPER,
		"Bank and sub-ledger reconciliations; adjusting journal entries for accruals, deferrals, "
		"depreciation and amortisation.",
		[
			("bank_reconciliation", "Bank reconciliation: every bank transaction matched"),
			(
				"subledger_reconciliation",
				"Receivable and payable sub-ledgers agree with their control accounts",
			),
			("investment_prices", "Month-end prices recorded for every investment held"),
			("depreciation", "Depreciation and amortisation posted"),
			(None, "Accruals and deferrals posted"),
			(None, "Reconciliation schedules signed"),
		],
	),
	(
		"6",
		"Perform Reconciliations & Record Adjustments",
		REVIEWER,
		"Authorise the adjusting entries.",
		[(None, "Adjusting entry vouchers authorised")],
	),
	(
		"7",
		"Post AJEs & Prepare Adjusted Trial Balance",
		BOOKKEEPER,
		"Run the Trial Balance after adjustments.",
		[("tb_adjusted", "Adjusted trial balance: debits = credits")],
	),
	(
		"8",
		"Supervisory Review & Error Assessment",
		REVIEWER,
		"Review calculations, ledger postings and adjusting entries.",
		[
			(None, "Sample vouchers verified"),
			("review_recorded", "Error assessment complete (review outcome recorded)"),
		],
	),
	(
		"9",
		"Decision: Errors / Out-of-Balance Found?",
		REVIEWER,
		"Errors found: trace and correct (9a). No errors: go on to the financial statements.",
		[("discrepancy_log", "Discrepancy reconciliation log complete")],
	),
	(
		"9a",
		"Trace & Correct Entries",
		BOOKKEEPER,
		"Post correcting entries for every error in the log.",
		[("corrections_approved", "Corrections approved by the supervisor")],
	),
	(
		"10",
		"Prepare Financial Statements",
		BOOKKEEPER,
		"Balance Sheet, Income Statement, Cash Flow Statement and Statement of Equity.",
		[
			("fs_cross_tie", "Financial statement cross-tie: the Balance Sheet balances"),
			(None, "Schedule matching: supporting schedules agree with the statements"),
		],
	),
	(
		"11",
		"Post Closing Entries & Close Ledger",
		BOOKKEEPER,
		"Close revenue and expense to retained earnings (Period Closing Voucher).",
		[
			("nominal_zeroed", "Nominal accounts zeroed"),
			("tb_post_closing", "Post-closing trial balance balanced"),
		],
	),
	(
		"12",
		"End",
		BOOKKEEPER,
		"Sign off the close.",
		[("period_secured", "Period secured (month locked at sign-off)")],
	),
)

# Steps that must be complete before the supervisory review.
BEFORE_REVIEW = ("1", "2", "3", "4", "5", "6", "7")
# Steps that must be complete before the closing entries.
BEFORE_CLOSING = (*BEFORE_REVIEW, "8", "9", "9a", "10")


def default_tasks():
	for step, phase, owner, activities, controls in STEPS:
		for check_name, control in controls:
			yield {
				"step": step,
				"phase": phase,
				"owner_role": owner,
				"activities": activities,
				"check_name": check_name,
				"task": control,
				"status": "Open",
			}
