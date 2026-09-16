import unittest
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from types import SimpleNamespace

from finance_stats import (
    BUCKETS,
    budget_balances,
    bucket_key,
    category_key,
    filter_transactions,
    month_bounds,
    month_comparison,
    monthly_series,
    resolve_period,
    shift_month,
    summarize,
)


class Flow(str, Enum):
    INCOME = "Income"
    OUTFLOW = "Outflow"


class Bucket(str, Enum):
    LIVING = "Living"
    INVEST = "Invest"


def txn(day, amount, flow="Outflow", bucket="Living", category=None):
    return SimpleNamespace(timestamp=datetime.fromisoformat(day), amount=amount, txn_type=flow,
                           bucket=bucket, category=category)


class DateRangeTests(unittest.TestCase):
    def test_months_cross_year_and_leap_day(self):
        self.assertEqual(month_bounds("2024-02"), (date(2024, 2, 1), date(2024, 2, 29)))
        self.assertEqual(month_bounds("2025-02")[1], date(2025, 2, 28))
        self.assertEqual(shift_month(date(2025, 1, 31), -1), date(2024, 12, 1))
        self.assertEqual(shift_month(date(2024, 2, 29), 12), date(2025, 2, 1))

    def test_current_and_historical_month_ranges(self):
        today = date(2026, 9, 11)
        self.assertEqual(resolve_period("month", "2026-09", today=today), (date(2026, 9, 1), today))
        self.assertEqual(resolve_period("month", "2026-08", today=today), (date(2026, 8, 1), date(2026, 8, 31)))
        self.assertEqual(resolve_period("6months", today=today), (date(2026, 4, 1), today))
        self.assertEqual(resolve_period("12months", today=today), (date(2025, 10, 1), today))

    def test_custom_range_is_inclusive_and_rejects_invalid_input(self):
        self.assertEqual(resolve_period("custom", start="2024-02-29", end="2024-02-29"), (date(2024, 2, 29),) * 2)
        for start, end in [("2025-02-29", "2025-03-01"), ("2025-03-01", "2025-02-01"), ("2025-1-1", "2025-02-01")]:
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                resolve_period("custom", start=start, end=end)
        for month in ["2026-13", "2026-2", "garbage", "0000-01"]:
            with self.subTest(month=month), self.assertRaises(ValueError):
                month_bounds(month)

    def test_all_period_uses_today_when_no_valid_dates_exist(self):
        today = date(2026, 9, 11)
        for records in [None, [], [{"timestamp": "invalid"}, {}, {"timestamp": None}]]:
            with self.subTest(records=records):
                self.assertEqual(resolve_period("all", today=today, transactions=records), (today, today))
        start, end = resolve_period("all", today=today, transactions=[])
        self.assertEqual(monthly_series([], start, end), [
            {"month": "2026-09", "income": 0.0, "outflow": 0.0, "net": 0.0},
        ])

    def test_all_period_includes_full_history_and_future_records(self):
        transactions = [
            txn("2027-02-04T23:59:59", 50),
            {"timestamp": "invalid", "amount": 999, "txn_type": "Outflow"},
            txn("2024-12-15", 100),
            txn("2026-09-11", 200, "Income", None),
        ]
        start, end = resolve_period("all", today=date(2026, 9, 11), transactions=iter(transactions))
        self.assertEqual((start, end), (date(2024, 12, 15), date(2027, 2, 4)))
        self.assertEqual(filter_transactions(transactions, start, end),
                         [transactions[0], transactions[2], transactions[3]])
        series = monthly_series(transactions, start, end)
        self.assertEqual(len(series), 27)
        self.assertEqual(series[0]["month"], "2024-12")
        self.assertEqual(series[-1]["month"], "2027-02")
        self.assertEqual(sum(row["outflow"] for row in series), 150)
        self.assertEqual(sum(row["income"] for row in series), 200)


class StatisticsTests(unittest.TestCase):
    def setUp(self):
        self.start, self.end = month_bounds("2026-09")
        self.ratios = {Bucket.LIVING: 0.4, Bucket.INVEST: 0.4, "Self-Inv": 0.15, "Saving": 0.05}

    def test_summary_includes_investments_and_unknown_buckets(self):
        transactions = [
            txn("2026-09-01", 1000, Flow.INCOME, None),
            txn("2026-09-02", 100, "Income", "Saving"),
            txn("2026-09-03", 25, "Income", "Legacy"),
            txn("2026-09-04", 150),
            txn("2026-09-05", 200, Flow.OUTFLOW, Bucket.INVEST),
            txn("2026-09-06", 10, bucket="Legacy"),
            txn("2026-08-31", 999),
        ]
        summary = summarize(transactions, self.start, self.end, self.ratios)
        self.assertEqual({key: summary[key] for key in ["income", "outflow", "net", "count", "max_outflow"]},
                         {"income": 1125.0, "outflow": 360.0, "net": 765.0, "count": 6, "max_outflow": 200.0})
        buckets = {row["bucket"]: row for row in summary["buckets"]}
        self.assertEqual(buckets["Living"], {"bucket": "Living", "allocated": 400.0, "interest": 0.0,
                                            "spent": 150.0, "used_saved": 150.0, "remaining": 250.0})
        self.assertEqual(buckets["Saving"]["allocated"], 150.0)
        self.assertEqual(buckets["Unclassified"]["remaining"], 15.0)
        self.assertEqual(sum(row["allocated"] for row in summary["buckets"]), summary["income"])

    def test_empty_and_unknown_zero_bucket(self):
        summary = summarize([], self.start, self.end, self.ratios)
        self.assertEqual(summary["count"], 0)
        self.assertEqual(summary["max_outflow"], 0)
        self.assertEqual([row["bucket"] for row in summary["buckets"]], list(BUCKETS[:-1]))
        self.assertTrue(all(row["remaining"] == 0 for row in summary["buckets"]))
        self.assertEqual(summary["categories"], [])
        summary = summarize([txn("2026-09-01", 0, bucket="Legacy")], self.start, self.end, self.ratios)
        self.assertEqual(summary["count"], 1)
        self.assertEqual(summary["buckets"][-1]["bucket"], "Unclassified")
        self.assertEqual(summary["categories"], [{"category": "Uncategorized", "spent": 0.0, "count": 1}])

    def test_category_totals_are_independent_of_budget_buckets(self):
        transactions = [
            txn("2026-09-01", 1000, "Income", None, "Salary"),
            txn("2026-09-02", 100, bucket="Living", category="Education"),
            txn("2026-09-03", 200, bucket="Self-Inv", category="Education"),
            txn("2026-09-04", 50, bucket="Living", category="Groceries"),
            txn("2026-09-05", 15, bucket="Legacy", category="  Historical label  "),
            {"timestamp": "2026-09-06", "amount": 25, "txn_type": "Outflow", "bucket": "Invest"},
            txn("2026-09-07", 5, category="  "),
            txn("2026-09-08", 0, category="Travel"),
            txn("2026-09-09", float("nan"), category="Invalid amount"),
            txn("2026-09-09", -1, category="Invalid amount"),
            txn("2026-09-09", 100, "Unknown", category="Invalid flow"),
            txn("2026-08-31", 99, category="Outside range"),
        ]
        summary = summarize(transactions, self.start, self.end, self.ratios)
        self.assertEqual(summary["categories"], [
            {"category": "Education", "spent": 300.0, "count": 2},
            {"category": "Groceries", "spent": 50.0, "count": 1},
            {"category": "Uncategorized", "spent": 30.0, "count": 2},
            {"category": "Historical label", "spent": 15.0, "count": 1},
            {"category": "Travel", "spent": 0.0, "count": 1},
        ])
        self.assertEqual(sum(row["spent"] for row in summary["categories"]), summary["outflow"])
        self.assertEqual(sum(row["count"] for row in summary["categories"]), 7)
        buckets = {row["bucket"]: row for row in summary["buckets"]}
        self.assertEqual(buckets["Living"]["spent"], 155)
        self.assertEqual(buckets["Self-Inv"]["spent"], 200)

    def test_category_filter_is_independent_and_supports_historical_records(self):
        living_education = txn("2026-09-01", 20, category="Education")
        study_education = txn("2026-09-02", 30, bucket="Self-Inv", category="Education")
        living_food = txn("2026-09-03", 40, category="Groceries")
        missing = {"timestamp": "2026-09-04", "amount": 50, "txn_type": "Outflow", "bucket": "Living"}
        historical = txn("2026-09-05", 10, category="  Historical label  ")
        income = txn("2026-09-06", 100, "Income", "Living", "Education")
        records = [living_education, study_education, living_food, missing, historical, income]
        self.assertEqual(filter_transactions(records, self.start, self.end, category="Education"),
                         [living_education, study_education, income])
        self.assertEqual(filter_transactions(records, self.start, self.end, flow=Flow.OUTFLOW,
                                             bucket=Bucket.LIVING, category=" Education "), [living_education])
        self.assertEqual(filter_transactions(records, self.start, self.end, category="Uncategorized"), [missing])
        self.assertEqual(filter_transactions(records, self.start, self.end, category="Historical label"), [historical])
        self.assertEqual(category_key(missing), "Uncategorized")
        self.assertEqual(category_key(historical), "Historical label")
        self.assertEqual(category_key(txn("2026-09-01", 1, category=" ")), "Uncategorized")

    def test_category_rounding_conserves_outflow_total(self):
        transactions = [txn("2026-09-01", "0.015", category="Groceries"),
                        txn("2026-09-02", "0.015", category="Dining Out")]
        summary = summarize(transactions, self.start, self.end, self.ratios)
        self.assertEqual(summary["outflow"], 0.03)
        self.assertEqual(round(sum(row["spent"] for row in summary["categories"]), 2), summary["outflow"])

    def test_decimal_aggregation_and_allocation_conserve_cents(self):
        summary = summarize([txn("2026-09-01", 0.1), txn("2026-09-02", 0.2)], self.start, self.end, self.ratios)
        self.assertEqual(summary["outflow"], 0.3)
        summary = summarize([txn("2026-09-01", 0.05, "Income", "Split")], self.start, self.end, {})
        self.assertEqual(round(sum(row["allocated"] for row in summary["buckets"]), 2), 0.05)
        self.assertEqual([row["allocated"] for row in summary["buckets"]], [0.02, 0.01, 0.01, 0.01])

    def test_nonfinite_negative_or_invalid_records_do_not_corrupt_summary(self):
        transactions = [txn("2026-09-01", value) for value in [float("nan"), float("inf"), -10, "invalid", None]]
        transactions += [txn("2026-09-01", 25, "Unknown"), {"timestamp": "bad", "amount": 10, "txn_type": "Income"}]
        transactions += [txn("2026-09-01", 10)]
        summary = summarize(transactions, self.start, self.end, self.ratios)
        self.assertEqual(summary["outflow"], 10)
        self.assertEqual(summary["count"], 1)

    def test_filters_include_end_of_day_and_preserve_objects(self):
        beginning = txn("2026-09-01T00:00:00", 10)
        ending = txn("2026-09-30T23:59:59", 20, bucket=Bucket.INVEST)
        split = txn("2026-09-10", 100, Flow.INCOME, None)
        unknown = txn("2026-09-10", 5, bucket=None)
        transactions = [beginning, ending, split, unknown, txn("2026-10-01", 50)]
        self.assertEqual(filter_transactions(transactions, self.start, self.end), transactions[:4])
        self.assertEqual(filter_transactions(transactions, self.start, self.end, Flow.INCOME, "Split"), [split])
        self.assertEqual(filter_transactions(transactions, self.start, self.end, bucket=Bucket.INVEST), [ending])
        self.assertEqual(filter_transactions(transactions, self.start, self.end, bucket="Unclassified"), [unknown])
        self.assertEqual(bucket_key(split), "Split")
        self.assertEqual(bucket_key(unknown), "Unclassified")

    def test_monthly_series_fills_empty_months_and_clips_boundaries(self):
        transactions = [txn("2025-12-09", 100), txn("2025-12-10", 20), txn("2026-02-03", 60, "Income", None), txn("2026-02-04", 500)]
        self.assertEqual(monthly_series(iter(transactions), date(2025, 12, 10), date(2026, 2, 3), self.ratios), [
            {"month": "2025-12", "income": 0.0, "outflow": 20.0, "net": -20.0},
            {"month": "2026-01", "income": 0.0, "outflow": 0.0, "net": 0.0},
            {"month": "2026-02", "income": 60.0, "outflow": 0.0, "net": 60.0},
        ])


class InterestTests(unittest.TestCase):
    def setUp(self):
        self.start, self.end = month_bounds("2026-09")

    def test_interest_is_allocated_and_saved_directly_when_ratios_change(self):
        records = [txn("2026-09-01", 1000, "Income", None, "Salary"),
                   txn("2026-09-02", 30, "Income", "Saving", "Interest income"),
                   txn("2026-09-03", 50, bucket="Saving", category="Savings transfer")]
        for ratios, allocated in [({"Living": 1}, {"Living": 1000, "Saving": 30}),
                                  ({"Saving": 1}, {"Living": 0, "Saving": 1030})]:
            with self.subTest(ratios=ratios):
                summary = summarize(records, self.start, self.end, ratios)
                self.assertEqual(summary["income"], 1030)
                self.assertEqual(summary["interest"], 30)
                self.assertEqual(summary["allocatable_income"], 1000)
                self.assertEqual(summary["net"], 980)
                self.assertEqual(summary["count"], 3)
                self.assertEqual(sum(row["allocated"] for row in summary["buckets"]), 1030)
                buckets = {row["bucket"]: row for row in summary["buckets"]}
                for bucket, amount in allocated.items():
                    self.assertEqual(buckets[bucket]["allocated"], amount)
                self.assertEqual(buckets["Saving"]["interest"], 30)
                self.assertEqual(buckets["Saving"]["spent"], 50)
                self.assertEqual(buckets["Saving"]["used_saved"], 80)
                self.assertEqual(buckets["Saving"]["remaining"], allocated["Saving"] - 80)

    def test_split_and_unknown_interest_stay_unclassified(self):
        records = [txn("2026-09-01", amount, "Income", bucket, category)
                   for amount, bucket, category in [
                       (10, None, "Interest income"), (20, "Split", "Interest"),
                       (30, "Legacy", "  INTEREST INCOME  "), (40, "Unclassified", "interest")]]
        summary = summarize(records, self.start, self.end, {"Living": 1})
        self.assertEqual(summary["interest"], 100)
        self.assertEqual(summary["income"], 100)
        self.assertEqual(summary["allocatable_income"], 0)
        self.assertEqual(summary["net"], 100)
        self.assertTrue(all(row["allocated"] == 0 for row in summary["buckets"][:-1]))
        self.assertEqual(summary["buckets"][-1], {
            "bucket": "Unclassified", "allocated": 100.0, "interest": 100.0,
            "spent": 0.0, "used_saved": 100.0, "remaining": 0.0,
        })

    def test_only_exact_interest_income_categories_get_special_treatment(self):
        records = [txn("2026-09-01", 5, "Income", "Invest", "interest income"),
                   txn("2026-09-02", 20, "Income", None, "Interest & Dividends"),
                   txn("2026-09-03", 10, "Income", None, "Dividends"),
                   txn("2026-09-04", 2, category="Interest income"),
                   txn("2026-10-01", 999, "Income", "Saving", "Interest income")]
        summary = summarize(records, self.start, self.end, {"Living": 1})
        self.assertEqual(summary["interest"], 5)
        self.assertEqual(summary["allocatable_income"], 30)
        self.assertEqual(summary["income"], 35)
        self.assertEqual(summary["outflow"], 2)
        self.assertEqual(summary["net"], 33)
        self.assertEqual(summary["categories"], [{"category": "Interest income", "spent": 2.0, "count": 1}])
        series = monthly_series(records, self.start, self.end, {"Living": 1})
        self.assertEqual(series, [{"month": "2026-09", "income": 35.0, "outflow": 2.0, "net": 33.0}])

    def test_direct_noninterest_income_remains_allocated(self):
        records = [txn("2026-09-01", 100, "Income", "Invest", "Freelance"),
                   txn("2026-09-02", 5, "Income", "Invest", "Interest income")]
        summary = summarize(records, self.start, self.end, {"Living": 1})
        invest = next(row for row in summary["buckets"] if row["bucket"] == "Invest")
        self.assertEqual(invest, {"bucket": "Invest", "allocated": 105.0, "interest": 5.0,
                                  "spent": 0.0, "used_saved": 5.0, "remaining": 100.0})

    def test_received_interest_changes_only_allocation_saved_and_actual_income(self):
        records = [txn("2026-09-01", 100, "Income", None, "Salary"),
                   txn("2026-09-02", 25, bucket="Saving", category="Savings transfer"),
                   txn("2026-09-03", 15, category="Groceries")]
        before = summarize(records, self.start, self.end, {})
        interest = txn("2026-09-04", 7.23, "Income", "Saving", "Interest income")
        original_fields = vars(interest).copy()
        after = summarize([*records, interest], self.start, self.end, {})
        self.assertEqual(vars(interest), original_fields)
        for key in ("outflow", "max_outflow", "categories", "allocatable_income"):
            self.assertEqual(after[key], before[key], key)
        self.assertEqual(after["count"], before["count"] + 1)
        for key in ("income", "interest", "net"):
            self.assertEqual(round(after[key] - before[key], 2), 7.23, key)
        for old, new in zip(before["buckets"], after["buckets"]):
            self.assertEqual(new["remaining"], old["remaining"])
            self.assertEqual(new["spent"], old["spent"])
            change = 7.23 if old["bucket"] == "Saving" else 0
            for key in ("allocated", "used_saved", "interest"):
                self.assertEqual(round(new[key] - old[key], 2), change, key)

    def test_interest_penny_does_not_redistribute_ordinary_allocation_rounding(self):
        # Fractions arise in automatic income allocation even for cent amounts.
        # Interest must not affect which bucket receives those rounding pennies.
        for salary in ("0.01", "0.02", "0.05", "0.07", "100.03"):
            for interest_bucket in ("Saving", "Living", "Invest", "Self-Inv", None):
                with self.subTest(salary=salary, bucket=interest_bucket):
                    ordinary = txn("2026-09-01", salary, "Income", None, "Salary")
                    interest = txn("2026-09-02", "0.01", "Income", interest_bucket, "Interest income")
                    before = summarize([ordinary], self.start, self.end, {})
                    after = summarize([ordinary, interest], self.start, self.end, {})
                    old_buckets = {row["bucket"]: row for row in before["buckets"]}
                    target = interest_bucket or "Unclassified"
                    for row in after["buckets"]:
                        old = old_buckets.get(row["bucket"], {"remaining": 0, "allocated": 0})
                        self.assertEqual(row["remaining"], old["remaining"])
                        expected = Decimal("0.01") if row["bucket"] == target else Decimal(0)
                        self.assertEqual(Decimal(str(row["allocated"])) - Decimal(str(old["allocated"])), expected)
                        self.assertEqual(Decimal(str(row["used_saved"])), expected)


class BudgetBalanceTests(unittest.TestCase):
    def assert_balances_add_up(self, rows):
        for row in rows:
            numbers = {key: Decimal(str(row[key]))
                       for key in ("opening", "allocated", "used_saved", "available")}
            self.assertEqual(numbers["opening"] + numbers["allocated"] - numbers["used_saved"],
                             numbers["available"], row["bucket"])

    def test_available_carries_opening_and_never_counts_saved_interest(self):
        records = [txn("2026-08-01", 200, "Income", "Living", "Salary"),
                   txn("2026-08-02", 20),
                   txn("2026-08-03", 2, "Income", "Living", "Interest income"),
                   txn("2026-09-01", 100, "Income", "Living", "Salary"),
                   txn("2026-09-02", 50),
                   txn("2026-09-30T23:59:59", 3, "Income", "Living", "Interest income"),
                   txn("2026-10-01", 999, "Income", "Living", "Interest income")]
        rows = budget_balances(iter(records), *month_bounds("2026-09"), {"Living": 1})
        self.assertEqual(rows[0], {"bucket": "Living", "opening": 180.0, "allocated": 103.0,
                                   "interest": 3.0, "spent": 50.0, "used_saved": 53.0, "available": 230.0})
        self.assert_balances_add_up(rows)

    def test_empty_period_carries_forward_historical_unclassified_bucket(self):
        records = [txn("2026-08-01", 20, "Income", None, "Interest income"),
                   txn("2026-08-02", 5, bucket="Legacy"),
                   txn("2026-10-01", 999, "Income", "Living", "Salary")]
        rows = budget_balances(records, *month_bounds("2026-09"), {})
        self.assertEqual(rows[-1], {"bucket": "Unclassified", "opening": -5.0, "allocated": 0.0,
                                    "interest": 0.0, "spent": 0.0, "used_saved": 0.0, "available": -5.0})
        self.assertTrue(all(row["allocated"] == row["interest"] == row["spent"] == row["used_saved"] == 0 for row in rows))
        self.assert_balances_add_up(rows)

    def test_all_records_has_zero_opening_even_for_date_min(self):
        records = [txn("0001-01-01", 5, "Income", "Saving", "Interest income"),
                   txn("2026-09-02", 3, bucket="Saving")]
        rows = budget_balances(records, date.min, date.max, {})
        self.assertTrue(all(row["opening"] == 0 for row in rows))
        savings = next(row for row in rows if row["bucket"] == "Saving")
        self.assertEqual(savings["available"], -3)
        self.assertEqual(savings["interest"], 5)
        self.assert_balances_add_up(rows)

    def test_cumulative_rounding_keeps_period_columns_consistent(self):
        records = [txn("2026-08-01", "0.05", "Income", None),
                   txn("2026-09-01", "0.05", "Income", None),
                   txn("2026-09-02", "0.01", "Income", "Saving", "Interest income")]
        rows = budget_balances(records, *month_bounds("2026-09"), {})
        self.assertEqual([row["opening"] for row in rows], [0.02, 0.01, 0.01, 0.01])
        self.assertEqual([row["allocated"] for row in rows], [0.01, 0.02, 0.01, 0.02])
        self.assertEqual(sum(Decimal(str(row["allocated"])) for row in rows), Decimal("0.06"))
        self.assertEqual([row["used_saved"] for row in rows], [0, 0, 0, 0.01])
        self.assertEqual([row["available"] for row in rows], [0.03, 0.03, 0.02, 0.02])
        self.assert_balances_add_up(rows)

    def test_negative_available_is_not_clamped(self):
        rows = budget_balances([txn("2026-08-01", 20), txn("2026-09-01", 10)],
                               *month_bounds("2026-09"), {})
        self.assertEqual(rows[0]["opening"], -20)
        self.assertEqual(rows[0]["spent"], 10)
        self.assertEqual(rows[0]["available"], -30)
        self.assert_balances_add_up(rows)

    def test_future_only_unclassified_records_do_not_create_a_balance(self):
        rows = budget_balances([txn("2026-10-01", 10, "Income", None, "Interest income")],
                               *month_bounds("2026-09"), {})
        self.assertEqual([row["bucket"] for row in rows], list(BUCKETS[:-1]))
        self.assertTrue(all(row["available"] == 0 for row in rows))

    def test_invalid_range_is_rejected(self):
        with self.assertRaises(ValueError):
            budget_balances([], date(2026, 9, 2), date(2026, 9, 1), {})


class MonthComparisonTests(unittest.TestCase):
    def test_current_month_compares_matching_days(self):
        transactions = [txn("2026-09-11", 150), txn("2026-09-12", 900), txn("2026-08-11", 100), txn("2026-08-12", 800)]
        result = month_comparison(transactions, "2026-09", today=date(2026, 9, 11))
        self.assertEqual(result["current_end"], date(2026, 9, 11))
        self.assertEqual(result["previous_end"], date(2026, 8, 11))
        self.assertEqual(result["delta"], 50)
        self.assertEqual(result["percent"], 50)
        self.assertTrue(result["partial"])

    def test_previous_february_is_clamped_and_historical_month_is_full(self):
        result = month_comparison([], "2024-03", today=date(2024, 3, 30))
        self.assertEqual(result["previous_end"], date(2024, 2, 29))
        self.assertIsNone(result["percent"])
        result = month_comparison([txn("2025-12-31", 100), txn("2026-01-31", 50)], "2026-01", today=date(2026, 9, 11))
        self.assertEqual(result["previous_start"], date(2025, 12, 1))
        self.assertEqual(result["current_end"], date(2026, 1, 31))
        self.assertEqual(result["percent"], -50)
        self.assertFalse(result["partial"])


if __name__ == "__main__":
    unittest.main()
