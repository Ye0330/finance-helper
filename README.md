# Finance Helper

A local bookkeeping app built with Tkinter that stores your ledger in Excel.

## Getting started

Requires Python 3.10 or later with Tkinter. On Windows:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

Once the environment is set up, double-click `start_finance_helper.cmd` to open the app. The launcher keeps any startup error visible. Running `python main.py` or `py main.py` also selects the existing project `.venv` automatically. In an IDE, select `.venv/Scripts/python.exe` as the project interpreter.

The app loads `ledger.xlsx` in the project directory by default, creating an empty ledger when it does not exist. The current path appears at the top of the window. You can browse for another ledger or enter a new `.xlsx` path and click **Load / Create**. To start with a specific ledger:

```powershell
.\.venv\Scripts\python.exe main.py --ledger "C:\path\to\ledger.xlsx"
```

## Privacy and local data

This repository contains application code and synthetic tests. Personal ledgers, backups, logs, exported charts, and local IDE settings are excluded from version control. The app stores records in your local Excel workbook; it does not upload your ledger or require a cloud account.

Keep your workbook and backups private. Before sharing a screenshot, exported chart, issue report, or modified test, remove any personal descriptions, amounts, dates, file paths, and other identifying information. `.gitignore` protects untracked files; it cannot remove data that has already been committed.

If you choose a folder managed by Google Drive for Desktop or another sync provider, that provider may synchronize the workbook. This is optional folder synchronization managed by you, not an app integration.

## Upgrading from the original tracker

This version continues the original Excel-backed tracker and retains its MIT license. The old `--path` command-line option remains an alias for `--ledger`.

Make a private backup of an older workbook before opening it. Pre-bucket ledgers are migrated in place: necessary expenses become Living outflows, other expenses become Self-improvement outflows, and income is marked for automatic allocation. Existing Method, Note, and ExpenseKind columns are preserved, but the new entry form uses Budget Bucket, Category, and Description. Use the backup if you need to return to the original app, which does not recognize the migrated Outflow type.

Budget calculations have changed. The original app deducted necessary expenses before distributing the remainder among three buckets; this version allocates ordinary income among four buckets and tracks usage separately. An old `discretionary` ratio has no direct equivalent. Existing `invest` and `saving` values are read alongside default `living` and `self_improve` values, then normalized. Review and set all four allocation ratios after upgrading; old and new bucket balances are not directly comparable. Existing four-bucket workbooks already use the current model.

## Using the app

On startup, the reporting period is **All**, the summary scope is **All records**, and all transaction filters show all records.

The window appears before the default ledger is loaded. Charts and the plotting library load the first time you open **Charts**, so the first visit may take a moment. Hidden charts refresh on the next visit after ledger or reporting-period changes.

- **New entry**: Enter the amount, date, **Budget Bucket**, **Category**, and **Description**, then click **Save entry**. The Note field has been removed. Use `YYYY-MM-DD` for the date; historical transactions are supported. Amounts must be positive with at most two decimal places.
- **Budget Bucket**: Living, Investments, Self-improvement, or Savings determines which budget pool funds an outflow. Income can be assigned to one bucket or split automatically using the allocation ratios.
- **Linked selection**: Choose Category first to fill and lock its matching Budget Bucket. Choose Budget Bucket first to show only compatible categories, then select a category to lock the bucket. **Reset selection** clears both choices and restores the full category list while retaining the amount, date, and description. Switching Income/Outflow or loading a ledger also resets these choices.
- **Shared categories**: Other and Uncategorized are available in every outflow bucket. If you choose a shared category first, choose its bucket next. Ordinary income categories can use any bucket for direct assignment or **Split income using ratios** for automatic allocation.
- **Interest income**: Select Income and the **Interest income** category. The entry goes directly to **Savings** and increases **Allocated** and **Used/Saved** by the same amount. **Available** stays unchanged because the interest is already saved. Record it once; no additional savings-transfer entry is needed. Interest bypasses the allocation ratios and still counts toward total income and net cash flow.
- **Allocation ratios (%)**: Adjust the budget bucket percentages and click **Update ratios** to apply them.
- **Reporting period**: Select **Month**, **Last 6 months**, **Last 12 months**, **Custom dates**, or **All**. All covers the earliest through latest transaction, including any future-dated entries, and updates after adding/deleting entries or loading another ledger. For a single month, use the arrows, choose an existing month, or enter `YYYY-MM`. Click **Apply** or press Enter after editing the dates.
- **Overview**: View income, total outflow, total available funds, Living bucket outflow, the largest outflow, transaction count, and a written summary. Switch the summary table between **Budget buckets** and **Categories**, for the **Selected period** or **All records**. Budget buckets show **Allocated | Used/Saved | Available**. Category rows show outflow, percentage share, and transaction count.
- **Charts**: Choose **Income vs outflow**, **Net cash flow**, **Outflow by category**, **Outflow by budget bucket**, or **Allocation vs usage**, then select an available chart type: **Grouped bars**, **Line**, **Bars**, **Doughnut**, **Pie**, or **Horizontal bars**. Category charts group by transaction purpose; budget bucket charts group by budget pool. Click **Save PNG** to export.
- **Transactions**: Uses the reporting period selected above. Flow, Budget Bucket, and Category filters combine and affect only the table. The table displays both classification fields and Description, with horizontal and vertical scrolling.
- **Prediction**: Automatically forecast **Next month**, or switch to **Next 3 months**. View expected income, spending, and ending balance for **Living** and **Self-improvement**. Optional assumptions and model details are under **Assumptions & details**. The historical reporting-period controls are hidden while this tab is selected.

## Prediction

Opening Prediction calculates the next calendar month using today's date and six months of completed history. **Next 3 months** covers the three complete calendar months starting next month and recalculates automatically. For example, an as-of date in September forecasts October, or October through December. The historical reporting period does not affect these forecasts.

The main view shows **Expected income**, **Expected spending**, and **Expected balance**, followed by a two-row bucket breakdown. All three cards cover Living and Self-improvement together. Income is the amount allocated or assigned directly to these two buckets using the existing four-bucket ratios. Savings and Investments spending is excluded. The ending balance includes the projected opening balance, rather than showing only the period's net income:

```text
Expected ending balance = projected opening balance + expected period income - expected period spending
```

Expected amounts use simulation means; the accompanying ranges summarize possible scenarios. Combined ranges are calculated from joint outcomes, not by adding separate percentile endpoints. Negative balances remain visible. The ordinary income forecast before allocation, assumptions, historical review, and model diagnostics are available under **Assumptions & details**. Use **Back to forecast** to return to the summary.

Monthly income and spending overrides replace the corresponding historical baseline for each forecast month. Percentage adjustments also apply each month. Extra income and spending apply **once to the whole selected period**. Existing balances and opening-balance overrides are included once. Before the first forecast month, the model estimates the remaining days of the current month using the unchanged historical baseline. That estimate is prorated and does not know payment due dates; enter a confirmed opening balance under Assumptions when available. Future-dated ledger entries are excluded from the actual snapshot and model inputs; enter planned amounts explicitly in the scenario.

The Assumptions page provides a separate as-of date and 3-, 6-, or 12-month history window. The initial partial month, current month, and months without ledger entries are excluded from training. A bucket with no spending in an otherwise recorded month retains its zero. You can omit other months or review individual historical records. Received interest, scholarships, and bookkeeping transfers remain excluded from forecast training even when a history inclusion override is requested. Past scholarships still contribute to actual balances; received interest is already saved and does not increase available funds. Government income remains eligible for forecasting.

The model retains observed monthly fluctuations, including deviations from recurring-item baselines, and gives recent months more weight with a three-month half-life. It samples income and both buckets' spending together, preserving their historical relationships within each month. Three-month scenarios accumulate successive monthly draws; they assume similar behavior across months and do not estimate seasonality or cross-month persistence. P10-P90 ranges are empirical scenarios, not a demonstrated 80% coverage guarantee. Limited data and unrecorded expenses constrain their reliability.

At least three usable months are required for a historical forecast. With less history, enter monthly income and both buckets' monthly spending overrides under Assumptions to use a manual scenario. Enter opening-balance overrides if the available history cannot represent the rest of the current month. Editing assumptions clears stale results until **Refresh** is clicked. Assumptions remain in the current session for the same ledger and reset for another ledger. Forecasting does not write transactions or change the workbook.

## Categories

Outflow categories include Housing, Groceries, Dining Out, Transport, Bills & Utilities, Shopping, Entertainment, Health & Fitness, Education, Travel, Gifts & Donations, Investment purchase, Savings transfer, Other, and Uncategorized.

Income categories include Salary, Freelance, Scholarship, Government, Interest income, Dividends, Other income, and Uncategorized. Use **Scholarship** for scholarship receipts and **Government** for government support payments. Both can be assigned directly or split using the existing ratios. Scholarship receipts count toward actual income, allocation, and available balances, but are excluded from forecast training and the current-month projection. Government income remains eligible for historical income forecasting. Older income descriptions containing the word scholarship are also excluded from forecast training.

An auto-split income entry still has its own category. Interest income is always assigned directly to Savings; Dividends can be assigned or split like other income.

For example, **Groceries** and **Dining Out** belong to **Living**. **Education** belongs to **Self-improvement**, **Investment purchase** to **Investments**, and **Savings transfer** to **Savings**. **Other** and **Uncategorized** can be used in any bucket. When selecting a category first, changing to another category updates the locked bucket automatically; use **Reset selection** to start with a bucket instead. Historical records retain their existing category and bucket assignments.

## How statistics are calculated

- Total outflow includes all budget buckets and categories. The **Living bucket outflow** card includes only transactions assigned to the `Living` budget bucket. Investment purchases and savings transfers still count as outflow; they are not treated as everyday consumption.
- **Total available** on Overview sums the budget buckets' Available balances, including earlier balances and excluding interest already saved. It uses the same **All records** or **Selected period** scope as the budget bucket summary, even when that table is grouped by Category. The card shows its scope: All records, or the selected period's end date. Negative balances remain visible and reduce the total.
- The **Net cash flow** chart still shows income minus recorded outflows. Received interest is income but not a recorded outflow, so this measure includes interest already saved and differs from Total available. It does not represent net worth, investment returns, or a savings rate.
- **Last 6 months** and **Last 12 months** include the current month through today. Custom date ranges include both the start and end dates. Months with no transactions still appear in trend charts.
- The current incomplete month is compared with the same portion of the previous month. Completed months are compared with the previous full month. If the previous month has fewer days, its final day is used. Percentage changes are not calculated when the previous period's outflow is zero.
- **Allocated** includes income assigned to each bucket and received interest. Automatically split ordinary income uses the **current allocation ratios**, including historical income when ratios change. Interest bypasses those ratios and is assigned directly to Savings for new entries.
- **Used/Saved** includes actual spending, investment purchases, savings transfers, and interest automatically retained as savings. Retained interest contributes to this budget-use total, but is not an outflow transaction and does not increase expense totals or outflow charts.
- **Available** is the amount still available in a bucket through the period's end: earlier balance + allocated income − used/saved. Interest increases both Allocated and Used/Saved equally, leaving Available unchanged. Allocated and Used/Saved cover the selected scope; Available also carries earlier balances forward. Select **All records** for lifetime totals. Amounts are reconciled to cents using cumulative balances.
- Interest is stored as one income entry; allocation and automatic saving are derived when reports are calculated. Existing interest entries use the same rule without adding transactions or rewriting the workbook. Explicit historical interest categories retain their recorded bucket; an absent or Split destination appears as Unclassified. The old combined **Interest & Dividends** category is preserved without guessing how much was interest.
- Unknown budget buckets in older ledgers appear as **Unclassified**. Missing or empty categories appear as **Uncategorized**, without guessing their purpose. Older nonempty category labels remain visible in reports and filters.
- Existing ledgers with a Bucket column can be read without a Category column. A Category column is added when you next save a transaction. Existing descriptions, legacy Note values, and other columns are preserved; new ledgers omit Note. Description continues to use the existing Source column for compatibility.
- Legacy negative amounts are loaded as absolute values, with a warning. Invalid transaction rows are excluded from statistics and reported by row number. Pre-bucket ledgers continue to use the existing budget bucket migration.
- Amounts retain the ledger's `$` currency unit; no currency conversion is performed. Do not combine different currencies in the same totals.

## Validation

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Tk GUI integration tests require a desktop environment and are skipped by default. They use a separate temporary ledger and do not access personal records:

```powershell
$env:FINANCE_HELPER_GUI_TESTS = '1'
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
Remove-Item Env:\FINANCE_HELPER_GUI_TESTS
```

The code is organized into `ledger.py` (storage and bookkeeping), `categories.py` (category choices and default buckets), `finance_stats.py` (statistical calculations), `chart_options.py` (lightweight chart choices and bucket labels), `charting.py` (charts), `forecast.py` (prediction calculations), `prediction_ui.py` (prediction controls and results), and `main.py` (the application interface).

## License

MIT; see [LICENSE](LICENSE).
