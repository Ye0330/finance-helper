"""Opt-in Prediction panel integration with synthetic in-memory ledgers only."""

from copy import deepcopy
from datetime import date, datetime
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch


@unittest.skipUnless(os.environ.get('FINANCE_HELPER_GUI_TESTS') == '1', 'Opt-in: requires a desktop')
class PredictionPanelTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from forecast import forecast
        from ledger import Transaction, TxnType
        from prediction_ui import PredictionPanel

        self.root = tk.Tk()
        self.root.withdraw()
        self.root.geometry('760x620')
        self.panel = PredictionPanel(self.root)
        self.panel.pack(fill='both', expand=True)
        transactions = []
        for month in range(3, 9):
            for day, flow, amount, bucket, source, category in [
                (1, TxnType.INCOME, 2000, None, 'Salary', 'Salary'),
                (10, TxnType.OUTFLOW, 400 + month * 5, 'Living', 'Household groceries', 'Groceries'),
                (12, TxnType.OUTFLOW, 100, 'Self-Inv', 'Study subscription', 'Education'),
                (20, TxnType.INCOME, 25, 'Saving', 'Bank interest', 'Interest income'),
            ]:
                transactions.append(Transaction(len(transactions) + 1, datetime(2026, month, day), flow,
                                                amount, source, '', bucket, category))
        self.ledger = SimpleNamespace(
            transactions=transactions,
            policy=SimpleNamespace(ratios={'Living': 0.4, 'Invest': 0.4, 'Self-Inv': 0.15, 'Saving': 0.05}),
            storage=SimpleNamespace(path=str(Path('.artifacts') / 'prediction-synthetic-one.xlsx')))
        # Retain the real forecast implementation; reduce repeated UI-test sampling.
        self.forecast_patch = patch('prediction_ui.forecast', side_effect=lambda *args, **kwargs:
                                    forecast(*args, **kwargs, simulations=300))
        self.forecast_mock = self.forecast_patch.start()
        self.error_patch = patch('prediction_ui.messagebox.showerror')
        self.errors = self.error_patch.start()
        self.panel.set_ledger(self.ledger)
        self.panel.as_of_var.set('2026-09-15')

    def tearDown(self):
        self.error_patch.stop()
        self.forecast_patch.stop()
        self.root.destroy()

    def configured_manual(self):
        self.panel.monthly_income_var.set('2000')
        for bucket, opening, spending in [('Living', '1000', '500'), ('Self-Inv', '500', '100')]:
            self.panel.bucket_vars[bucket]['monthly_spending'].set(spending)
            self.panel.bucket_vars[bucket]['opening_balance'].set(opening)

    def rows(self):
        return {row['bucket']: row for row in self.panel.result['rows']}

    def select_history_id(self, txn_id):
        iid = next(iid for iid, value in self.panel._history_ids.items() if value == txn_id)
        self.panel.history_tree.selection_set(iid)
        return iid

    def test_first_activation_calculates_once_and_supports_two_target_buckets(self):
        self.assertIsNone(self.panel.result)
        self.forecast_mock.assert_not_called()
        self.assertTrue(self.panel.activate())
        self.assertEqual(self.forecast_mock.call_count, 1)
        self.assertEqual(set(self.panel.result_tree.get_children()), {'Living', 'Self-Inv'})
        self.assertEqual(self.panel.result['target_start'], date(2026, 10, 1))
        self.assertEqual(self.panel.result['target_end'], date(2026, 10, 31))
        self.assertEqual(self.panel.horizon_var.get(), 'Next month')
        self.assertFalse(self.panel.advanced_visible)
        self.assertEqual(self.panel.pages.winfo_manager(), '')
        self.assertIn('01 Oct 2026', self.panel.target_var.get())
        self.assertIn('31 Oct 2026', self.panel.target_var.get())
        self.assertIn('Whole-period ordinary income before allocation P10–P90:', self.panel.details_var.get())
        self.assertIn('$2,000.00', self.panel.details_var.get())
        self.assertIn('P10–P90:', self.panel.balance_range_var.get())
        self.panel.activate()
        self.assertEqual(self.forecast_mock.call_count, 1)
        self.errors.assert_not_called()

    def test_horizon_change_recalculates_period_totals_and_displays_ending_balance(self):
        self.configured_manual()
        self.assertTrue(self.panel.activate())
        self.assertEqual(self.panel.summary_vars['income'].get(), '$1,100.00')
        self.assertEqual(self.panel.summary_vars['spending'].get(), '$600.00')
        self.assertEqual(self.panel.summary_vars['available'].get(), '$2,000.00')
        self.panel.bucket_vars['Living']['extra_income'].set('350')
        self.assertEqual(self.panel.summary_vars['available'].get(), '—')
        count = self.forecast_mock.call_count
        self.panel.horizon_var.set('Next 3 months')
        self.assertEqual(self.forecast_mock.call_count, count + 1)
        self.assertEqual(self.panel.result['target_end'], date(2026, 12, 31))
        self.assertEqual(self.panel.summary_vars['income'].get(), '$3,650.00')
        self.assertEqual(self.panel.summary_vars['spending'].get(), '$1,800.00')
        self.assertEqual(self.panel.summary_vars['available'].get(), '$3,350.00')
        self.assertIn('$1,500.00', self.panel.opening_var.get())
        self.assertEqual(self.panel.result_tree.item('Living', 'values'),
                         ('Living', '$2,750.00', '$1,500.00', '$2,250.00'))
        summary = self.panel.result['summary']
        self.assertEqual(summary['available']['expected'], summary['opening']['expected'] +
                         summary['income']['expected'] - summary['spending']['expected'])
        self.assertNotEqual(summary['available']['expected'], summary['net']['expected'])
        self.panel.horizon_var.set('Next month')
        self.assertEqual(self.panel.summary_vars['available'].get(), '$2,350.00')
        self.errors.assert_not_called()

    def test_extra_direct_income_changes_only_the_selected_bucket_and_not_opening(self):
        self.configured_manual()
        self.assertTrue(self.panel.predict())
        before = deepcopy(self.rows())
        self.panel.bucket_vars['Living']['extra_income'].set('350')
        self.assertIsNone(self.panel.result)
        self.assertEqual(self.panel.result_tree.get_children(), ())
        self.assertTrue(self.panel.predict())
        after = self.rows()
        for quantile in ('low', 'median', 'high'):
            self.assertEqual(after['Living']['available'][quantile], before['Living']['available'][quantile] + 350)
        self.assertEqual(after['Living']['opening'], before['Living']['opening'])
        self.assertEqual(after['Self-Inv'], before['Self-Inv'])
        self.assertEqual(after['Living']['conservative_surplus'], before['Living']['conservative_surplus'] + 350)
        self.errors.assert_not_called()

    def test_overrides_ignore_disabled_percentage_inputs_and_accept_zero_opening(self):
        self.configured_manual()
        self.panel.income_pct_var.set('not used')
        self.panel.bucket_vars['Living']['spending_pct'].set('not used')
        self.panel.bucket_vars['Living']['opening_balance'].set('0')
        self.panel.bucket_vars['Living']['reserve'].set('75')
        self.assertTrue(self.panel.income_pct_entry.instate(['disabled']))
        self.assertTrue(self.panel.bucket_entries['Living']['spending_pct'].instate(['disabled']))
        self.assertTrue(self.panel.predict())
        living = self.rows()['Living']
        self.assertEqual(living['opening'], {'low': 0, 'median': 0, 'high': 0})
        self.assertEqual(living['available']['median'], 300)
        self.assertEqual(living['conservative_surplus'], 225)
        self.assertIn('Overridden', self.panel.details_var.get())
        self.panel.monthly_income_var.set('')
        self.assertFalse(self.panel.income_pct_entry.instate(['disabled']))
        self.assertFalse(self.panel.predict())
        self.errors.assert_called_once()
        self.assertIsNone(self.panel.result)

    def test_invalid_edit_clears_old_results_without_changing_the_ledger(self):
        self.configured_manual()
        original = deepcopy(self.ledger)
        self.assertTrue(self.panel.predict())
        self.panel.bucket_vars['Living']['extra_spending'].set('-1')
        self.assertIsNone(self.panel.result)
        self.assertEqual(self.panel.result_tree.get_children(), ())
        self.assertEqual(self.panel.details_var.get(), '')
        self.assertTrue(all(variable.get() == '—' for variable in self.panel.summary_vars.values()))
        self.assertFalse(self.panel.predict())
        self.errors.assert_called_once()
        self.assertIn('zero or greater', self.panel.status_var.get())
        self.assertEqual(self.ledger, original)

    def test_same_ledger_reload_retains_scenario_and_different_ledger_resets_it(self):
        self.configured_manual()
        self.panel.bucket_vars['Living']['reserve'].set('123')
        self.panel.excluded_ids.add(2)
        self.panel.excluded_months.add('2026-04')
        self.assertTrue(self.panel.predict())
        reloaded = deepcopy(self.ledger)
        self.panel.set_ledger(reloaded)
        self.assertIsNone(self.panel.result)
        self.assertEqual(self.panel.bucket_vars['Living']['reserve'].get(), '123')
        self.assertEqual(self.panel.as_of_var.get(), '2026-09-15')
        self.assertEqual(self.panel.excluded_ids, {2})
        self.assertEqual(self.panel.excluded_months, {'2026-04'})
        self.assertTrue(self.panel.activate())
        self.assertEqual(self.forecast_mock.call_count, 2)

        self.panel.horizon_var.set('Next 3 months')
        self.panel.toggle_advanced()
        self.assertTrue(self.panel.advanced_visible)

        another = deepcopy(self.ledger)
        another.storage.path = str(Path('.artifacts') / 'prediction-synthetic-two.xlsx')
        self.panel.set_ledger(another)
        self.assertIsNone(self.panel.result)
        self.assertEqual(self.panel.bucket_vars['Living']['reserve'].get(), '0')
        self.assertEqual(self.panel.monthly_income_var.get(), '')
        self.assertEqual(self.panel.as_of_var.get(), date.today().isoformat())
        self.assertFalse(self.panel.excluded_ids)
        self.assertFalse(self.panel.excluded_months)
        self.assertEqual(self.panel.horizon_var.get(), 'Next month')
        self.assertFalse(self.panel.advanced_visible)

    def test_history_overrides_and_month_exclusions_do_not_change_recorded_balances(self):
        original = deepcopy(self.ledger)
        self.assertTrue(self.panel.predict())
        balances = {key: row['current_available'] for key, row in self.rows().items()}
        self.panel._refresh_history()
        self.select_history_id(2)  # March's Living spending.
        self.panel.set_history_override('exclude')
        self.assertIn(2, self.panel.excluded_ids)
        self.assertIsNone(self.panel.result)
        self.assertTrue(self.panel.predict())
        self.assertEqual({key: row['current_available'] for key, row in self.rows().items()}, balances)
        self.panel._refresh_history()
        self.select_history_id(2)
        self.panel.set_history_override('auto')
        self.assertNotIn(2, self.panel.excluded_ids)

        self.panel.month_tree.selection_set('2026-05')
        self.panel.set_month_override(True)
        self.assertIn('2026-05', self.panel.excluded_months)
        self.assertTrue(self.panel.predict())
        self.assertNotIn('2026-05', self.panel.result['months'])
        self.assertEqual({key: row['current_available'] for key, row in self.rows().items()}, balances)
        self.assertEqual(self.ledger, original)
        self.errors.assert_not_called()

    def test_structural_history_exclusions_cannot_be_marked_included(self):
        from ledger import Transaction, TxnType
        self.ledger.transactions.append(Transaction(25, datetime(2026, 4, 20), TxnType.INCOME,
                                                    3000, 'University award', '', None, 'Scholarship'))
        self.panel._refresh_history()
        self.select_history_id(4)  # Interest belongs to Savings and cannot train target-bucket income.
        self.panel._show_history_detail()
        self.assertTrue(self.panel.history_buttons[0].instate(['disabled']))
        self.panel.set_history_override('include')
        self.assertNotIn(4, self.panel.included_ids)
        record = next(row for row in self.panel._review if row['id'] == 4)
        self.assertEqual(self.panel._review_decision(record)[0], 'Excluded')
        self.assertIn('must stay excluded', self.panel.history_status_var.get())
        self.select_history_id(25)
        self.panel._show_history_detail()
        self.assertTrue(self.panel.history_buttons[0].instate(['disabled']))
        self.panel.set_history_override('include')
        self.assertNotIn(25, self.panel.included_ids)

    def test_empty_ledger_auto_activation_is_quiet_and_manual_mode_is_available(self):
        empty = deepcopy(self.ledger)
        empty.storage.path = str(Path('.artifacts') / 'prediction-synthetic-empty.xlsx')
        empty.transactions.clear()
        self.panel.set_ledger(empty)
        self.assertFalse(self.panel.activate())
        self.assertIsNone(self.panel.result)
        self.errors.assert_not_called()
        self.assertIn('complete observed months', self.panel.status_var.get())
        self.panel.as_of_var.set('2026-09-15')
        self.configured_manual()
        self.assertTrue(self.panel.predict())
        self.assertEqual(set(self.rows()), {'Living', 'Self-Inv'})
        self.assertEqual(self.rows()['Living']['available']['median'], 1300)
        self.errors.assert_not_called()

    def test_narrow_panel_keeps_predict_and_advanced_inputs_reachable(self):
        self.root.geometry('650x600')
        self.root.deiconify()
        self.panel.toggle_advanced()
        self.panel.pages.select(self.panel.assumptions_page)
        self.root.update()
        page = self.panel.assumptions_page
        button_right = self.panel.predict_button.winfo_rootx() + self.panel.predict_button.winfo_width()
        self.assertLessEqual(button_right, self.panel.winfo_rootx() + self.panel.winfo_width())
        self.assertGreater(page.canvas.bbox('all')[3], page.canvas.winfo_height())
        page.canvas.yview_moveto(1)
        self.root.update_idletasks()
        entry = self.panel.bucket_entries['Self-Inv']['opening_balance']
        self.assertGreaterEqual(entry.winfo_rootx(), page.canvas.winfo_rootx())
        self.assertLessEqual(entry.winfo_rootx() + entry.winfo_width(),
                             page.canvas.winfo_rootx() + page.canvas.winfo_width())
        self.assertGreaterEqual(entry.winfo_rooty(), page.canvas.winfo_rooty())
        self.assertLessEqual(entry.winfo_rooty() + entry.winfo_height(),
                             page.canvas.winfo_rooty() + page.canvas.winfo_height())

    def test_short_panel_shows_primary_totals_and_hides_advanced_controls(self):
        self.configured_manual()
        self.assertTrue(self.panel.activate())
        self.root.geometry('600x400')
        self.root.deiconify()
        self.root.update()
        self.assertTrue(self.panel.summary_frame.winfo_ismapped())
        self.assertFalse(self.panel.pages.winfo_ismapped())
        # Tk may retain a child's mapped flag under an unmapped notebook.
        # Viewable checks the ancestors too, matching what the user can see.
        self.assertFalse(self.panel.as_of_entry.winfo_viewable())
        for widget in (self.panel.result_tree, self.panel.advanced_button, self.panel.predict_button,
                       self.panel.balance_value_label, self.panel.scope_label):
            self.assertTrue(widget.winfo_ismapped())
            self.assertGreaterEqual(widget.winfo_rooty(), self.panel.winfo_rooty())
            self.assertLessEqual(widget.winfo_rooty() + widget.winfo_height(),
                                 self.panel.winfo_rooty() + self.panel.winfo_height())
            self.assertLessEqual(widget.winfo_rootx() + widget.winfo_width(),
                                 self.panel.winfo_rootx() + self.panel.winfo_width())
        self.panel.toggle_advanced()
        self.root.update()
        self.assertFalse(self.panel.summary_frame.winfo_ismapped())
        self.assertTrue(self.panel.pages.winfo_ismapped())
        self.panel.toggle_advanced()
        self.root.update()
        self.assertTrue(self.panel.summary_frame.winfo_ismapped())
        self.assertEqual(self.panel.summary_vars['available'].get(), '$2,000.00')


if __name__ == '__main__':
    unittest.main()
