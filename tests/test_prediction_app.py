"""Opt-in end-to-end prediction checks through the full application."""
from datetime import datetime
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


@unittest.skipUnless(os.environ.get('FINANCE_HELPER_GUI_TESTS') == '1', 'Opt-in: requires a desktop')
class PredictionAppTests(unittest.TestCase):
    def test_prediction_survives_reporting_changes_and_tracks_ledger_updates(self):
        from ledger import Bucket, TxnType
        from main import FinanceApp

        Path('.artifacts').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir='.artifacts') as directory:
            path = Path(directory) / 'forecast-app.xlsx'
            app = FinanceApp()
            app.withdraw()
            callback_errors = []
            app.report_callback_exception = lambda *args: callback_errors.append(args)
            try:
                with patch('main.messagebox.showerror') as error_dialog:
                    labels = [app.notebook.tab(tab, 'text') for tab in app.notebook.tabs()]
                    self.assertEqual(labels, ['Overview', 'Charts', 'Transactions', 'Prediction'])
                    app.notebook.select(app.prediction_tab)
                    app.update()
                    self.assertEqual(app.period_frame.winfo_manager(), '')
                    self.assertIsNone(app.prediction_tab.result)
                    error_dialog.assert_not_called()
                    app.notebook.select(app.overview_tab)
                    app.update()
                    self.assertEqual(app.period_frame.winfo_manager(), 'pack')
                    app.path_var.set(str(path))
                    app.load_file()
                    for month in range(1, 7):
                        for flow, amount, bucket, category, description in [
                            (TxnType.INCOME, 1000, None, 'Freelance', 'Monthly freelance'),
                            (TxnType.OUTFLOW, 100, 'Living', 'Groceries', 'Groceries'),
                            (TxnType.OUTFLOW, 50, 'Self-Inv', 'Education', 'Course subscription'),
                        ]:
                            app.ledger.add(flow, amount, description, '', bucket,
                                           datetime(2024, month, 1), category)
                    app.refresh()
                    panel = app.prediction_tab
                    panel.as_of_var.set('2024-07-31')
                    panel.bucket_vars['Living']['extra_spending'].set('25')
                    before_forecast = path.read_bytes()
                    app.notebook.select(panel)
                    app.update()
                    baseline = panel.result
                    self.assertIsNotNone(baseline)
                    self.assertEqual(baseline['target_start'].isoformat(), '2024-08-01')
                    self.assertEqual({row['bucket'] for row in baseline['rows']}, {'Living', 'Self-Inv'})
                    living = next(row for row in baseline['rows'] if row['bucket'] == 'Living')
                    self.assertEqual(living['spending']['median'], 125)
                    self.assertEqual(path.read_bytes(), before_forecast)

                    # Historical filters must neither change the forecast snapshot nor its assumptions.
                    app.period_mode.set('Month')
                    app.month_var.set('2024-02')
                    self.assertTrue(app.apply_period())
                    app.history_bucket.set('Investments')
                    app.refresh_history()
                    self.assertIs(panel.result, baseline)
                    self.assertEqual(panel.as_of_var.get(), '2024-07-31')

                    # A current-month actual receipt changes the opening/closing balance by its exact amount.
                    app.ledger.add(TxnType.INCOME, 80, 'Confirmed receipt', '', 'Living',
                                   datetime(2024, 7, 15), 'Other income')
                    app.refresh()
                    changed = next(row for row in panel.result['rows'] if row['bucket'] == 'Living')
                    self.assertEqual(changed['current_available'], living['current_available'] + 80)
                    self.assertEqual(changed['available']['median'], living['available']['median'] + 80)
                    self.assertEqual(panel.bucket_vars['Living']['extra_spending'].get(), '25')

                    # Reloading the same file retains assumptions even though Ledger is a new object.
                    app.load_file()
                    self.assertEqual(panel.as_of_var.get(), '2024-07-31')
                    self.assertEqual(panel.bucket_vars['Living']['extra_spending'].get(), '25')
                    self.assertEqual(panel.result['rows'], [
                        changed if row['bucket'] == 'Living' else row for row in baseline['rows']])

                    # Ratios apply to the same four buckets in both recorded balances and forecasts.
                    for bucket, value in zip(Bucket, (50, 30, 15, 5)):
                        app.ratio_vars[bucket].set(str(value))
                    app.save_policy()
                    ratio_result = next(row for row in panel.result['rows'] if row['bucket'] == 'Living')
                    self.assertEqual(ratio_result['current_available'], changed['current_available'] + 600)
                    self.assertEqual(ratio_result['available']['median'], changed['available']['median'] + 700)
                    self.assertEqual(panel.bucket_vars['Living']['extra_spending'].get(), '25')
                    # Three months accumulate monthly amounts, a single opening balance,
                    # and the extra $25 only once for the entire period.
                    panel.horizon_var.set('Next 3 months')
                    app.update()
                    three_month = panel.result
                    self.assertEqual(three_month['target_start'].isoformat(), '2024-08-01')
                    self.assertEqual(three_month['target_end'].isoformat(), '2024-10-31')
                    summary = three_month['summary']
                    self.assertEqual(summary['income']['expected'], 1950)
                    self.assertEqual(summary['spending']['expected'], 475)
                    self.assertAlmostEqual(summary['available']['expected'],
                        summary['opening']['expected'] + summary['income']['expected'] - summary['spending']['expected'])
                    self.assertEqual(panel.horizon_var.get(), 'Next 3 months')
                    self.assertEqual(panel.bucket_vars['Living']['extra_spending'].get(), '25')
                    # Check the actual app theme/layout at its minimum window size.
                    app.geometry('1060x700')
                    app.deiconify()
                    app.update()
                    self.assertFalse(panel.advanced_visible)
                    for widget in (panel.result_tree, panel.balance_value_label,
                                   panel.scope_label, panel.advanced_button):
                        self.assertTrue(widget.winfo_viewable())
                        self.assertLessEqual(widget.winfo_rooty() + widget.winfo_height(),
                                             panel.winfo_rooty() + panel.winfo_height())
                        self.assertLessEqual(widget.winfo_rootx() + widget.winfo_width(),
                                             panel.winfo_rootx() + panel.winfo_width())
                    error_dialog.assert_not_called()
                    self.assertEqual(callback_errors, [])
            finally:
                app.destroy()


if __name__ == '__main__':
    unittest.main()
