
---

## `main.py` (English comments only + path input + delete feature)

```python
import os
import argparse
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Dict, List, Optional, Tuple

import tkinter as tk
from tkinter import ttk, messagebox, filedialog

from openpyxl import Workbook, load_workbook


# -----------------------------
# Enums / Models
# -----------------------------
class TxnType(str, Enum):
    INCOME = "Income"
    EXPENSE = "Expense"


class PayMethod(str, Enum):
    CASH = "Cash"
    BANK = "Bank transaction"
    TAXABLE_SALARY = "Taxable salary"


class ExpenseKind(str, Enum):
    NECESSARY = "Necessary"
    OTHER = "Other"


@dataclass(frozen=True)
class Transaction:
    """
    A single ledger entry.

    Notes:
    - amount is stored as a positive number.
    - txn_type indicates whether it is income or expense.
    - expense_kind is only meaningful when txn_type == EXPENSE.
    """
    txn_id: int
    timestamp: datetime
    txn_type: TxnType
    amount: float
    source: str
    method: PayMethod
    note: str = ""
    expense_kind: str = ""


# -----------------------------
# Allocation Policy
# -----------------------------
class AllocationPolicy:
    """
    Stores allocation ratios and computes bucket amounts.

    Allocation rule used in this app:
      allocatable_base = max(0, total_income - necessary_expenses)
      buckets computed from allocatable_base:
        - Discretionary
        - Invest
        - Saving

    Ratios are normalized internally so the user can provide either:
      - 10 / 40 / 50
      - 0.1 / 0.4 / 0.5
    """
    def __init__(self, discretionary: float = 0.10, invest: float = 0.40, saving: float = 0.50):
        self.set_ratios(discretionary, invest, saving)

    def set_ratios(self, discretionary: float, invest: float, saving: float) -> None:
        for v in (discretionary, invest, saving):
            if v < 0:
                raise ValueError("Ratios must be non-negative.")
        total = discretionary + invest + saving
        if total <= 0:
            raise ValueError("Sum of ratios must be > 0.")

        self.discretionary = discretionary / total
        self.invest = invest / total
        self.saving = saving / total

    def compute_buckets(self, allocatable_base: float) -> Dict[str, float]:
        """
        The key function for computing bucket amounts.
        """
        base = max(0.0, float(allocatable_base))
        return {
            "Discretionary": base * self.discretionary,
            "Invest": base * self.invest,
            "Saving": base * self.saving,
        }

    def ratios_percent(self) -> Dict[str, float]:
        return {
            "Discretionary": self.discretionary * 100.0,
            "Invest": self.invest * 100.0,
            "Saving": self.saving * 100.0,
        }

    def to_row(self) -> List[Tuple[str, float]]:
        return [
            ("discretionary", float(self.discretionary)),
            ("invest", float(self.invest)),
            ("saving", float(self.saving)),
        ]


# -----------------------------
# Excel Storage
# -----------------------------
class ExcelStorage:
    """
    Excel-backed persistence using openpyxl.

    Sheets:
      - Transactions: stores each transaction row
      - Settings: stores allocation ratios
    """
    TXN_SHEET = "Transactions"
    SET_SHEET = "Settings"

    def __init__(self, path: str):
        self.path = path

    def _ensure_parent_dir(self) -> None:
        parent = os.path.dirname(os.path.abspath(self.path))
        if parent and not os.path.exists(parent):
            os.makedirs(parent, exist_ok=True)

    def ensure_initialized(self) -> None:
        """
        Ensures the workbook exists and contains the expected sheets/columns.
        Also performs lightweight migration (e.g., adds missing ExpenseKind column).
        """
        if not self.path.lower().endswith(".xlsx"):
            raise ValueError("Ledger path must end with .xlsx")

        self._ensure_parent_dir()

        if os.path.exists(self.path):
            wb = load_workbook(self.path)
            changed = False

            if self.TXN_SHEET not in wb.sheetnames:
                ws = wb.create_sheet(self.TXN_SHEET)
                ws.append(["TxnID", "TimestampISO", "Type", "Amount", "Source", "Method", "Note", "ExpenseKind"])
                changed = True

            if self.SET_SHEET not in wb.sheetnames:
                ws = wb.create_sheet(self.SET_SHEET)
                ws.append(["Key", "Value"])
                ws.append(["discretionary", 0.10])
                ws.append(["invest", 0.40])
                ws.append(["saving", 0.50])
                changed = True

            # Backward compatibility: add ExpenseKind column if missing
            ws = wb[self.TXN_SHEET]
            headers = [c.value for c in ws[1]] if ws.max_row >= 1 else []
            if "ExpenseKind" not in headers:
                ws.cell(row=1, column=len(headers) + 1, value="ExpenseKind")
                exp_kind_col = len(headers) + 1
                for r in range(2, ws.max_row + 1):
                    ttype = ws.cell(row=r, column=3).value
                    if ttype == TxnType.EXPENSE.value:
                        ws.cell(row=r, column=exp_kind_col, value=ExpenseKind.OTHER.value)
                    else:
                        ws.cell(row=r, column=exp_kind_col, value="")
                changed = True

            if changed:
                wb.save(self.path)
            return

        # Create a brand new workbook
        wb = Workbook()
        ws0 = wb.active
        ws0.title = self.TXN_SHEET
        ws0.append(["TxnID", "TimestampISO", "Type", "Amount", "Source", "Method", "Note", "ExpenseKind"])

        ws1 = wb.create_sheet(self.SET_SHEET)
        ws1.append(["Key", "Value"])
        ws1.append(["discretionary", 0.10])
        ws1.append(["invest", 0.40])
        ws1.append(["saving", 0.50])

        wb.save(self.path)

    def load_policy(self) -> AllocationPolicy:
        self.ensure_initialized()
        wb = load_workbook(self.path)
        ws = wb[self.SET_SHEET]

        kv: Dict[str, float] = {}
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row or row[0] is None:
                continue
            k, v = row[0], row[1]
            try:
                kv[str(k)] = float(v)
            except (TypeError, ValueError):
                continue

        return AllocationPolicy(
            discretionary=kv.get("discretionary", 0.10),
            invest=kv.get("invest", 0.40),
            saving=kv.get("saving", 0.50),
        )

    def save_policy(self, policy: AllocationPolicy) -> None:
        self.ensure_initialized()
        wb = load_workbook(self.path)
        ws = wb[self.SET_SHEET]

        ws.delete_rows(1, ws.max_row)
        ws.append(["Key", "Value"])
        for k, v in policy.to_row():
            ws.append([k, v])
        wb.save(self.path)

    def load_transactions(self) -> List[Transaction]:
        self.ensure_initialized()
        wb = load_workbook(self.path)
        ws = wb[self.TXN_SHEET]

        txns: List[Transaction] = []
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row or row[0] is None:
                continue

            # Backward compatible: pad to 8 columns
            padded = (list(row) + ["", "", "", "", "", "", "", ""])[:8]
            txn_id, ts_iso, ttype, amount, source, method, note, expense_kind = padded

            try:
                ts = datetime.fromisoformat(str(ts_iso))
                txn_type = TxnType(str(ttype))
                pay_method = PayMethod(str(method))
                amt = float(amount)
                src = "" if source is None else str(source)
                n = "" if note is None else str(note)

                ek = "" if expense_kind is None else str(expense_kind)
                if txn_type == TxnType.EXPENSE and not ek:
                    ek = ExpenseKind.OTHER.value

                txns.append(Transaction(
                    txn_id=int(txn_id),
                    timestamp=ts,
                    txn_type=txn_type,
                    amount=abs(float(amt)),
                    source=src,
                    method=pay_method,
                    note=n,
                    expense_kind=ek
                ))
            except Exception:
                # Skip malformed rows
                continue

        return txns

    def next_txn_id(self) -> int:
        txns = self.load_transactions()
        return (max((t.txn_id for t in txns), default=0) + 1)

    def append_transaction(self, txn: Transaction) -> None:
        self.ensure_initialized()
        wb = load_workbook(self.path)
        ws = wb[self.TXN_SHEET]
        ws.append([
            txn.txn_id,
            txn.timestamp.isoformat(timespec="seconds"),
            txn.txn_type.value,
            float(txn.amount),
            txn.source,
            txn.method.value,
            txn.note,
            txn.expense_kind
        ])
        wb.save(self.path)

    def delete_transaction_by_id(self, txn_id: int) -> bool:
        """
        Hard delete: remove the row with TxnID == txn_id.
        Returns True if deleted, False if not found.
        """
        self.ensure_initialized()
        wb = load_workbook(self.path)
        ws = wb[self.TXN_SHEET]

        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            return False

        header = list(rows[0])
        kept = [header]
        deleted = False

        for r in rows[1:]:
            if not r or r[0] is None:
                continue
            try:
                rid = int(r[0])
            except Exception:
                kept.append(list(r))
                continue

            if rid == int(txn_id):
                deleted = True
            else:
                kept.append(list(r))

        if not deleted:
            return False

        ws.delete_rows(1, ws.max_row)
        for r in kept:
            ws.append(list(r))

        wb.save(self.path)
        return True


# -----------------------------
# Ledger
# -----------------------------
class Ledger:
    """
    Business logic: add/delete transactions and compute totals/buckets.
    """
    def __init__(self, storage: ExcelStorage):
        self.storage = storage
        self.policy = storage.load_policy()
        self.transactions = storage.load_transactions()

    def reload(self) -> None:
        self.policy = self.storage.load_policy()
        self.transactions = self.storage.load_transactions()

    def add_transaction(
        self,
        txn_type: TxnType,
        amount: float,
        source: str,
        method: PayMethod,
        note: str = "",
        expense_kind: str = ""
    ) -> Transaction:
        if amount <= 0:
            raise ValueError("Amount must be > 0.")
        if not source.strip():
            raise ValueError("Source cannot be empty.")

        if txn_type == TxnType.EXPENSE:
            if expense_kind not in (ExpenseKind.NECESSARY.value, ExpenseKind.OTHER.value):
                expense_kind = ExpenseKind.OTHER.value
        else:
            expense_kind = ""

        txn = Transaction(
            txn_id=self.storage.next_txn_id(),
            timestamp=datetime.now(),
            txn_type=txn_type,
            amount=float(amount),
            source=source.strip(),
            method=method,
            note=note.strip(),
            expense_kind=expense_kind
        )
        self.storage.append_transaction(txn)
        self.transactions.append(txn)
        return txn

    def delete_transaction(self, txn_id: int) -> bool:
        ok = self.storage.delete_transaction_by_id(txn_id)
        if ok:
            self.transactions = [t for t in self.transactions if t.txn_id != txn_id]
        return ok

    def totals(self) -> Dict[str, float]:
        income = sum(t.amount for t in self.transactions if t.txn_type == TxnType.INCOME)

        necessary_expense = sum(
            t.amount for t in self.transactions
            if t.txn_type == TxnType.EXPENSE and t.expense_kind == ExpenseKind.NECESSARY.value
        )

        total_expense = sum(t.amount for t in self.transactions if t.txn_type == TxnType.EXPENSE)

        # Rule: settle necessary expenses first, then allocate on the remainder
        allocatable_base = max(0.0, income - necessary_expense)
        buckets = self.policy.compute_buckets(allocatable_base)

        # Actual remaining cash after all expenses
        disposable_cash = income - total_expense

        return {
            "income": income,
            "necessary_expense": necessary_expense,
            "expense": total_expense,
            "allocatable_base": allocatable_base,
            "disposable_cash": disposable_cash,
            **buckets
        }

    def update_policy_from_percent(self, discretionary_pct: float, invest_pct: float, saving_pct: float) -> None:
        self.policy.set_ratios(discretionary_pct, invest_pct, saving_pct)
        self.storage.save_policy(self.policy)


# -----------------------------
# Tkinter GUI
# -----------------------------
class BudgetApp(tk.Tk):
    def __init__(self, initial_path: str = ""):
        super().__init__()
        self.title("Finance Helper (Excel-backed)")
        self.geometry("1220x720")

        self.ledger: Optional[Ledger] = None
        self.storage: Optional[ExcelStorage] = None

        self._build_ui()

        # Allow the user to type a path manually.
        # If a path is passed via CLI, prefill and auto-load.
        if initial_path:
            self.path_var.set(initial_path)
            self.load_ledger()

    def _build_ui(self):
        top = ttk.Frame(self, padding=10)
        top.pack(fill="x")

        ttk.Label(top, text="Ledger Excel path (type or choose):").pack(side="left")

        self.path_var = tk.StringVar(value="")
        self.path_entry = ttk.Entry(top, textvariable=self.path_var, width=90)
        self.path_entry.pack(side="left", padx=8)

        ttk.Button(top, text="Choose...", command=self.choose_file).pack(side="left")
        ttk.Button(top, text="Load", command=self.load_ledger).pack(side="left", padx=6)
        ttk.Button(top, text="Reload", command=self.reload_ledger).pack(side="left", padx=6)

        mid = ttk.Frame(self, padding=10)
        mid.pack(fill="x")

        # Transaction form
        form = ttk.Labelframe(mid, text="Add transaction", padding=10)
        form.pack(side="left", fill="x", expand=True, padx=(0, 10))

        self.txn_type_var = tk.StringVar(value=TxnType.EXPENSE.value)
        ttk.Label(form, text="Type:").grid(row=0, column=0, sticky="w")
        ttk.Radiobutton(
            form, text="Expense",
            value=TxnType.EXPENSE.value,
            variable=self.txn_type_var,
            command=self._sync_expense_controls
        ).grid(row=0, column=1, sticky="w")
        ttk.Radiobutton(
            form, text="Income",
            value=TxnType.INCOME.value,
            variable=self.txn_type_var,
            command=self._sync_expense_controls
        ).grid(row=0, column=2, sticky="w")

        ttk.Label(form, text="Amount:").grid(row=1, column=0, sticky="w", pady=6)
        self.amount_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.amount_var, width=20).grid(row=1, column=1, sticky="w")

        ttk.Label(form, text="Source:").grid(row=2, column=0, sticky="w", pady=6)
        self.source_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.source_var, width=48).grid(row=2, column=1, columnspan=2, sticky="w")

        ttk.Label(form, text="Method:").grid(row=3, column=0, sticky="w", pady=6)
        self.method_var = tk.StringVar(value=PayMethod.BANK.value)
        self.method_combo = ttk.Combobox(
            form,
            textvariable=self.method_var,
            values=[m.value for m in PayMethod],
            state="readonly",
            width=22
        )
        self.method_combo.grid(row=3, column=1, sticky="w")

        ttk.Label(form, text="Expense kind:").grid(row=4, column=0, sticky="w", pady=6)
        self.exp_kind_var = tk.StringVar(value=ExpenseKind.OTHER.value)
        self.exp_kind_combo = ttk.Combobox(
            form,
            textvariable=self.exp_kind_var,
            values=[k.value for k in ExpenseKind],
            state="readonly",
            width=18
        )
        self.exp_kind_combo.grid(row=4, column=1, sticky="w")

        ttk.Label(form, text="Note:").grid(row=5, column=0, sticky="w", pady=6)
        self.note_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.note_var, width=56).grid(row=5, column=1, columnspan=2, sticky="w")

        ttk.Button(form, text="Add", command=self.add_txn).grid(row=6, column=1, sticky="w", pady=8)

        # Allocation settings
        settings = ttk.Labelframe(mid, text="Allocation policy (editable)", padding=10)
        settings.pack(side="right", fill="x")

        ttk.Label(settings, text="Discretionary %:").grid(row=0, column=0, sticky="w")
        ttk.Label(settings, text="Invest %:").grid(row=1, column=0, sticky="w", pady=6)
        ttk.Label(settings, text="Saving %:").grid(row=2, column=0, sticky="w")

        self.disc_pct_var = tk.StringVar(value="10")
        self.inv_pct_var = tk.StringVar(value="40")
        self.sav_pct_var = tk.StringVar(value="50")

        ttk.Entry(settings, textvariable=self.disc_pct_var, width=10).grid(row=0, column=1, padx=6)
        ttk.Entry(settings, textvariable=self.inv_pct_var, width=10).grid(row=1, column=1, padx=6)
        ttk.Entry(settings, textvariable=self.sav_pct_var, width=10).grid(row=2, column=1, padx=6)

        ttk.Button(settings, text="Apply", command=self.apply_policy).grid(
            row=3, column=0, columnspan=2, pady=8, sticky="ew"
        )

        # Bottom: table + summary
        bottom = ttk.Frame(self, padding=10)
        bottom.pack(fill="both", expand=True)

        table_frame = ttk.Labelframe(bottom, text="Transactions", padding=8)
        table_frame.pack(side="left", fill="both", expand=True, padx=(0, 10))

        cols = ("id", "time", "type", "amount", "source", "method", "expense_kind", "note")
        self.tree = ttk.Treeview(table_frame, columns=cols, show="headings", height=20)

        for c, title in [
            ("id", "TxnID"),
            ("time", "Timestamp"),
            ("type", "Type"),
            ("amount", "Amount"),
            ("source", "Source"),
            ("method", "Method"),
            ("expense_kind", "ExpenseKind"),
            ("note", "Note")
        ]:
            self.tree.heading(c, text=title)

        self.tree.column("id", width=60, anchor="center")
        self.tree.column("time", width=150)
        self.tree.column("type", width=80, anchor="center")
        self.tree.column("amount", width=90, anchor="e")
        self.tree.column("source", width=170)
        self.tree.column("method", width=140)
        self.tree.column("expense_kind", width=110, anchor="center")
        self.tree.column("note", width=260)
        self.tree.pack(fill="both", expand=True)

        # Table action buttons
        btn_row = ttk.Frame(table_frame)
        btn_row.pack(fill="x", pady=(8, 0))
        ttk.Button(btn_row, text="Delete selected", command=self.delete_selected).pack(side="left")

        # Summary panel
        summary = ttk.Labelframe(bottom, text="Live summary", padding=10)
        summary.pack(side="right", fill="y")

        self.sum_income = tk.StringVar(value="0.00")
        self.sum_necessary = tk.StringVar(value="0.00")
        self.sum_expense = tk.StringVar(value="0.00")
        self.sum_alloc_base = tk.StringVar(value="0.00")
        self.sum_disposable_cash = tk.StringVar(value="0.00")
        self.sum_disc = tk.StringVar(value="0.00")
        self.sum_inv = tk.StringVar(value="0.00")
        self.sum_sav = tk.StringVar(value="0.00")
        self.sum_ratios = tk.StringVar(value="D/I/S = 10/40/50")

        def row(lbl: str, var: tk.StringVar, r: int):
            ttk.Label(summary, text=lbl).grid(row=r, column=0, sticky="w", pady=4)
            ttk.Label(summary, textvariable=var).grid(row=r, column=1, sticky="e", pady=4)

        row("Total income:", self.sum_income, 0)
        row("Necessary expense:", self.sum_necessary, 1)
        row("Total expense:", self.sum_expense, 2)

        ttk.Separator(summary).grid(row=3, column=0, columnspan=2, sticky="ew", pady=8)

        row("Alloc base (income - necessary):", self.sum_alloc_base, 4)
        row("Disposable cash (income - all exp):", self.sum_disposable_cash, 5)

        ttk.Separator(summary).grid(row=6, column=0, columnspan=2, sticky="ew", pady=8)

        ttk.Label(summary, textvariable=self.sum_ratios).grid(row=7, column=0, columnspan=2, sticky="w", pady=4)

        row("Discretionary bucket:", self.sum_disc, 8)
        row("Invest bucket:", self.sum_inv, 9)
        row("Saving bucket:", self.sum_sav, 10)

        summary.grid_columnconfigure(0, weight=1)
        summary.grid_columnconfigure(1, weight=1)

        self._sync_expense_controls()

    def _sync_expense_controls(self):
        """
        Disable ExpenseKind selection when Income is chosen.
        """
        is_expense = (self.txn_type_var.get() == TxnType.EXPENSE.value)
        self.exp_kind_combo.configure(state="readonly" if is_expense else "disabled")
        if not is_expense:
            self.exp_kind_var.set(ExpenseKind.OTHER.value)

    def choose_file(self):
        """
        Select or create a ledger Excel file.
        """
        path = filedialog.asksaveasfilename(
            title="Choose or create ledger Excel file",
            defaultextension=".xlsx",
            filetypes=[("Excel", "*.xlsx")],
            initialfile="ledger.xlsx"
        )
        if path:
            self.path_var.set(path)

    def load_ledger(self):
        """
        Load or create the ledger at the given path and refresh UI.
        """
        path = self.path_var.get().strip().strip('"')
        if not path:
            messagebox.showerror("Error", "Please input a .xlsx path or click Choose...")
            return
        if not path.lower().endswith(".xlsx"):
            messagebox.showerror("Error", "Ledger path must end with .xlsx")
            return

        try:
            self.storage = ExcelStorage(path)
            self.storage.ensure_initialized()
            self.ledger = Ledger(self.storage)

            self._load_policy_to_gui()
            self.refresh_table()
            self.refresh_summary()
        except Exception as e:
            messagebox.showerror("Failed to load ledger", str(e))

    def reload_ledger(self):
        """
        Reload policy and transactions from disk.
        """
        if not self.ledger:
            self.load_ledger()
            return
        try:
            self.ledger.reload()
            self.refresh_table()
            self.refresh_summary()
        except Exception as e:
            messagebox.showerror("Reload failed", str(e))

    def _load_policy_to_gui(self):
        """
        Display the stored policy ratios in percent form.
        """
        if not self.ledger:
            return
        p = self.ledger.policy
        self.disc_pct_var.set(str(round(p.discretionary * 100, 2)))
        self.inv_pct_var.set(str(round(p.invest * 100, 2)))
        self.sav_pct_var.set(str(round(p.saving * 100, 2)))

    def add_txn(self):
        """
        Create a new transaction and append it to Excel.
        """
        if not self.ledger:
            messagebox.showerror("Error", "Ledger not loaded. Please set path and click Load.")
            return

        try:
            amt = float(self.amount_var.get().strip())
            src = self.source_var.get().strip()
            method = PayMethod(self.method_var.get())
            ttype = TxnType(self.txn_type_var.get())

            expense_kind = ""
            if ttype == TxnType.EXPENSE:
                expense_kind = self.exp_kind_var.get().strip() or ExpenseKind.OTHER.value

            txn = self.ledger.add_transaction(
                txn_type=ttype,
                amount=amt,
                source=src,
                method=method,
                note=self.note_var.get(),
                expense_kind=expense_kind
            )

            self._insert_txn_row(txn)
            self.refresh_summary()

            # Clear input fields
            self.amount_var.set("")
            self.source_var.set("")
            self.note_var.set("")
        except Exception as e:
            messagebox.showerror("Invalid input", str(e))

    def apply_policy(self):
        """
        Update ratios (percent form), save to Excel, and refresh summary.
        """
        if not self.ledger:
            messagebox.showerror("Error", "Ledger not loaded.")
            return
        try:
            d = float(self.disc_pct_var.get().strip())
            i = float(self.inv_pct_var.get().strip())
            s = float(self.sav_pct_var.get().strip())
            self.ledger.update_policy_from_percent(d, i, s)
            self.refresh_summary()
        except Exception as e:
            messagebox.showerror("Failed to apply policy", str(e))

    def delete_selected(self):
        """
        Delete the currently selected transaction (hard delete).
        """
        if not self.ledger:
            messagebox.showerror("Error", "Ledger not loaded.")
            return

        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("No selection", "Please select a row to delete.")
            return

        item = sel[0]
        values = self.tree.item(item, "values")
        if not values:
            return

        try:
            txn_id = int(values[0])
        except Exception:
            messagebox.showerror("Error", "Failed to parse TxnID.")
            return

        if not messagebox.askyesno("Confirm delete", f"Delete TxnID {txn_id}? This cannot be undone."):
            return

        ok = self.ledger.delete_transaction(txn_id)
        if not ok:
            messagebox.showerror("Not found", f"TxnID {txn_id} not found in Excel.")
            return

        self.refresh_table()
        self.refresh_summary()

    def refresh_table(self):
        """
        Rebuild the table from in-memory transactions.
        """
        for item in self.tree.get_children():
            self.tree.delete(item)
        if not self.ledger:
            return
        for txn in sorted(self.ledger.transactions, key=lambda t: t.txn_id):
            self._insert_txn_row(txn)

    def _insert_txn_row(self, txn: Transaction):
        """
        Insert one row into the Treeview.
        """
        ek = txn.expense_kind if txn.txn_type == TxnType.EXPENSE else ""
        self.tree.insert(
            "",
            "end",
            values=(
                txn.txn_id,
                txn.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
                txn.txn_type.value,
                f"{txn.amount:.2f}",
                txn.source,
                txn.method.value,
                ek,
                txn.note
            )
        )

    def refresh_summary(self):
        """
        Recompute totals and refresh summary labels.
        """
        if not self.ledger:
            self.sum_income.set("0.00")
            self.sum_necessary.set("0.00")
            self.sum_expense.set("0.00")
            self.sum_alloc_base.set("0.00")
            self.sum_disposable_cash.set("0.00")
            self.sum_disc.set("0.00")
            self.sum_inv.set("0.00")
            self.sum_sav.set("0.00")
            self.sum_ratios.set("D/I/S = -")
            return

        t = self.ledger.totals()
        self.sum_income.set(f"{t['income']:.2f}")
        self.sum_necessary.set(f"{t['necessary_expense']:.2f}")
        self.sum_expense.set(f"{t['expense']:.2f}")
        self.sum_alloc_base.set(f"{t['allocatable_base']:.2f}")
        self.sum_disposable_cash.set(f"{t['disposable_cash']:.2f}")

        ratios = self.ledger.policy.ratios_percent()
        self.sum_ratios.set(
            f"D/I/S = {ratios['Discretionary']:.2f}% / {ratios['Invest']:.2f}% / {ratios['Saving']:.2f}%"
        )

        self.sum_disc.set(f"{t['Discretionary']:.2f}")
        self.sum_inv.set(f"{t['Invest']:.2f}")
        self.sum_sav.set(f"{t['Saving']:.2f}")


def parse_args() -> argparse.Namespace:
    """
    Parse command line arguments.

    Example:
      python main.py --path "C:\\Users\\Name\\Documents\\ledger.xlsx"
    """
    parser = argparse.ArgumentParser(description="Finance Helper (Excel-backed budget tracker)")
    parser.add_argument("--path", type=str, default="", help="Path to ledger .xlsx file")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    app = BudgetApp(initial_path=(args.path or "").strip().strip('"'))
    app.mainloop()
