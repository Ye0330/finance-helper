"""Forecast checks using synthetic descriptions, dates, and amounts."""

import copy
import unittest
from datetime import date, datetime

from forecast import (TARGET_BUCKETS, BucketAssumptions, ForecastAssumptions,
                      forecast, review_history)


RATIOS = {'Living': .4, 'Invest': .4, 'Self-Inv': .15, 'Saving': .05}


def entry(identifier, day, amount, flow='Outflow', bucket='Living', source='variable', category='Uncategorized'):
    return {'txn_id': identifier, 'timestamp': day, 'amount': amount,
            'txn_type': flow, 'bucket': bucket, 'source': source, 'category': category}


def history(living=None, self_spending=None, incomes=None):
    living = living or [100] * 6
    self_spending = self_spending or [20] * 6
    incomes = incomes or [1000] * 6
    result = []
    for index, (income, spend, study) in enumerate(zip(incomes, living, self_spending), 1):
        day = f'2026-{index:02d}-01'
        result.extend([entry(index * 10, day, income, 'Income', None, 'tutoring'),
                       entry(index * 10 + 1, day, spend, source='rent'),
                       entry(index * 10 + 2, day, study, bucket='Self-Inv', source='subscription')])
    return result


def run(records=None, assumptions=None, **kwargs):
    return forecast(history() if records is None else records, RATIOS,
                    assumptions or ForecastAssumptions(date(2026, 7, 15)), simulations=600, **kwargs)


def rows(result):
    return {row['bucket']: row for row in result['rows']}


class ForecastBalanceTests(unittest.TestCase):
    def test_bridge_includes_only_remaining_days_and_preserves_four_bucket_ratios(self):
        result = run()
        self.assertEqual(result['target_start'], date(2026, 8, 1))
        self.assertEqual(result['target_end'], date(2026, 8, 31))
        self.assertEqual([row['bucket'] for row in result['rows']], list(TARGET_BUCKETS))
        living, study = result['rows']
        self.assertEqual(living['current_available'], 1800)
        self.assertEqual(living['opening']['median'], round(1800 + 300 * 16 / 31, 2))
        self.assertEqual(living['available']['median'], round(1800 + 300 * 16 / 31 + 300, 2))
        self.assertEqual(study['current_available'], 780)
        self.assertEqual(study['available']['median'], round(780 + 130 * 16 / 31 + 130, 2))
        self.assertEqual(result['income'], {'low': 1000, 'median': 1000, 'high': 1000})

    def test_last_day_has_no_current_month_bridge(self):
        result = rows(run(assumptions=ForecastAssumptions(date(2026, 7, 31))))
        self.assertEqual(result['Living']['opening']['median'], 1800)
        self.assertEqual(result['Living']['available']['median'], 2100)

    def test_extras_shift_target_distribution_exactly_and_leave_bridge_unchanged(self):
        records = history(living=[10, 50, 200, 60, 120, 90])
        before = run(records)
        assumptions = ForecastAssumptions(date(2026, 7, 15), extra_split_income=200,
                                         buckets={'Living': BucketAssumptions(extra_income=11, extra_spending=6)})
        after = run(records, assumptions)
        original, updated = rows(before), rows(after)
        for bucket, delta in [('Living', 85), ('Self-Inv', 30)]:
            self.assertEqual(original[bucket]['opening'], updated[bucket]['opening'])
            for quantile in ('low', 'median', 'high'):
                self.assertAlmostEqual(updated[bucket]['available'][quantile] - original[bucket]['available'][quantile], delta, places=2)
        for quantile in ('low', 'median', 'high'):
            self.assertEqual(after['income'][quantile] - before['income'][quantile], 211)

    def test_overrides_replace_entire_values_including_fixed_components(self):
        assumptions = ForecastAssumptions(date(2026, 7, 31), income_pct=900, monthly_income=600,
                                         buckets={'Living': BucketAssumptions(spending_pct=900, monthly_spending=50,
                                                                             opening_balance=10)})
        result = run(assumptions=assumptions)
        living = rows(result)['Living']
        self.assertEqual(result['income']['median'], 600)
        self.assertEqual(living['opening'], {'low': 10, 'median': 10, 'high': 10})
        self.assertEqual(living['spending']['median'], 50)
        self.assertEqual(living['available']['median'], 200)
        self.assertIsNone(living['fixed_spending'])

    def test_percentage_changes_do_not_modify_bridge(self):
        before = rows(run())
        after = rows(run(assumptions=ForecastAssumptions(date(2026, 7, 15), income_pct=-100,
                        buckets={'Living': BucketAssumptions(spending_pct=50)})))
        self.assertEqual(before['Living']['opening'], after['Living']['opening'])
        self.assertEqual(after['Living']['spending']['median'], 150)
        self.assertAlmostEqual(after['Living']['available']['median'], before['Living']['opening']['median'] - 150)

    def test_negative_available_and_conservative_surplus_are_not_clamped(self):
        assumptions = ForecastAssumptions(date(2026, 7, 31), monthly_income=0,
                                         buckets={'Living': BucketAssumptions(opening_balance=-10, reserve=5)})
        living = rows(run(assumptions=assumptions))['Living']
        self.assertEqual(living['available']['median'], -110)
        self.assertEqual(living['conservative_surplus'], -115)
        self.assertEqual(living['shortfall_risk'], 1)

    def test_risk_uses_currency_precision_at_break_even_and_reserve_boundary(self):
        for spending, reserve in [(.28, 0), (.27, .01)]:
            with self.subTest(spending=spending, reserve=reserve):
                assumptions = ForecastAssumptions(date(2026, 7, 31), monthly_income=.7,
                    buckets={'Living': BucketAssumptions(monthly_spending=spending, reserve=reserve),
                             'Self-Inv': BucketAssumptions(monthly_spending=0)})
                living = rows(run([], assumptions))['Living']
                self.assertEqual(living['available']['median'], reserve)
                self.assertEqual(living['conservative_surplus'], 0)
                self.assertEqual(living['shortfall_risk'], 0)

    def test_training_exclusion_never_rewrites_actual_balance(self):
        records = history() + [entry(999, '2026-06-15', 1000, source='food')]
        baseline = run(records)
        edited = run(records, ForecastAssumptions(date(2026, 7, 15), excluded_ids=frozenset({999})))
        self.assertEqual(rows(baseline)['Living']['current_available'], rows(edited)['Living']['current_available'])
        self.assertGreater(rows(baseline)['Living']['spending']['high'], rows(edited)['Living']['spending']['high'])

    def test_interest_transfers_and_other_bucket_usage_do_not_feed_training(self):
        records = history()
        extras = [entry(900, '2026-06-15', 5000, 'Income', 'Saving', 'interest', 'Interest income'),
                  entry(901, '2026-06-15', 50000, bucket='Saving', source='bank'),
                  entry(902, '2026-06-15', 400, 'Income', 'Living', 'Transfer from Invest', 'Other income'),
                  entry(903, '2026-06-15', 400, bucket='Invest', source='Transfer to Living'),
                  entry(904, '2026-06-15', 2000, 'Income', 'Living', 'calibration'),
                  entry(905, '2026-06-15', 2000, source='calibration')]
        before = run(records)
        assumptions = ForecastAssumptions(date(2026, 7, 15), included_ids=frozenset(range(900, 906)))
        after = run(records + extras, assumptions)
        self.assertEqual(before['income'], after['income'])
        self.assertEqual(rows(before)['Living']['spending'], rows(after)['Living']['spending'])
        self.assertEqual(rows(after)['Living']['current_available'] - rows(before)['Living']['current_available'], 400)
        self.assertTrue(all(not row['editable'] for row in after['review'] if row['id'] >= 900))

    def test_historical_direct_income_is_preserved_unless_total_override_is_used(self):
        records = history()
        for record in records:
            if record['txn_type'] == 'Income':
                record['bucket'] = 'Self-Inv'
        result = run(records, ForecastAssumptions(date(2026, 7, 31)))
        self.assertEqual(rows(result)['Living']['available']['median'], -700)
        self.assertEqual(rows(result)['Self-Inv']['available']['median'], 6860)
        overridden = run(records, ForecastAssumptions(date(2026, 7, 31), monthly_income=1000))
        self.assertEqual(rows(overridden)['Living']['available']['median'], -300)


class ForecastHistoryTests(unittest.TestCase):
    def test_future_records_do_not_leak_into_balance_training_or_backtests(self):
        records = history(living=[10, 20, 30, 40, 50, 60])
        before = run(records)
        after = run(records + [entry(999, '2026-07-16', 999999, 'Income', None, 'tutoring'),
                               entry(1000, '2026-08-01', 999999, source='rent')])
        for key in ('rows', 'income', 'months', 'diagnostics', 'review'):
            self.assertEqual(before[key], after[key])
        self.assertTrue(any('2 future-dated' in warning for warning in after['warnings']))

    def test_missing_and_partial_months_are_distinguished_from_bucket_zeroes(self):
        records = [record for record in history() if not record['timestamp'].startswith('2026-03')]
        for record in records:
            if record['timestamp'].startswith('2026-01'):
                record['timestamp'] = '2026-01-02'
            if record['timestamp'].startswith('2026-05') and record['bucket'] == 'Self-Inv':
                record['amount'] = 0
        result = run(records)
        self.assertEqual(result['months'], ['2026-02', '2026-04', '2026-05', '2026-06'])
        self.assertTrue(any('2026-03' in warning and 'missing' in warning for warning in result['warnings']))
        self.assertTrue(any('partial month 2026-01' in warning for warning in result['warnings']))
        self.assertEqual(rows(result)['Self-Inv']['spending']['low'], 0)
        excluded = run(records, ForecastAssumptions(date(2026, 7, 15), excluded_months=frozenset({'2026-04'})))
        self.assertEqual(excluded['months'], ['2026-02', '2026-05', '2026-06'])

    def test_sparse_history_has_actionable_manual_fallback(self):
        with self.assertRaisesRegex(ValueError, 'monthly income and monthly spending for both'):
            run([])
        settings = ForecastAssumptions(date(2026, 1, 1), monthly_income=1000,
                                      buckets={key: BucketAssumptions(monthly_spending=100) for key in TARGET_BUCKETS})
        result = run([], settings)
        self.assertEqual(result['target_start'], date(2026, 2, 1))
        self.assertEqual(result['months'], [])
        self.assertTrue(result['diagnostics']['manual_mode'])
        self.assertEqual(rows(result)['Living']['available'], {'low': 300, 'median': 300, 'high': 300})
        self.assertEqual(rows(result)['Self-Inv']['available']['median'], 50)
        settings.as_of = date.min
        ancient = run([], settings)
        self.assertEqual(ancient['target_end'], date(1, 2, 28))

    def test_shared_vectors_preserve_income_spending_correlation(self):
        amounts = [100, 200, 50, 350, 80, 170]
        result = run(history(incomes=amounts, living=[value * .4 for value in amounts],
                             self_spending=[value * .15 for value in amounts]))
        self.assertGreater(result['income']['high'], result['income']['low'])
        for row in result['rows']:
            self.assertEqual(row['available'], {'low': 0, 'median': 0, 'high': 0})
            self.assertGreater(row['spending']['high'], row['spending']['low'])

    def test_seed_is_reproducible_and_inputs_are_not_mutated(self):
        records = history(living=[10, 50, 20, 60, 90, 30])
        original = copy.deepcopy(records)
        assumptions = ForecastAssumptions(date(2026, 7, 15))
        self.assertEqual(run(iter(records), assumptions), run(iter(records), assumptions))
        self.assertEqual(records, original)

    def test_oneoff_income_and_equipment_are_reviewable_but_unrecognized_outliers_remain(self):
        records = history() + [entry(991, '2026-06-15', 3250, 'Income', None, 'gift'),
                               entry(992, '2026-06-15', 1500, bucket='Self-Inv', source='PC build'),
                               entry(993, '2026-06-15', 200, source='food')]
        review = {row['id']: row for row in review_history(records, date(2026, 7, 15))}
        self.assertFalse(review[991]['default_include'])
        self.assertTrue(review[991]['editable'])
        self.assertFalse(review[992]['default_include'])
        self.assertTrue(review[993]['default_include'])
        before = run(records)
        after = run(records, ForecastAssumptions(date(2026, 7, 15), included_ids=frozenset({991, 992})))
        self.assertGreater(after['income']['high'], before['income']['high'])
        self.assertGreater(rows(after)['Self-Inv']['spending']['high'], rows(before)['Self-Inv']['spending']['high'])

    def test_scholarships_are_protected_exclusions_while_government_income_is_modeled(self):
        records = history() + [entry(900 + month, f'2026-{month:02d}-01', 100, 'Income', None,
                                     'Example government support', 'Government') for month in range(1, 7)]
        before = run(records)
        scholarships = [entry(991, '2026-06-15', 600, 'Income', None, 'University payment', 'sChOlArShIp'),
                        entry(992, '2026-06-15', 400, 'Income', None, 'Annual scholarship', 'Other income')]
        assumptions = ForecastAssumptions(date(2026, 7, 15), included_ids=frozenset({991, 992}))
        after = run(records + scholarships, assumptions)
        review = {row['id']: row for row in after['review']}
        for identifier in (991, 992):
            self.assertFalse(review[identifier]['default_include'])
            self.assertFalse(review[identifier]['editable'])
            self.assertIn('Scholarship', review[identifier]['reason'])
        self.assertTrue(all(review[900 + month]['default_include'] for month in range(1, 7)))
        self.assertEqual(before['income'], {'low': 1100, 'median': 1100, 'high': 1100})
        self.assertEqual(after['income'], before['income'])
        self.assertEqual(after['diagnostics'], before['diagnostics'])
        # Actual scholarship receipts are retained once in current balances.
        # Neither the current-month bridge nor next month forecasts them again.
        for bucket, actual_credit in [('Living', 400), ('Self-Inv', 150)]:
            initial, updated = rows(before)[bucket], rows(after)[bucket]
            self.assertEqual(updated['current_available'] - initial['current_available'], actual_credit)
            for key in ('opening', 'available'):
                for quantile in ('low', 'median', 'high'):
                    self.assertAlmostEqual(updated[key][quantile] - initial[key][quantile], actual_credit, places=2)
            self.assertEqual(updated['spending'], initial['spending'])

    def test_stale_salary_and_received_interest_are_excluded_but_interest_expense_is_not(self):
        records = [entry(1, '2026-01-01', 1),
                   entry(2, '2026-01-31', 1000, 'Income', None, 'Example employer salary', 'Salary'),
                   entry(3, '2026-04-01', 5, 'Income', 'Saving', 'interest paid'),
                   entry(4, '2026-04-01', 10, source='Interest paid', category='Bills & Utilities')]
        review = {row['id']: row for row in review_history(records, date(2026, 5, 15))}
        self.assertFalse(review[2]['default_include'])
        self.assertTrue(review[2]['editable'])
        self.assertFalse(review[3]['editable'])
        self.assertTrue(review[4]['default_include'])

    def test_standalone_sell_and_refer_are_soft_oneoff_suggestions(self):
        records = history() + [entry(991, '2026-06-15', 30, 'Income', None, 'sell headphone'),
                               entry(992, '2026-06-15', 50, 'Income', None, 'example bank refer'),
                               entry(993, '2026-06-15', 100, 'Income', None, 'seller support work')]
        review = {row['id']: row for row in review_history(records, date(2026, 7, 15))}
        for identifier in (991, 992):
            self.assertFalse(review[identifier]['default_include'])
            self.assertTrue(review[identifier]['editable'])
        self.assertTrue(review[993]['default_include'])

    def test_recurring_components_and_current_month_plan_change_are_explicit(self):
        records = history()
        aliases = ['gpt subscription', 'gpt', 'chatgpt', 'chatgpt plus', 'gpt', 'chatgpt']
        for record in records:
            if record['bucket'] == 'Self-Inv':
                record['source'] = aliases[int(record['timestamp'][5:7]) - 1]
                record['amount'] = 20
        records += [entry(999, '2026-07-10', 80, bucket='Self-Inv', source='chagpt pro')]
        result = run(records)
        self.assertEqual(rows(result)['Self-Inv']['fixed_spending'], 20)
        self.assertEqual(rows(result)['Self-Inv']['spending']['median'], 20)
        self.assertTrue(any('ChatGPT' in warning and 'plan or price change' in warning for warning in result['warnings']))
        self.assertTrue(any(component['description'] == 'ChatGPT' and len(component['months']) == 6
                            for component in result['diagnostics']['fixed_components']))

    def test_stable_grocery_deviations_are_preserved_in_scenarios(self):
        amounts = [415, 420, 425, 430, 435, 440]
        records = history(living=amounts)
        for record in records:
            if record['bucket'] == 'Living':
                record['source'] = 'Groceries'
        living = rows(run(records))['Living']
        self.assertGreater(living['spending']['high'], living['spending']['low'])
        self.assertLess(living['spending']['low'], living['fixed_spending'])
        self.assertGreater(living['spending']['high'], living['fixed_spending'])
        self.assertGreaterEqual(living['spending']['low'], min(amounts))
        self.assertLessEqual(living['spending']['high'], max(amounts))

    def test_exact_recurring_subscriptions_stay_exact(self):
        study = rows(run())['Self-Inv']
        self.assertEqual(study['fixed_spending'], 20)
        self.assertEqual(study['spending'], {'low': 20, 'median': 20, 'high': 20})

    def test_signed_stable_deviations_preserve_income_spending_correlation(self):
        amounts = [415, 420, 425, 430, 435, 440]
        records = history(incomes=[value * 2.5 for value in amounts], living=amounts,
                          self_spending=[value * .375 for value in amounts])
        result = run(records)
        for row in result['rows']:
            self.assertGreater(row['spending']['high'], row['spending']['low'])
            self.assertEqual(row['available'], {'low': 0, 'median': 0, 'high': 0})

    def test_rolling_diagnostics_compare_to_real_prior_month_not_a_lookahead(self):
        result = run(history(living=[10, 20, 30, 40, 50, 60]))
        diagnostics = result['diagnostics']
        self.assertEqual(diagnostics['validation_count'], 3)
        self.assertEqual(diagnostics['last_month_mae'], 10)
        self.assertEqual(diagnostics['mean_mae'], 20)
        self.assertGreater(diagnostics['weighted_mae'], 10)
        self.assertLess(diagnostics['weighted_mae'], 20)


class ForecastValidationTests(unittest.TestCase):
    def test_bad_inputs_are_rejected_before_simulation(self):
        invalid = [ForecastAssumptions('2026-07-15'), ForecastAssumptions(date(9999, 12, 1)),
                   ForecastAssumptions(date(2026, 7, 15), history_months=4),
                   ForecastAssumptions(date(2026, 7, 15), income_pct=-101),
                   ForecastAssumptions(date(2026, 7, 15), income_pct=float('nan')),
                   ForecastAssumptions(date(2026, 7, 15), monthly_income=-1),
                   ForecastAssumptions(date(2026, 7, 15), extra_split_income=float('inf')),
                   ForecastAssumptions(date(2026, 7, 15), buckets={'Saving': BucketAssumptions()}),
                   ForecastAssumptions(date(2026, 7, 15), buckets={'Living': BucketAssumptions(reserve=-1)}),
                   ForecastAssumptions(date(2026, 7, 15), buckets={'Living': BucketAssumptions(monthly_spending=-1)}),
                   ForecastAssumptions(date(2026, 7, 15), excluded_months=frozenset({'2026-13'})),
                   ForecastAssumptions(date(2026, 7, 15), included_ids=frozenset({1}), excluded_ids=frozenset({1}))]
        for assumptions in invalid:
            with self.subTest(assumptions=assumptions), self.assertRaises(ValueError):
                run(assumptions=assumptions)
        for simulations in [0, -1, 1.5, True, 100001]:
            with self.subTest(simulations=simulations), self.assertRaises(ValueError):
                forecast(history(), RATIOS, ForecastAssumptions(date(2026, 7, 15)), simulations=simulations)
        with self.assertRaises(ValueError):
            forecast(history(), {'Other': 1}, ForecastAssumptions(date(2026, 7, 15)))
        with self.assertRaises(ValueError):
            forecast(history(), {'Living': float('nan')}, ForecastAssumptions(date(2026, 7, 15)))


class ForecastHorizonTests(unittest.TestCase):
    def test_three_calendar_months_cross_the_year_and_validate_calendar_limit(self):
        assumptions = ForecastAssumptions(date(2026, 11, 30), monthly_income=1000,
            buckets={key: BucketAssumptions(monthly_spending=100) for key in TARGET_BUCKETS},
            horizon_months=3)
        result = run([], assumptions)
        self.assertEqual(result['target_start'], date(2026, 12, 1))
        self.assertEqual(result['target_end'], date(2027, 2, 28))
        assumptions.as_of = date(9999, 9, 30)
        self.assertEqual(run([], assumptions)['target_end'], date(9999, 12, 31))
        assumptions.as_of = date(9999, 10, 1)
        with self.assertRaisesRegex(ValueError, 'selected forecast horizon'):
            run([], assumptions)
        for horizon in (0, 2, 4, True, 1.0, '3', None):
            assumptions.as_of = date(2026, 11, 30)
            assumptions.horizon_months = horizon
            with self.subTest(horizon=horizon), self.assertRaisesRegex(ValueError, '1 or 3'):
                run([], assumptions)

    def test_monthly_overrides_repeat_and_oneoff_extras_and_opening_apply_once(self):
        assumptions = ForecastAssumptions(date(2026, 7, 15), income_pct=900,
            monthly_income=1000, extra_split_income=200, horizon_months=3,
            buckets={'Living': BucketAssumptions(spending_pct=900, monthly_spending=100,
                                                extra_income=11, extra_spending=6, opening_balance=100),
                     'Self-Inv': BucketAssumptions(monthly_spending=20, extra_income=7,
                                                  extra_spending=2, opening_balance=50)})
        result = run([], assumptions)
        self.assertEqual(result['expected_income'], 3218)
        self.assertEqual(result['income'], dict.fromkeys(('low', 'median', 'high'), 3218))
        for bucket, expected in [('Living', {'opening': 100, 'income': 1291, 'spending': 306, 'net': 985, 'available': 1085}),
                                 ('Self-Inv', {'opening': 50, 'income': 487, 'spending': 62, 'net': 425, 'available': 475})]:
            for key, amount in expected.items():
                self.assertEqual(rows(result)[bucket]['expected_' + key], amount)
                self.assertEqual(rows(result)[bucket][key], dict.fromkeys(('low', 'median', 'high'), amount))
        for key, amount in {'opening': 150, 'income': 1778, 'spending': 368, 'net': 1410, 'available': 1560}.items():
            self.assertEqual(result['summary'][key], dict.fromkeys(('expected', 'low', 'median', 'high'), amount))

    def test_current_balance_and_current_month_bridge_are_counted_once(self):
        one = run(assumptions=ForecastAssumptions(date(2026, 7, 15)))
        three = run(assumptions=ForecastAssumptions(date(2026, 7, 15), horizon_months=3))
        self.assertEqual(three['horizon_months'], 3)
        self.assertEqual(three['months'], one['months'])
        for bucket, monthly_net in [('Living', 300), ('Self-Inv', 130)]:
            initial, extended = rows(one)[bucket], rows(three)[bucket]
            self.assertEqual(extended['current_available'], initial['current_available'])
            self.assertEqual(extended['opening'], initial['opening'])
            self.assertAlmostEqual(extended['expected_available'] - initial['expected_available'], 2 * monthly_net, places=2)
        variable = history(living=[10, 80, 20, 100, 200, 50], incomes=[500, 2000, 100, 700, 200, 1000])
        one = rows(run(variable, ForecastAssumptions(date(2026, 7, 15))))
        three = rows(run(variable, ForecastAssumptions(date(2026, 7, 15), horizon_months=3)))
        for bucket in TARGET_BUCKETS:
            self.assertEqual(one[bucket]['opening'], three[bucket]['opening'])
            self.assertEqual(one[bucket]['expected_opening'], three[bucket]['expected_opening'])

    def test_combined_ranges_preserve_cross_bucket_correlation(self):
        living = [0, 1000, 0, 1000, 0, 1000]
        records = history(living=living, self_spending=[1000 - value for value in living])
        result = run(records, ForecastAssumptions(date(2026, 7, 31), horizon_months=3))
        summary = result['summary']
        self.assertEqual(summary['spending'], dict.fromkeys(('expected', 'low', 'median', 'high'), 3000))
        self.assertEqual(summary['income'], dict.fromkeys(('expected', 'low', 'median', 'high'), 1650))
        self.assertLess(summary['spending']['high'], sum(row['spending']['high'] for row in result['rows']))
        self.assertEqual(summary['available']['low'], summary['available']['high'])
        self.assertEqual(summary['net']['low'], -1350)

    def test_three_month_ranges_use_monthly_draws_and_preserve_income_spending_pairs(self):
        records = history(living=[0, 0, 0, 100, 100, 100])
        one = rows(run(records, ForecastAssumptions(date(2026, 7, 31))))['Living']
        three = rows(run(records, ForecastAssumptions(date(2026, 7, 31), horizon_months=3)))['Living']
        self.assertEqual(one['spending']['low'], 0)
        self.assertGreater(three['spending']['low'], one['spending']['low'] * 3)
        amounts = [100, 200, 50, 350, 80, 170]
        paired = history(incomes=amounts, living=[value * .4 for value in amounts],
                         self_spending=[value * .15 for value in amounts])
        result = run(paired, ForecastAssumptions(date(2026, 7, 15), horizon_months=3))
        self.assertGreater(result['income']['high'], result['income']['low'])
        for row in result['rows']:
            self.assertEqual(row['available'], {'low': 0, 'median': 0, 'high': 0})
        self.assertEqual(result['summary']['available'], dict.fromkeys(('expected', 'low', 'median', 'high'), 0))
        self.assertTrue(any('each month independently' in warning for warning in result['warnings']))

    def test_three_month_scholarships_stay_excluded_and_government_repeats(self):
        records = history() + [entry(900 + month, f'2026-{month:02d}-01', 100, 'Income', None,
                                     'Example government support', 'Government') for month in range(1, 7)]
        assumptions = ForecastAssumptions(date(2026, 7, 31), horizon_months=3,
                                         included_ids=frozenset({999}))
        before = run(records, assumptions)
        after = run(records + [entry(999, '2026-06-15', 1000, 'Income', None,
                                     'University payment', 'Scholarship')], assumptions)
        self.assertEqual(after['income'], dict.fromkeys(('low', 'median', 'high'), 3300))
        self.assertEqual(after['income'], before['income'])
        self.assertEqual(after['summary']['income'], before['summary']['income'])
        self.assertEqual(after['summary']['available']['expected'] - before['summary']['available']['expected'], 550)

    def test_expected_totals_add_up_to_displayed_cents(self):
        records = history(incomes=[123.45, 678.91, 456.78, 912.34, 378.92, 639.27],
                          living=[20.91, 23.46, 57.12, 29.18, 39.26, 90.75],
                          self_spending=[10.11, 19.25, 89.12, 45.17, 28.18, 12.21])
        for horizon in (1, 3):
            result = run(records, ForecastAssumptions(date(2026, 7, 15), horizon_months=horizon))
            summary = result['summary']
            self.assertEqual(round(summary['opening']['expected'] + summary['income']['expected']
                                   - summary['spending']['expected'], 2), summary['available']['expected'])
            for row in result['rows']:
                self.assertEqual(round(row['expected_opening'] + row['expected_income']
                                       - row['expected_spending'], 2), row['expected_available'])
            for key in ('opening', 'income', 'spending', 'net', 'available'):
                self.assertEqual(summary[key]['expected'], round(sum(row['expected_' + key] for row in result['rows']), 2))


if __name__ == '__main__':
    unittest.main()
