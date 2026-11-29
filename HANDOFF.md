# Handoff: Philippine accounting features (client proposal, 25 Nov 2026)

This branch adds the accounting features from `Client_Proposal (3).pptx` that stock ERPNext does
not already have. The client is MPIH, MPICC, MRPC and future companies, all in the Philippines.

**State:** branch `mmp-initial-changes`. The first round of work is committed as `aa084b2759`
("Initial changes"). The 12-step month-end close and the investment-company navigation (below)
are uncommitted on top of it. All 36 new tests pass on a Frappe `develop` bench, and so do the
ERPNext suites this branch touches (see [Testing](#testing)). It runs locally only; there is no
deployment set up, by decision.

## What the proposal asks for, and where it stands

| Proposal item (slide 2) | Status | Where |
|---|---|---|
| 1. Books and month-end close, with review and sign-off | **Built.** Ledgers, bank matching and period closing were already in ERPNext. Month End Close follows the client's 12-step bookkeeping process flow (`month_end_workflow.jpg`): control points per step, a supervisor review, a discrepancy log with approved corrections, closing entries and a lock on the month | Month End Close |
| 2. Investments: stocks, bonds, funds, deposits; dividends, interest and gains worked out | **Built** (core). See limits below | Investment Security / Price / Settings / Transaction; two reports |
| 3. Many companies, each with its own books | **Already in ERPNext.** Regional setup now runs for each new Philippine company | `regional/philippines/setup.py` |
| 4. Philippine taxes: VAT, withholding, investment taxes, figures for every BIR form | **Partly built**: VAT (2550Q), expanded withholding (0619-E, 1601-EQ, QAP, 2307), final tax / stock transaction tax / capital gains tax on investments. Other forms are not built yet (see below) | BIR reports, Philippines Tax Settings |
| 5. Reports and printing: financial statements and BIR books for any period, in Excel | **Built.** Financial statements were already in ERPNext; BIR Books of Accounts added. Every report exports to Excel from the report menu | BIR Books of Accounts |
| 6. Bring in existing Excel records, checked before they go in | **Built** for journal entries | Journal Import |
| Slide 3: payroll and timekeeping (optional) | **Not started.** Belongs in the Frappe HRMS app, not ERPNext | — |
| Slides 8–9: hosting | **Not set up.** Local only for now; see [Local setup](#local-setup) | `scripts/` |
| Not in the proposal: an investment company does not use stock, manufacturing, CRM, etc. | **Built.** Those modules are hidden from every user except Administrator, and their analytics (plus trading and other-country reports) are disabled; nothing is deleted | Investment Company Settings |

## How each feature works

### Investments (`erpnext/accounts/doctype/investment_*`)

- **Investment Security**: one per stock, bond, fund or deposit. Its type decides the taxes. It
  can override the company's tax rates.
- **Investment Settings**: one per company: the ledger accounts and the default tax rates. These
  are created automatically for companies on the Philippines chart of accounts.
- **Investment Price**: the market price on a date, used for holdings value and the month-end check.
- **Investment Transaction** (submittable): Buy, Sell, Dividend or Interest. It posts its own GL entries.
  - Holdings use **weighted-average cost**. The position is rebuilt from submitted Buys and Sells in
    date order (`get_position`), with no separate stock ledger.
  - **A Buy or Sell can only be submitted or cancelled when no later Buy or Sell of that security
    exists for the company.** This keeps average cost and the stored "units held after" correct.
    Older trades must be entered in date order, or the later ones cancelled first.
  - Sell: gain = proceeds − average cost. Broker fees and stock transaction tax are expensed
    separately. Listed shares get stock transaction tax on gross proceeds. Unlisted shares get
    capital gains tax on (proceeds − fees − cost), which is accrued to a payable for BIR 1707.
  - Dividend and Interest: final tax = rate × gross. The bank deposit is the net amount and the
    final tax is posted to an expense.
  - Purchase fees are added to cost by default (a setting turns this off).
  - It is a period-closing doctype (`hooks.py`), so closed Accounting Periods block it.
- Reports: **Investment Holdings** (units, cost, latest price, market value, unrealized gain) and
  **Investment Income Register** (sales, dividends and interest with every tax).

Not built: interest accrual between coupon dates, posting mark-to-market gains to the ledger
(unrealized gain is report-only), stock splits and stock dividends, bond premium/discount
amortization, automatic maturity of time deposits, and securities in a foreign currency (the
Currency field exists, but every amount is in company currency).

### Month End Close (`erpnext/accounts/doctype/month_end_close`)

Built around the client's *Month-End Manual Bookkeeping Process Flow* (`month_end_workflow.jpg`).
`month_end_steps.py` lists the twelve steps. Each control point in the image is one checklist row,
with its step, phase, owner (Bookkeeper or Reviewer) and key activities. `month_end_checks.py`
holds the automatic checks; **Run Checks** re-runs them.

| Step | Owner | Control points (auto = checked by the system) |
|---|---|---|
| 1 Start | Bookkeeper | Closing schedule set: closing deadline and reviewer chosen (auto) |
| 2 Collect & validate source documents | Bookkeeper | Physical completeness check; supporting vouchers attached to purchase invoices, payments, journal entries and investment transactions (auto) |
| 3 Record in books of original entry | Bookkeeper | No drafts left (auto); sequential voucher numbers, no gaps (auto); debit = credit on every voucher (auto) |
| 4 Post journals to GL | Bookkeeper | Cross-footing against the BIR Books; every ledger line traces to a submitted voucher (auto) |
| 5 Unadjusted trial balance | Bookkeeper | Debits = credits (auto; total is kept on the form) |
| 6 Reconciliations & adjustments | Bookkeeper / Reviewer | Bank reconciliation (auto); receivable/payable sub-ledgers agree with control accounts (auto); investment prices (auto); depreciation posted (auto); accruals and deferrals; reconciliation schedules signed; AJE vouchers authorised (Reviewer) |
| 7 Adjusted trial balance | Bookkeeper | Debits = credits after adjustments (auto; total is kept) |
| 8 Supervisory review | Reviewer | Sample vouchers verified; error assessment complete (the review outcome) |
| 9 Decision: errors found? | Reviewer | Discrepancy log complete |
| 9a Trace & correct | Bookkeeper | Corrections approved by the supervisor |
| 10 Financial statements | Bookkeeper | Cross-tie: the Balance Sheet balances (auto, with the figures); schedule matching |
| 11 Closing entries | Bookkeeper | Nominal accounts zeroed (auto); post-closing trial balance balanced (auto) |
| 12 End | Bookkeeper | Period secured: the month is locked at sign-off |

How it runs:

- **Owners.** The bookkeeper is whoever creates the close. The reviewer is chosen on the form
  and must be an Accounts Manager other than the bookkeeper. Only the reviewer can tick Reviewer
  rows, record the review and approve corrections.
- **Automatic rows** can't be ticked by hand. A failing check can be overridden by marking it
  Not Applicable with a note (for example, a voucher number lost to a deleted draft). The
  override survives re-runs and its result says "overridden".
- **Review (step 8)** is only possible once steps 1–7 are complete. The reviewer records "No
  Errors Found" or "Errors Found".
- **Errors (9/9a).** Each error goes in the Discrepancy Log. The bookkeeper posts a correcting
  journal entry and links it, which marks the row Corrected. The reviewer clicks **Approve
  Corrections**. Approved rows cannot be changed.
- **Closing entries (step 11).** Once steps 1–10 are done, **Post Closing Entries** creates and
  submits a Period Closing Voucher from the day after the last close (or the start of the fiscal
  year) to the month end, into the Retained Earnings account. ERPNext posts its ledger lines in a
  background job, so a worker must be running (`--serve` starts one); press Run Checks again when
  it finishes. Untick "Post Closing Entries" to skip this step for a month.
- **Sign-off (step 12)** is submitting the close, which only Accounts Managers can do. It needs
  every control point done or not applicable, and creates (or re-enables) an Accounting Period
  that locks the month.
- **Cancelling** a signed-off close reopens the month: the Accounting Period is disabled and the
  closing entries are cancelled. ERPNext only lets you cancel the latest closing entries, so
  months reopen latest first.
- **Status** shows the stage: In Progress → Ready for Review → Corrections (if errors) → Closing →
  Ready to Sign Off → Closed.
- **Books & Reports** opens each step's report for the month: the five journals, the General
  Ledger, the Trial Balance, AR/AP, Investment Holdings, the Balance Sheet, the Income Statement
  and Cash Flow.

Not built: ERPNext has no Statement of Changes in Equity report (step 10 lists it; the equity
section of the Balance Sheet is the closest). "Cross-footing" and "schedule matching" stay
manual, because the system's journals post to the ledger by construction.

### Investment Company Settings (`erpnext/accounts/doctype/investment_company_settings`)

These settings hide the ERPNext modules an investment company does not use: Selling, Buying,
Stock, Manufacturing, Projects, Quality Management, CRM, Support, Portal, Maintenance,
Subcontracting, Telephony and EDI. It is on by default and re-applied on every migrate.

- The settings drive a Module Profile, "Investment Company", which every System User without a
  profile of their own gets, including users added later. Administrator is never given it, so
  someone can always see everything.
- Hiding is navigation only: the module's dock entry and sidebar disappear. Permissions and data
  are untouched. Customer, Supplier and Item belong to hidden modules but are needed for
  invoices, so the **Investments** sidebar links to them.
- Untick the setting to show everything again, or edit the list. Accounts, Setup, Regional and
  Assets can't be hidden.
- **Analytics.** With "Disable Analytics an Investment Company Does Not Use" ticked (the
  default), every standard report of a hidden module is disabled: about 130 stock,
  manufacturing, selling, buying, CRM, projects and support reports, including Production,
  Sales, Purchase and Stock Analytics. So are the trading and other-country reports in visible
  modules (item-wise registers, gross profit, POS, sales and purchase trends, UAE, US 1099, South
  Africa, Italy, India TDS); that list is editable. A disabled report can't be opened, even by
  Administrator, and its sidebar links drop out. That makes 149 reports on the local site.
  "Keep These Reports" lists exceptions. The core statements, the investment reports and the BIR
  reports can't be disabled. Profitability Analysis stays on, for profit by cost centre or
  portfolio.
- **Undoing.** The settings record which reports they disabled, so unticking re-enables exactly
  those and leaves alone any report someone disabled by hand. Dashboards and charts of hidden
  modules disappear with the modules; the Accounts dashboards stay.
- **ERPNext's own test suite.** About eight upstream test files open trading reports, so
  `scripts/local_test.sh --all` switches analytics off for the run and back on afterwards
  (`set_unused_analytics`).
- The profile's block list is written directly rather than through Module Profile's own save.
  That save hands the user update to a background job and locks the profile until a worker runs
  it, which broke migrates on a bench without workers.

The dock now has two more entries after Accounts: **Investments** (transactions, securities,
prices, reports, customers/suppliers/items, settings) and **Month End & BIR** (Month End Close,
Journal Import, closing vouchers, accounting periods, the BIR books and returns, tax settings).
They are Accounts sidebars (`accounts/sidebar/`) listed in `dock/erpnext/erpnext.json`.

### Journal Import (`erpnext/accounts/doctype/journal_import`)

- Attach an .xlsx or .csv using the template (**Download Template**), then **Check File**, then **Import**.
- Check File reads every line into the Lines table and records any problem against it, without
  posting anything. It checks dates, amounts, debit-or-credit, the account (by full name, name +
  company suffix, number or plain name; preferring the single ledger when a group shares the
  name), group/disabled/frozen accounts, a party where receivable/payable needs one, cost centre,
  fiscal year, closed periods, foreign-currency accounts, that each Entry Ref balances, sits on one
  date and has two or more lines, and that it was not imported before.
- Import re-checks, then makes one Journal Entry per Entry Ref (draft, or submitted if ticked) in
  one transaction. The Entry Ref goes into the entry's Reference No (`cheque_no`).
- A file can have at most 5000 lines, and the import runs inside the request. A larger file
  needs a background job.

### Philippines regional module (`erpnext/regional/philippines`, `regional/doctype/philippines_*`)

`setup()` runs when a company in the Philippines is created, and the patch
`patches/v16_0/setup_philippines_regional.py` runs it for existing companies. It:

- adds custom fields: VAT Type and Purchase Category on Item and invoice lines, ATC on Tax
  Withholding Category, TIN branch code on Company/Supplier/Customer, and RDO code on Company;
- creates **Philippines Tax Settings** (output/input VAT accounts, EWT payable, CWT receivable);
- creates six corporate **EWT categories** with ATC codes (WC010, WC011, WC100, WC120, WC158,
  WC160), linked to the company's EWT payable account;
- creates the investment tax accounts and **Investment Settings**.

Setup only creates these when the company uses the "Philippines" chart, because it looks
accounts up by name. Other charts need Philippines Tax Settings and Investment Settings filled
in by hand.

On invoices, `utils.set_bir_item_fields` (a validate hook) copies VAT Type and Purchase Category
from the item onto any line left blank. This matters for invoices made by import or the API. The
line fields deliberately have no default and start with a blank option: Frappe gives a Select
field its first option when there is no default, and that would stop the copy.

The VAT templates in `setup/setup_wizard/data/country_wise_tax.json` now post to the chart's
own *VAT Output Tax* (2201) and *VAT Input Tax - Goods* (1611) accounts. Before, sales and
purchases both posted to a new generic "VAT" liability account.

**BIR reports** (Regional module; Philippine companies only):

| Report | For | Source |
|---|---|---|
| BIR VAT Return | 2550Q figures | invoice lines by VAT Type / Purchase Category; VAT from ledger balances of the VAT accounts |
| BIR Withholding Tax Summary | 1601-EQ, plus each month's tax for 0619-E | Tax Withholding Entry rows on supplier invoices, payments and JEs |
| BIR Alphalist of Payees | QAP attached to 1601-EQ | same, by supplier and ATC |
| BIR 2307 Certificate | 2307 for one supplier and quarter; Print gives a certificate layout | same |
| BIR Books of Accounts | General Journal, General Ledger, Sales, Purchase, Cash Receipts, Cash Disbursements | GL entries and invoices |

The Books classify each voucher by its net movement on Bank/Cash accounts: money in goes to Cash
Receipts, money out to Cash Disbursements, and anything else (except invoices) to the General
Journal.

## Needs the client's accountant before go-live

The proposal plans for the accountant to check tax figures. These are defaults in the code, not
checked against current BIR rules:

- EWT ATC codes and rates in `regional/philippines/setup.py` (`EWT_CATEGORIES`). The 10%/15%
  professional-fee split depends on the payee's gross income.
- Investment rates in Investment Settings: 20% final tax on interest, 0% on dividends between
  domestic corporations, 0.6% stock transaction tax, 15% capital gains tax on unlisted shares.
- VAT return lines are labelled by description, not numbered to the current 2550Q item numbers.
  The accountant should map them once against the form.
- Which Tax Withholding Entry statuses count as withheld (`WITHHOLDING_STATUSES` in `utils.py`).

## Not built yet (next work, in suggested order)

1. **More BIR outputs:** SAWT (tax withheld *from* the companies; the CWT receivable account is
   already in settings), SLSP (summary list of sales/purchases), 1601-FQ, figures for the annual
   1702, and the BIR's DAT file formats for alphalists if they file electronically.
2. **BIR registration of the system (CAS):** loose-leaf/bound-book page numbering and print
   control. The client files the registration; we supply the printouts.
3. **Investment gaps** listed above, starting with interest accrual and mark-to-market posting
   if their auditors expect them.
4. **Background job** for Journal Import, for files over a few thousand lines.
5. **Payroll and timekeeping** (optional, slide 3): install Frappe HRMS and build Philippine
   payroll (SSS, PhilHealth, Pag-IBIG tables, withholding on compensation, 13th-month pay, bank
   payroll file, 1601-C/2316/alphalist). This is a separate app and a separate estimate.
6. **Hosting and deployment** (slides 8–9): not set up. Only the local Docker bench exists.

## Changes to existing ERPNext code

These are small changes, each needed by the features above:

- `accounts/doctype/accounting_period/accounting_period.py`: an **upstream bug fix**. An
  Accounting Period inserted without a closed-documents list crashed (`'dict' object has no
  attribute 'document_type'`). Month End Close depends on that path.
- `setup/doctype/company/company.py`: deleting a company now also deletes its Investment
  Settings and Philippines Tax Settings. Without this, deleting a Philippine company failed
  (found by `test_company`).
- `hooks.py`: Investment Transaction added to `period_closing_doctypes`; invoice validate hook;
  `after_migrate` re-applies Investment Company Settings; a User `on_update` hook gives new
  System Users the module profile.
- `dock/erpnext/erpnext.json`: the Investments and Month End & BIR dock entries.
- `setup/setup_wizard/data/country_wise_tax.json`: Philippine VAT templates (see above).
- `setup/doctype/company/test_records.json`: test company `_Test Company PH`.
- `patches.txt`: the regional setup patch.

Upstream ERPNext could take the first two as pull requests.

## Testing

| Suite | Tests | Result |
|---|---|---|
| `accounts.doctype.investment_transaction.test_investment_transaction` | 10 | pass |
| `accounts.doctype.month_end_close.test_month_end_close` (the 12-step flow end to end: checks, overrides, owner rules, review, corrections, closing entries, sign-off, reopen) | 5 | pass |
| `accounts.doctype.investment_company_settings.test_investment_company_settings` (modules and analytics) | 7 | pass |
| `accounts.doctype.journal_import.test_journal_import` | 3 | pass |
| `regional.philippines.test_philippines` (setup + every BIR report on real invoices) | 7 | pass |
| `accounts.doctype.accounting_period.test_accounting_period` | 3 | pass |
| Regression: tax_withholding_category (55), journal_entry (41), period_closing_voucher (26), trial_balance (12), general_ledger (16), employee (36), permission patches (7), uae_vat_201 (11), test_regional (1), test_company (Philippines COA and country-template tests) | — | pass |

The full ERPNext suite has not been run, because it takes hours. Run `scripts/local_test.sh --all`
before merging upstream changes. The JavaScript form scripts and the 2307 print template have not
been tried in a browser. Use `scripts/local_test.sh --serve` and click through each feature
before a demo.

## Local setup

```bash
scripts/setup_venv.sh            # once: .venv with bench CLI, ruff, pre-commit
scripts/local_test.sh            # lint + build the Docker bench (first run ~15 min) + run the tests
scripts/local_test.sh --serve    # run the site and a background worker at http://localhost:8000
scripts/local_test.sh --down     # stop; add --volumes to wipe the bench and database
```

Logins on the local site (to log out, click your avatar at the bottom of the left dock, then
**Logout**, or open `/api/method/web_logout`):

| User | Password | Use |
|---|---|---|
| Administrator | admin | Sees every module (never gets the investment-company profile) |
| bookkeeper@example.com | demo1234 | Accounts User: prepares the month-end close; sees the trimmed desk |
| reviewer@example.com | demo1234 | Accounts Manager: the supervisor who reviews and approves |

`scripts/local/demo_setup.py`, which `--serve` runs, sets up the local site for the Philippines:
the country, the Philippine Peso (₱) as the currency and Asia/Manila as the time zone. It also
creates **Demo Investment Co.** (PHP, Philippines chart) as the default company, which runs the
regional setup, and the two demo users, who default to that company. All of this exists only on
the local site. The `_Test …` companies in rupees and dollars are ERPNext's test fixtures; leave
them alone.

A real site gets the peso from its company. In the setup wizard, choose Philippines and PHP, or
create each company with country Philippines and currency PHP. Every amount in the new forms and
reports is shown in the company's currency.

| Script | What it does |
|---|---|
| `setup_venv.sh` | Creates `.venv` (Python ≥ 3.14) with the bench CLI, ruff 0.2.0 (the pre-commit pin) and pre-commit, and installs the git hook |
| `local_test.sh` | Lints with the venv, builds a throwaway Docker bench (MariaDB, Redis, Frappe `develop`) on first run, copies in the working tree (uncommitted changes included), migrates, and runs the tests for this work. Give module names to run others; `--all` runs everything, `--serve` serves the site at http://localhost:8000 with a background worker (stopping any earlier server or worker first), `--down [--volumes]` stops it |

The Docker network uses MTU 1420 (`DOCKER_MTU`), because downloads stall over WireGuard/VPN
links at the default MTU.

## Files added

```
erpnext/accounts/doctype/investment_security|investment_price|investment_settings|investment_transaction/
erpnext/accounts/doctype/month_end_close|month_end_close_task|month_end_close_discrepancy/
erpnext/accounts/doctype/investment_company_settings|investment_company_hidden_module|investment_company_report/
erpnext/accounts/sidebar/investments|month_end_and_bir/
erpnext/accounts/doctype/journal_import|journal_import_row/
erpnext/accounts/report/investment_holdings|investment_income_register/
erpnext/regional/philippines/{setup.py, utils.py, test_philippines.py}
erpnext/regional/doctype/philippines_tax_settings|philippines_vat_account/
erpnext/regional/report/bir_vat_return|bir_withholding_tax_summary|bir_alphalist_of_payees|bir_2307_certificate|bir_books_of_accounts/
erpnext/patches/v16_0/setup_philippines_regional.py
scripts/{setup_venv.sh, local_test.sh, local/{compose.yml, bench_setup.sh, demo_setup.py}}
```
