# Handoff: Philippine accounting features (client proposal, 25 Nov 2026)

This branch adds the accounting features from `Client_Proposal (3).pptx` that stock ERPNext does
not already have. The client is MPIH, MPICC, MRPC and future companies, all in the Philippines.

**State:** all work is uncommitted on branch `mmp-initial-changes`, on top of upstream `develop`
(`7499f98092`). All 24 new tests pass on a Frappe `develop` bench, and so do the ERPNext suites
this branch touches (see [Testing](#testing)). It runs locally only; there is no deployment
set up, by decision.

## What the proposal asks for, and where it stands

| Proposal item (slide 2) | Status | Where |
|---|---|---|
| 1. Books and month-end close, with review and sign-off | **Built.** Ledgers, bank matching and period closing were already in ERPNext; this adds the month-end checklist, automatic checks, a second-person review and a lock on the month | Month End Close |
| 2. Investments: stocks, bonds, funds, deposits; dividends, interest and gains worked out | **Built** (core). See limits below | Investment Security / Price / Settings / Transaction; two reports |
| 3. Many companies, each with its own books | **Already in ERPNext.** Regional setup now runs for each new Philippine company | `regional/philippines/setup.py` |
| 4. Philippine taxes: VAT, withholding, investment taxes, figures for every BIR form | **Partly built**: VAT (2550Q), expanded withholding (0619-E, 1601-EQ, QAP, 2307), final tax / stock transaction tax / capital gains tax on investments. Other forms are not built yet (see below) | BIR reports, Philippines Tax Settings |
| 5. Reports and printing: financial statements and BIR books for any period, in Excel | **Built.** Financial statements were already in ERPNext; BIR Books of Accounts added. Every report exports to Excel from the report menu | BIR Books of Accounts |
| 6. Bring in existing Excel records, checked before they go in | **Built** for journal entries | Journal Import |
| Slide 3: payroll and timekeeping (optional) | **Not started.** Belongs in the Frappe HRMS app, not ERPNext | — |
| Slides 8–9: hosting | **Not set up.** Local only for now; see [Local setup](#local-setup) | `scripts/` |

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

- One per company and month. It can only be created after the month has ended, and only one
  per month.
- It comes with a default checklist. Four tasks are checked automatically (**Run Checks**): no
  drafts in the month, every bank transaction matched, debits equal credits, and a month-end
  price for every investment held. The other four are manual tasks that someone ticks.
- **Mark Reviewed** needs an Accounts Manager who is not the preparer. Submitting (the sign-off)
  re-runs the checks and needs every task done or marked not applicable, plus the review.
  Only Accounts Managers can submit.
- With "Lock the Month" ticked, sign-off creates (or re-enables) an **Accounting Period** that
  closes every period-closing doctype for the month. Cancelling the close disables that period,
  which reopens the month.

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
- `hooks.py`: Investment Transaction added to `period_closing_doctypes`; invoice validate hook added.
- `setup/setup_wizard/data/country_wise_tax.json`: Philippine VAT templates (see above).
- `setup/doctype/company/test_records.json`: test company `_Test Company PH`.
- `patches.txt`: the regional setup patch.

Upstream ERPNext could take the first two as pull requests.

## Testing

| Suite | Tests | Result |
|---|---|---|
| `accounts.doctype.investment_transaction.test_investment_transaction` | 10 | pass |
| `accounts.doctype.month_end_close.test_month_end_close` | 4 | pass |
| `accounts.doctype.journal_import.test_journal_import` | 3 | pass |
| `regional.philippines.test_philippines` (setup + every BIR report on real invoices) | 7 | pass |
| `accounts.doctype.accounting_period.test_accounting_period` | 3 | pass |
| Regression: tax_withholding_category (55), journal_entry (41), uae_vat_201 (11), test_regional (1), test_company (Philippines COA and country-template tests) | — | pass |

The full ERPNext suite has not been run, because it takes hours. Run `scripts/local_test.sh --all`
before merging upstream changes. The JavaScript form scripts and the 2307 print template have not
been tried in a browser. Use `scripts/local_test.sh --serve` and click through each feature
before a demo.

## Local setup

```bash
scripts/setup_venv.sh            # once: .venv with bench CLI, ruff, pre-commit
scripts/local_test.sh            # lint + build the Docker bench (first run ~15 min) + run the tests
scripts/local_test.sh --serve    # run the site at http://localhost:8000 (Administrator / admin)
scripts/local_test.sh --down     # stop; add --volumes to wipe the bench and database
```


| Script | What it does |
|---|---|
| `setup_venv.sh` | Creates `.venv` (Python ≥ 3.14) with the bench CLI, ruff 0.2.0 (the pre-commit pin) and pre-commit, and installs the git hook |
| `local_test.sh` | Lints with the venv, builds a throwaway Docker bench (MariaDB, Redis, Frappe `develop`) on first run, copies in the working tree (uncommitted changes included), migrates, and runs the tests for this work. Give module names to run others; `--all` runs everything, `--serve` serves the site at http://localhost:8000 (Administrator / admin), `--down [--volumes]` stops it |

The Docker network uses MTU 1420 (`DOCKER_MTU`), because downloads stall over WireGuard/VPN
links at the default MTU.

## Files added

```
erpnext/accounts/doctype/investment_security|investment_price|investment_settings|investment_transaction/
erpnext/accounts/doctype/month_end_close|month_end_close_task/
erpnext/accounts/doctype/journal_import|journal_import_row/
erpnext/accounts/report/investment_holdings|investment_income_register/
erpnext/regional/philippines/{setup.py, utils.py, test_philippines.py}
erpnext/regional/doctype/philippines_tax_settings|philippines_vat_account/
erpnext/regional/report/bir_vat_return|bir_withholding_tax_summary|bir_alphalist_of_payees|bir_2307_certificate|bir_books_of_accounts/
erpnext/patches/v16_0/setup_philippines_regional.py
scripts/{setup_venv.sh, local_test.sh, local/}
```
