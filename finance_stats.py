"""Date filtering and financial summaries, without UI or workbook side effects.

Transactions may be objects or mappings with timestamp, txn_type, amount,
bucket, and optional category fields. Non-finite/negative amounts and records
with invalid dates or types are excluded from summaries. Zero amounts remain
valid historical data.
"""

import calendar
import re
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_FLOOR, ROUND_HALF_UP

from categories import category_name, is_interest_category


BUCKETS = ("Living", "Invest", "Self-Inv", "Saving", "Unclassified")
_CENT = Decimal("0.01")
_ZERO = Decimal("0")


def _field(txn, name, default=None):
    return txn.get(name, default) if isinstance(txn, Mapping) else getattr(txn, name, default)


def _key(value):
    return getattr(value, "value", value)


def _date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("Date must use YYYY-MM-DD.")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("Enter a valid calendar date (YYYY-MM-DD).") from exc


def _transaction_date(txn):
    value = _field(txn, "timestamp")
    try:
        if isinstance(value, str):
            return datetime.fromisoformat(value).date()
        return _date(value)
    except (TypeError, ValueError):
        return None


def _amount(txn):
    try:
        amount = Decimal(str(_field(txn, "amount")))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return amount if amount.is_finite() and amount >= 0 else None


def _money(value):
    return float(value.quantize(_CENT, rounding=ROUND_HALF_UP))


def _checked_range(start, end):
    start, end = _date(start), _date(end)
    if start > end:
        raise ValueError("Start date must not be after end date.")
    return start, end


def bucket_key(txn):
    """Return a known bucket, Split for automatic income, or Unclassified."""
    bucket = _key(_field(txn, "bucket"))
    if _key(_field(txn, "txn_type")) == "Income" and bucket in (None, "Split"):
        return "Split"
    return bucket if bucket in BUCKETS else "Unclassified"


def category_key(txn):
    """Return the transaction's category, preserving historical custom labels."""
    return category_name(_field(txn, "category"))


def month_bounds(month):
    """Return the first and last calendar dates of a strict YYYY-MM month."""
    if not isinstance(month, str) or not re.fullmatch(r"\d{4}-\d{2}", month):
        raise ValueError("Month must use YYYY-MM.")
    try:
        first = date.fromisoformat(month + "-01")
        last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
    except ValueError as exc:
        raise ValueError("Enter a valid calendar month (YYYY-MM).") from exc
    return first, last


def shift_month(value, delta):
    """Move by delta calendar months and return the destination month start."""
    value = _date(value)
    if not isinstance(delta, int):
        raise ValueError("Month offset must be an integer.")
    year, zero_month = divmod(value.year * 12 + value.month - 1 + delta, 12)
    try:
        return date(year, zero_month + 1, 1)
    except ValueError as exc:
        raise ValueError("The requested month is outside the supported calendar.") from exc


def resolve_period(mode, month="", start="", end="", today=None, transactions=None):
    """Resolve an inclusive month, rolling range, custom range, or all records.

    All uses the actual record dates, including future dates, and falls back
    to today when there are no valid dates. It does not invent empty months
    before or after the ledger's dates.
    """
    today = date.today() if today is None else _date(today)
    if mode == "all":
        dates = [_transaction_date(txn) for txn in (() if transactions is None else transactions)]
        dates = [value for value in dates if value is not None]
        return (min(dates), max(dates)) if dates else (today, today)
    if mode == "month":
        first, last = month_bounds(month or today.strftime("%Y-%m"))
        return first, today if first.year == today.year and first.month == today.month else last
    if mode in ("6months", "12months"):
        length = 6 if mode == "6months" else 12
        return shift_month(today, 1 - length), today
    if mode == "custom":
        return _checked_range(start, end)
    raise ValueError("Unknown period; use all, month, 6months, 12months, or custom.")


def filter_transactions(transactions, start, end, flow=None, bucket=None, category=None):
    """Filter inclusively, retaining input order and original transaction objects."""
    start, end = _checked_range(start, end)
    flow, bucket = _key(flow), _key(bucket)
    if flow not in (None, "Income", "Outflow"):
        raise ValueError("Flow must be Income, Outflow, or None.")
    if bucket not in (None, "Split", *BUCKETS):
        raise ValueError("Unknown bucket filter.")
    category = None if category is None else category_name(category)
    result = []
    for txn in transactions:
        txn_date = _transaction_date(txn)
        if txn_date is None or not start <= txn_date <= end:
            continue
        if flow is not None and _key(_field(txn, "txn_type")) != flow:
            continue
        if bucket is not None and bucket_key(txn) != bucket:
            continue
        if category is not None and category_key(txn) != category:
            continue
        result.append(txn)
    return result


def _weights(ratios):
    weights = dict.fromkeys(BUCKETS[:-1], _ZERO)
    for key, raw in (ratios or {}).items():
        key = _key(key)
        if key not in weights:
            continue
        try:
            value = Decimal(str(raw))
        except (InvalidOperation, TypeError, ValueError):
            continue
        if value.is_finite() and value >= 0:
            weights[key] = value
    total = sum(weights.values(), _ZERO)
    if total == 0:
        return dict.fromkeys(weights, Decimal("0.25"))
    return {key: value / total for key, value in weights.items()}


def _balanced_cents(values):
    """Round allocation totals while preserving their rounded grand total."""
    rounded = {key: value.quantize(_CENT, rounding=ROUND_FLOOR) for key, value in values.items()}
    target = sum(values.values(), _ZERO).quantize(_CENT, rounding=ROUND_HALF_UP)
    pennies = int((target - sum(rounded.values(), _ZERO)) / _CENT)
    largest_remainders = sorted(values, key=lambda key: values[key] - rounded[key], reverse=True)
    for key in largest_remainders[:pennies]:
        rounded[key] += _CENT
    return rounded


def summarize(transactions, start, end, ratios):
    """Summarize period cash flow and income allocations using current ratios.

    Outflow includes investments and every valid bucket. Net is cash flow,
    not a savings rate. Interest income is allocated and immediately saved in its
    recorded bucket, so it does not increase the amount available to spend.
    Spent remains actual outflow; used_saved also includes received interest.
    Bucket remaining describes this period only. Categories group actual outflows
    independently of their budget buckets.
    """
    income = outflow = maximum = _ZERO
    allocated = dict.fromkeys(BUCKETS, _ZERO)
    interest = dict.fromkeys(BUCKETS, _ZERO)
    spent = dict.fromkeys(BUCKETS, _ZERO)
    category_spent = {}
    category_counts = {}
    weights = _weights(ratios)
    count = 0
    unclassified_seen = False
    for txn in filter_transactions(transactions, start, end):
        amount = _amount(txn)
        flow = _key(_field(txn, "txn_type"))
        if amount is None or flow not in ("Income", "Outflow"):
            continue
        count += 1
        bucket = bucket_key(txn)
        interest_income = flow == "Income" and is_interest_category(category_key(txn))
        if interest_income and bucket == "Split":
            bucket = "Unclassified"
        unclassified_seen = unclassified_seen or bucket == "Unclassified"
        if flow == "Income":
            income += amount
            if interest_income:
                interest[bucket] += amount
            elif bucket == "Split":
                for key, weight in weights.items():
                    allocated[key] += amount * weight
            else:
                allocated[bucket] += amount
        else:
            outflow += amount
            maximum = max(maximum, amount)
            spent[bucket] += amount
            category = category_key(txn)
            category_spent[category] = category_spent.get(category, _ZERO) + amount
            category_counts[category] = category_counts.get(category, 0) + 1
    # Round ordinary allocations before adding interest. Otherwise interest can
    # move a rounding penny between buckets and change an available balance.
    rounded_allocated = _balanced_cents(allocated)
    rounded_interest = _balanced_cents(interest)
    buckets = []
    for key in BUCKETS:
        if key == "Unclassified" and not unclassified_seen:
            continue
        rounded_spent = spent[key].quantize(_CENT, rounding=ROUND_HALF_UP)
        total_allocated = rounded_allocated[key] + rounded_interest[key]
        used_saved = rounded_spent + rounded_interest[key]
        buckets.append({
            "bucket": key,
            "allocated": _money(total_allocated),
            "interest": _money(rounded_interest[key]),
            "spent": _money(rounded_spent),
            "used_saved": _money(used_saved),
            "remaining": _money(total_allocated - used_saved),
        })
    rounded_categories = _balanced_cents(category_spent)
    categories = [{"category": key, "spent": _money(rounded_categories[key]), "count": category_counts[key]}
                  for key in sorted(category_spent, key=lambda key: (-category_spent[key], key.casefold()))]
    return {
        "income": _money(income),
        "interest": _money(sum(interest.values(), _ZERO)),
        "allocatable_income": _money(income - sum(interest.values(), _ZERO)),
        "outflow": _money(outflow),
        "net": _money(income - outflow),
        "count": count,
        "max_outflow": _money(maximum),
        "buckets": buckets,
        "categories": categories,
    }


def budget_balances(transactions, start, end, ratios):
    """Return budget balances with carry-forward through the inclusive end date.

    Opening balances include all recorded activity before the start date. Period
    values are differences of rounded cumulative totals, keeping the displayed
    equation opening + allocated - used_saved = available exact to cents.
    Allocated and used_saved both include interest; spent is actual outflow only.
    Current allocation ratios apply to all non-interest income in the history.
    """
    start, end = _checked_range(start, end)
    transactions = list(transactions)
    closing = summarize(transactions, date.min, end, ratios)
    opening = (summarize(transactions, date.min, start - timedelta(days=1), ratios)
               if start > date.min else summarize([], date.min, date.min, ratios))
    previous = {row["bucket"]: row for row in opening["buckets"]}
    result = []
    for current in closing["buckets"]:
        prior = previous.get(current["bucket"], {})
        row = {
            "bucket": current["bucket"],
            "opening": prior.get("remaining", 0.0),
            "available": current["remaining"],
        }
        for key in ("allocated", "interest", "spent", "used_saved"):
            row[key] = _money(Decimal(str(current[key])) - Decimal(str(prior.get(key, 0))))
        result.append(row)
    return result


def monthly_series(transactions, start, end, ratios=None):
    """Return every selected calendar month, including empty and partial months."""
    start, end = _checked_range(start, end)
    transactions = list(transactions)
    rows = []
    current = start.replace(day=1)
    while current <= end:
        month = current.strftime("%Y-%m")
        _, last = month_bounds(month)
        summary = summarize(transactions, max(start, current), min(end, last), ratios)
        rows.append({"month": month, **{key: summary[key] for key in ("income", "outflow", "net")}})
        if current.year == end.year and current.month == end.month:
            break
        current = shift_month(current, 1)
    return rows


def month_comparison(transactions, month, today=None):
    """Compare current-month spending to last month's matching calendar days.

    A historical month is compared to the full preceding month. When the
    previous month has fewer days, its last day bounds the matching period.
    """
    today = date.today() if today is None else _date(today)
    current_start, current_last = month_bounds(month)
    is_current = (current_start.year, current_start.month) == (today.year, today.month)
    current_end = today if is_current else current_last
    previous_start = shift_month(current_start, -1)
    _, previous_last = month_bounds(previous_start.strftime("%Y-%m"))
    previous_end = previous_start.replace(day=min(today.day, previous_last.day)) if is_current else previous_last
    transactions = list(transactions)
    current = summarize(transactions, current_start, current_end, {})
    previous = summarize(transactions, previous_start, previous_end, {})
    keys = ("income", "outflow", "net", "count")
    delta = Decimal(str(current["outflow"])) - Decimal(str(previous["outflow"]))
    previous_outflow = Decimal(str(previous["outflow"]))
    percent = None if previous_outflow == 0 else _money(delta / previous_outflow * 100)
    return {
        "current": {key: current[key] for key in keys},
        "previous": {key: previous[key] for key in keys},
        "current_start": current_start,
        "current_end": current_end,
        "previous_start": previous_start,
        "previous_end": previous_end,
        "delta": _money(delta),
        "percent": percent,
        "partial": is_current and today < current_last,
    }
