# finance-helper
Excel-backed Budget Tracker
# Finance Helper (Excel-backed Budget Tracker)

A lightweight personal finance tracker built with **Python OOP + Tkinter GUI + Excel storage (openpyxl)**.

Your data is stored in a local `*.xlsx` file. If you place that Excel file inside a **Google Drive for Desktop** synced folder, you get automatic local↔cloud sync without writing any Drive API code.

---

## Features

- Add transactions: **Income** or **Expense**
- Fields: **Amount**, **Source**, **Method** (Cash / Bank transaction / Taxable salary), **Note**
- Expense classification: **Necessary** or **Other**
- Allocation rule (editable in the UI and saved to Excel):
  1) Settle **necessary expenses first**
  2) Allocate **Discretionary / Invest / Saving** based on  
     `allocatable_base = max(0, income_total - necessary_expense_total)`
- Live summary:
  - Total income
  - Necessary expense
  - Total expense
  - Alloc base (income - necessary)
  - Disposable cash (income - all expenses)
  - Discretionary / Invest / Saving buckets
- Delete transaction: **Delete selected** (hard delete; rewrites the Excel sheet)
- Auto-initialize the workbook and auto-add missing columns for older ledgers

---

## Requirements

- Python 3.10+ (Windows users: prefer a recent Python 3.13.x maintenance release)
- Dependency:
  - `openpyxl`

---

## Installation

```bash
pip install -r requirements.txt
