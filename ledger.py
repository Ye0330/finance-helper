import os
import math
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Dict, List, Optional, Tuple
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile


from categories import INCOME_CATEGORIES, OUTFLOW_CATEGORIES, category_name, is_interest_category
from finance_stats import summarize


def validate_amount(value):
    """Validate money before persisting it; never silently flip a new entry's sign."""
    try:
        amount = Decimal(str(value))
        if not amount.is_finite() or amount <= 0:
            raise ValueError
        rounded = amount.quantize(Decimal('0.01'))
        if amount != rounded or not math.isfinite(float(rounded)):
            raise ValueError
        return float(rounded)
    except (InvalidOperation, TypeError, ValueError, OverflowError):
        raise ValueError('Amount must be a valid number greater than 0 with at most two decimal places.') from None


# -----------------------------
# Enums / Models
# -----------------------------
class TxnType(str, Enum):
    INCOME = "Income"  # Money entering the system
    OUTFLOW = "Outflow"  # Money leaving (Expense OR Investment purchase)


class Bucket(str, Enum):
    """
    The four pillars of your financial strategy.
    """
    LIVING = "Living"  # Rent, Food, Transport (Survival)
    INVEST = "Invest"  # ETFs, Stocks (Financial Capital)
    SELF_IMPROVE = "Self-Inv"  # Education, Tech, Books (Human Capital)
    SAVING = "Saving"  # Emergency Fund, Future Plans


class AllocationMode(str, Enum):
    AUTO_SPLIT = "Auto Split (Use Ratios)"  # Normal salary
    DIRECT = "Direct Assignment"  # One-off windfall for specific purpose


@dataclass(frozen=True)
class Transaction:
    txn_id: int
    timestamp: datetime
    txn_type: TxnType
    amount: float
    source: str
    note: str = ""
    # If INCOME + AUTO_SPLIT, bucket is None.
    # If INCOME + DIRECT, bucket is the target.
    # If OUTFLOW, bucket is where the money comes from.
    bucket: Optional[str] = None
    category: str = 'Uncategorized'


def validate_category(value, txn_type):
    """Validate new entries without restricting historical category labels on load."""
    category = category_name(value)
    choices = INCOME_CATEGORIES if txn_type == TxnType.INCOME else OUTFLOW_CATEGORIES
    if category not in choices:
        raise ValueError(f'Select a valid category for {txn_type.value.lower()} entries.')
    return category


def validate_interest_bucket(category, bucket):
    """Interest is recorded once in Savings; reports allocate and save it equally."""
    if is_interest_category(category) and bucket != Bucket.SAVING.value:
        raise ValueError('Interest income must be assigned directly to the Savings budget bucket.')


# -----------------------------
# Allocation Policy
# -----------------------------
class AllocationPolicy:
    """
    Manages the 4-bucket ratio.
    """

    def __init__(self, living=0.30, invest=0.40, self_improve=0.20, saving=0.10):
        self.ratios = {
            Bucket.LIVING: living,
            Bucket.INVEST: invest,
            Bucket.SELF_IMPROVE: self_improve,
            Bucket.SAVING: saving
        }
        self._normalize()

    def _normalize(self):
        try:
            values = {key: float(value) for key, value in self.ratios.items()}
        except (TypeError, ValueError, OverflowError):
            raise ValueError('Allocation ratios must be valid nonnegative numbers with a total greater than 0.') from None
        total = sum(values.values())
        if (any(not math.isfinite(v) or v < 0 for v in values.values())
                or not math.isfinite(total) or total <= 0):
            raise ValueError('Allocation ratios must be valid nonnegative numbers with a total greater than 0.')
        self.ratios = {k: v / total for k, v in values.items()}

    def update(self, living: float, invest: float, self_improve: float, saving: float):
        updated = AllocationPolicy(living, invest, self_improve, saving)
        self.ratios = updated.ratios

    def get_allocation(self, amount: float) -> Dict[str, float]:
        return {k.value: amount * v for k, v in self.ratios.items()}

    def to_list(self):
        return [
            ("living", self.ratios[Bucket.LIVING]),
            ("invest", self.ratios[Bucket.INVEST]),
            ("self_improve", self.ratios[Bucket.SELF_IMPROVE]),
            ("saving", self.ratios[Bucket.SAVING]),
        ]


# -----------------------------
# Excel Storage (Auto-Migration)
# -----------------------------
class ExcelStorage:
    TXN_SHEET = "Transactions"
    SET_SHEET = "Settings"
    REQUIRED_COLUMNS = ("TxnID", "TimestampISO", "Type", "Amount")

    def __init__(self, path: str):
        self.path = os.fspath(path)
        self.load_warnings = []

    def _open_workbook(self):
        from openpyxl import load_workbook
        from openpyxl.utils.exceptions import InvalidFileException

        try:
            return load_workbook(self.path)
        except (BadZipFile, InvalidFileException, KeyError, ValueError, ParseError) as exc:
            raise ValueError('Cannot read ledger: the file is damaged or is not a valid Excel .xlsx file.') from exc

    @staticmethod
    def _headers(ws, required):
        names = [cell.value for cell in ws[1]]
        missing = [name for name in required if name not in names]
        if missing:
            raise ValueError(f'Worksheet {ws.title} is missing required columns: {", ".join(missing)}.')
        duplicate = [name for name in required if names.count(name) > 1]
        if duplicate:
            raise ValueError(f'Worksheet {ws.title} has duplicate columns: {", ".join(duplicate)}.')
        return {name: index for index, name in enumerate(names) if name is not None}

    def _transaction_sheet(self, wb, require_bucket=True):
        if self.TXN_SHEET not in wb.sheetnames:
            raise ValueError('Ledger is missing the Transactions worksheet.')
        ws = wb[self.TXN_SHEET]
        columns = self.REQUIRED_COLUMNS + (("Bucket",) if require_bucket else ())
        headers = self._headers(ws, columns)
        if 'Category' in headers:
            headers = self._headers(ws, columns + ('Category',))
        return ws, headers

    def ensure_initialized(self) -> None:
        with self._initialized_workbook():
            pass

    @contextmanager
    def _initialized_workbook(self):
        """Initialize, validate, and migrate using the same workbook that is read."""
        if not self.path.lower().endswith(".xlsx"):
            raise ValueError("Path must end with .xlsx")

        # Ensure directory exists
        folder = os.path.dirname(os.path.abspath(self.path))
        if folder and not os.path.exists(folder):
            os.makedirs(folder, exist_ok=True)

        if not os.path.exists(self.path):
            self._create_new()
        wb = self._open_workbook()
        try:
            self._migrate_workbook(wb)
            yield wb
        finally:
            wb.close()

    def _create_new(self):
        from openpyxl import Workbook

        wb = Workbook()
        try:
            ws = wb.active
            ws.title = self.TXN_SHEET
            ws.append(["TxnID", "TimestampISO", "Type", "Amount", "Source", "Bucket", "Category"])
            ws_set = wb.create_sheet(self.SET_SHEET)
            ws_set.append(["Key", "Value"])
            ws_set.append(["living", 0.40])
            ws_set.append(["invest", 0.40])
            ws_set.append(["self_improve", 0.15])
            ws_set.append(["saving", 0.05])
            wb.save(self.path)
        finally:
            wb.close()

    def _migrate_workbook(self, wb):
        """
        Migrates the old schema to the new one seamlessly.
        Old: ID, Time, Type, Amount, Source, Method, Note, ExpenseKind
        Adds Bucket to legacy workbooks while preserving their original columns.
        Category is added only when a new transaction is saved.
        """
        ws, headers = self._transaction_sheet(wb, require_bucket=False)
        if "Bucket" in headers:
            self._headers(ws, self.REQUIRED_COLUMNS + ("Bucket",))
            return
        if "Method" not in headers and "ExpenseKind" not in headers:
            raise ValueError('Transactions is missing required columns: Bucket. The file is not a recognized legacy ledger.')
        new_col_idx = ws.max_column + 1
        ws.cell(row=1, column=new_col_idx, value="Bucket")
        type_idx = headers["Type"] + 1
        kind_idx = headers.get("ExpenseKind")
        for row_number in range(2, ws.max_row + 1):
            if all(cell.value is None for cell in ws[row_number]):
                continue
            raw_type = ws.cell(row=row_number, column=type_idx).value
            bucket = "Unclassified"
            if raw_type == "Expense":
                kind = ws.cell(row=row_number, column=kind_idx + 1).value if kind_idx is not None else None
                bucket = Bucket.LIVING.value if kind == "Necessary" else Bucket.SELF_IMPROVE.value
                ws.cell(row=row_number, column=type_idx, value=TxnType.OUTFLOW.value)
            elif raw_type == "Income":
                bucket = "Split"
            ws.cell(row=row_number, column=new_col_idx, value=bucket)
        wb.save(self.path)

    def load_policy(self) -> AllocationPolicy:
        with self._initialized_workbook() as wb:
            return self._read_policy(wb)

    def _read_policy(self, wb) -> AllocationPolicy:
        if self.SET_SHEET not in wb.sheetnames:
            return AllocationPolicy()
        ws = wb[self.SET_SHEET]
        headers = self._headers(ws, ("Key", "Value"))
        kv = {}
        policy_keys = {"living", "invest", "self_improve", "saving"}
        for row_number, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
            key = row[headers["Key"]]
            if key not in policy_keys:
                continue
            if key in kv:
                raise ValueError(f'Settings row {row_number}: duplicate allocation ratio {key}.')
            try:
                kv[key] = float(row[headers["Value"]])
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError(f'Settings row {row_number}: invalid allocation ratio.') from exc
        return AllocationPolicy(
            living=kv.get("living", 0.3),
            invest=kv.get("invest", 0.4),
            self_improve=kv.get("self_improve", 0.2),
            saving=kv.get("saving", 0.1)
        )

    def load_ledger(self) -> Tuple[AllocationPolicy, List[Transaction]]:
        """Read fresh policy and transactions with a single workbook open."""
        self.load_warnings = []
        with self._initialized_workbook() as wb:
            return self._read_policy(wb), self._read_txns(wb)

    def save_policy(self, policy: AllocationPolicy):
        validated = AllocationPolicy(*(policy.ratios[bucket] for bucket in Bucket))
        self.ensure_initialized()
        wb = self._open_workbook()
        try:
            if self.SET_SHEET in wb.sheetnames:
                wb.remove(wb[self.SET_SHEET])
            ws = wb.create_sheet(self.SET_SHEET)
            ws.append(["Key", "Value"])
            for key, value in validated.to_list():
                ws.append([key, value])
            wb.save(self.path)
        finally:
            wb.close()

    def load_txns(self) -> List[Transaction]:
        self.load_warnings = []
        with self._initialized_workbook() as wb:
            return self._read_txns(wb)

    def _read_txns(self, wb) -> List[Transaction]:
        ws, headers = self._transaction_sheet(wb)
        txns = []
        seen_ids = set()
        nonempty_rows = 0
        for row_number, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
            if all(value is None for value in row):
                continue
            nonempty_rows += 1
            def get_val(name, default=None):
                index = headers.get(name)
                return row[index] if index is not None and index < len(row) else default
            try:
                raw_id = Decimal(str(get_val("TxnID")))
                if not raw_id.is_finite() or raw_id <= 0 or raw_id != raw_id.to_integral_value():
                    raise ValueError('transaction ID must be a positive integer')
                tid = int(raw_id)
                if tid in seen_ids:
                    raise ValueError('duplicate transaction ID')
                seen_ids.add(tid)
                ts = datetime.fromisoformat(str(get_val("TimestampISO")))
                raw_type = get_val("Type")
                if raw_type in ("Expense", "Bank transaction"):
                    raw_type = TxnType.OUTFLOW.value
                ttype = TxnType(raw_type)
                amt = float(get_val("Amount"))
                if not math.isfinite(amt):
                    raise ValueError('amount is not a valid finite number')
                src = str(get_val("Source", "") or "")
                note = str(get_val("Note", "") or "")
                bucket = get_val("Bucket")
                if bucket == "Split" and ttype == TxnType.INCOME:
                    bucket = None
                category = category_name(get_val('Category'))
                txns.append(Transaction(tid, ts, ttype, abs(amt), src, note, bucket, category))
                if amt < 0:
                    self.load_warnings.append(f'Row {row_number}: legacy negative amount loaded as its absolute value.')
            except (InvalidOperation, ValueError, TypeError, OverflowError) as exc:
                self.load_warnings.append(f'Row {row_number}: invalid ID, date, amount, or transaction type; excluded from statistics ({exc}).')
        if nonempty_rows and not txns:
            raise ValueError('All transactions in Transactions are invalid; reliable statistics cannot be generated.\n' + '\n'.join(self.load_warnings[:3]))
        return txns

    def add_txn(self, txn: Transaction):
        amount = validate_amount(txn.amount)
        if not isinstance(txn.timestamp, datetime):
            raise ValueError('Transaction date must be a valid date and time.')
        txn_type = TxnType(txn.txn_type)
        category = validate_category(txn.category, txn_type)
        validate_interest_bucket(category, txn.bucket)
        self.ensure_initialized()
        wb = self._open_workbook()
        try:
            ws, headers = self._transaction_sheet(wb)
            if 'Category' not in headers:
                ws.cell(row=1, column=ws.max_column + 1, value='Category')
            values = {
                "TxnID": txn.txn_id,
                "TimestampISO": txn.timestamp.isoformat(timespec="seconds"),
                "Type": txn_type.value,
                "Amount": amount,
                "Source": txn.source,
                "Note": txn.note,
                "Bucket": txn.bucket if txn.bucket else "Split",
                "Category": category,
            }
            ws.append([values.get(cell.value, "") for cell in ws[1]])
            wb.save(self.path)
        finally:
            wb.close()

    def delete_txn(self, txn_id: int):
        self.ensure_initialized()
        wb = self._open_workbook()
        try:
            ws, headers = self._transaction_sheet(wb)
            for row_number, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
                try:
                    matches = Decimal(str(row[headers["TxnID"]])) == Decimal(str(txn_id))
                except InvalidOperation:
                    matches = False
                if matches:
                    ws.delete_rows(row_number)
                    wb.save(self.path)
                    return True
            return False
        finally:
            wb.close()

    def next_id(self):
        self.ensure_initialized()
        wb = self._open_workbook()
        try:
            ws, headers = self._transaction_sheet(wb)
            maximum = 0
            for row in ws.iter_rows(min_row=2, values_only=True):
                try:
                    value = Decimal(str(row[headers["TxnID"]]))
                    if value.is_finite() and value > maximum and value == value.to_integral_value():
                        maximum = int(value)
                except (InvalidOperation, ValueError, OverflowError):
                    continue
            return maximum + 1
        finally:
            wb.close()


# -----------------------------
# Ledger Logic
# -----------------------------
class Ledger:
    def __init__(self, storage: ExcelStorage):
        self.storage = storage
        self.reload()

    def reload(self):
        policy, transactions = self.storage.load_ledger()
        self.policy = policy
        self.transactions = transactions

    def add(self, ttype: TxnType, amount: float, source: str, note: str,
            bucket: Optional[str], timestamp: Optional[datetime] = None,
            category: str = 'Uncategorized'):
        amount = validate_amount(amount)
        try:
            ttype = TxnType(ttype)
        except (TypeError, ValueError):
            raise ValueError('Select a valid transaction type.') from None
        if timestamp is not None and not isinstance(timestamp, datetime):
            raise ValueError('Transaction date must be a valid date and time.')
        if bucket is not None and bucket not in {b.value for b in Bucket}:
            raise ValueError('Select a valid budget bucket.')
        if ttype == TxnType.OUTFLOW and bucket is None:
            raise ValueError('Outflow entries must specify a budget bucket.')
        category = validate_category(category, ttype)
        validate_interest_bucket(category, bucket)
        t = Transaction(
            self.storage.next_id(),
            timestamp or datetime.now(),
            ttype, amount, source, note, bucket, category
        )
        self.storage.add_txn(t)
        self.transactions.append(t)

    def delete(self, tid: int):
        if self.storage.delete_txn(tid):
            self.transactions = [t for t in self.transactions if t.txn_id != tid]

    def get_summary(self):
        """Return lifetime allocations and spending, retaining unknown budget buckets."""
        result = summarize(self.transactions, date.min, date.max, self.policy.ratios)
        return result["buckets"], result["income"]
