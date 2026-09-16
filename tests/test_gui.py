"""Opt-in integration checks using a temporary workbook and a real Tk canvas."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


@unittest.skipUnless(os.environ.get('FINANCE_HELPER_GUI_TESTS') == '1', 'Opt-in: requires a desktop')
class GuiIntegrationTests(unittest.TestCase):
    def test_entry_filters_charts_export_and_reload(self):
        from main import FinanceApp, AllocationMode, BUCKET_LABELS, CHART_TYPES
        from ledger import ExcelStorage, Ledger

        Path('.artifacts').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir='.artifacts') as directory:
            path = Path(directory) / 'test.xlsx'
            app = FinanceApp()
            app.withdraw()
            errors = []
            app.report_callback_exception = lambda *args: errors.append(args)
            try:
                with patch('main.messagebox.showerror') as error_dialog:
                    app.path_var.set(str(path))
                    app.load_file()
                    self.assertIsNotNone(app.ledger)
                    self.assertFalse(hasattr(app, 'note_var'))
                    self.assertNotIn('note', app.hist_tree['columns'])
                    self.assertIn('category', app.hist_tree['columns'])
                    self.assertEqual(app.card_vars['count'].get(), '0')
                    self.assertEqual(app.card_vars['available'].get(), '$0.00')
                    self.assertEqual(app.available_scope_var.get(), 'All records')
                    app.period_mode.set('Month')
                    app.month_var.set('2024-02')
                    self.assertTrue(app.apply_period())

                    app.txn_type.set('Income')
                    app.alloc_mode.set(AllocationMode.AUTO_SPLIT.value)
                    app.update_form()
                    app.category_var.set('Salary')
                    app.amount_var.set('1000.10')
                    app.date_var.set('2024-02-01')
                    app.source_var.set('Synthetic salary')
                    app.add_txn()
                    app.txn_type.set('Outflow')
                    app.update_form()
                    app.category_var.set('Groceries')
                    app.amount_var.set('200.25')
                    app.date_var.set('2024-02-29')
                    app.bucket_var.set(BUCKET_LABELS['Living'])
                    app.add_txn()
                    app.amount_var.set('300.00')
                    app.category_var.set('Investment purchase')
                    app.bucket_var.set(BUCKET_LABELS['Invest'])
                    app.add_txn()
                    self.assertEqual(app.card_vars['income'].get(), '$1,000.10')
                    self.assertEqual(app.card_vars['outflow'].get(), '$500.25')
                    self.assertEqual(app.card_vars['available'].get(), '$499.85')
                    self.assertEqual(app.card_vars['living'].get(), '$200.25')
                    self.assertEqual(len(app.hist_tree.get_children()), 3)

                    app.history_flow.set('Outflow')
                    app.history_bucket.set('Investments')
                    app.refresh_history()
                    self.assertEqual(len(app.hist_tree.get_children()), 1)
                    self.assertEqual(app.card_vars['count'].get(), '3')
                    app.history_category.set('Groceries')
                    app.refresh_history()
                    self.assertEqual(len(app.hist_tree.get_children()), 0)
                    app.history_bucket.set('Living')
                    app.refresh_history()
                    self.assertEqual(len(app.hist_tree.get_children()), 1)
                    app.history_category.set('All categories')
                    app.history_flow.set('Income')
                    app.history_bucket.set('Auto-split income')
                    app.refresh_history()
                    self.assertEqual(len(app.hist_tree.get_children()), 1)

                    # Every topic/type swaps onto the same real Tk canvas.
                    app.notebook.select(app.chart_tab)
                    app.update()
                    canvas = app.chart_canvas
                    for topic, types in CHART_TYPES.items():
                        app.chart_topic.set(topic)
                        app.on_chart_topic()
                        for chart_type in types:
                            app.chart_type.set(chart_type)
                            app.render_chart()
                            app.update_idletasks()
                            self.assertIs(app.chart_canvas, canvas)
                    output = Path(directory) / 'chart.png'
                    with patch('main.filedialog.asksaveasfilename', return_value=str(output.with_suffix('.txt'))):
                        app.export_chart()
                    self.assertTrue(output.read_bytes().startswith(b'\x89PNG\r\n\x1a\n'))

                    app.period_mode.set('Custom dates')
                    app.summary_scope.set('Selected period')
                    app.start_var.set('2024-02-29')
                    app.end_var.set('2024-02-29')
                    self.assertTrue(app.apply_period())
                    # Income before this selected day's spending remains available.
                    self.assertEqual(app.card_vars['available'].get(), '$499.85')
                    self.assertEqual(app.available_scope_var.get(), 'Through 2024-02-29')
                    app.period_mode.set('Month')
                    app.month_var.set('2024-03')
                    self.assertTrue(app.apply_period())
                    self.assertEqual(app.card_vars['count'].get(), '0')
                    self.assertEqual(app.card_vars['available'].get(), '$499.85')
                    self.assertEqual(app.available_scope_var.get(), 'Through 2024-03-31')
                    self.assertIn('No transactions', app.insight_var.get())

                    loaded = Ledger(ExcelStorage(str(path)))
                    self.assertEqual(len(loaded.transactions), 3)
                    self.assertEqual(loaded.transactions[-1].timestamp.isoformat(), '2024-02-29T00:00:00')
                    self.assertEqual(loaded.transactions[0].amount, 1000.10)
                    self.assertEqual(loaded.transactions[0].category, 'Salary')
                    self.assertEqual(loaded.transactions[0].source, 'Synthetic salary')
                    self.assertEqual(loaded.transactions[-1].category, 'Investment purchase')
                    error_dialog.assert_not_called()

                    before = path.read_bytes()
                    app.amount_var.set('-12')
                    app.add_txn()
                    error_dialog.assert_called_once()
                    self.assertEqual(path.read_bytes(), before)
                    error_dialog.reset_mock()
                    app.period_mode.set('Custom dates')
                    app.start_var.set('2024-03-01')
                    app.end_var.set('2024-02-01')
                    self.assertFalse(app.apply_period())
                    self.assertEqual(app.period_start.isoformat(), '2024-03-01')
                    error_dialog.assert_called_once()
                    self.assertEqual(errors, [])
                    app.period_mode.set('Month')
                    app.month_var.set('0001-01')
                    self.assertTrue(app.apply_period())
                    self.assertIn('No previous month', app.comparison_var.get())
            finally:
                app.destroy()

    def test_all_period_updates_after_entries_deletions_and_loading_another_ledger(self):
        from datetime import date, timedelta
        from main import FinanceApp, AllocationMode, BUCKET_LABELS

        Path('.artifacts').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir='.artifacts') as directory:
            app = FinanceApp()
            app.withdraw()
            try:
                with patch('main.messagebox.showerror') as errors:
                    self.assertEqual(app.period_mode.get(), 'All')
                    self.assertEqual(app.applied_mode, 'all')
                    self.assertEqual(app.summary_scope.get(), 'All records')
                    self.assertEqual(app.history_flow.get(), 'All flows')
                    self.assertEqual(app.history_bucket.get(), 'All buckets')
                    self.assertEqual(app.history_category.get(), 'All categories')
                    self.assertEqual(app.period_label_var.get(), 'All records · No transactions')
                    self.assertFalse(app.month_controls.winfo_manager())
                    self.assertFalse(app.custom_controls.winfo_manager())
                    app.path_var.set(str(Path(directory) / 'all.xlsx'))
                    app.load_file()
                    self.assertEqual(app.card_vars['count'].get(), '0')
                    self.assertEqual(app.card_vars['available'].get(), '$0.00')

                    for amount, day, category in [
                        ('10.00', '2022-12-31', 'Groceries'),
                        ('20.00', '2024-01-01', 'Dining Out'),
                        ('30.00', '2024-01-02', 'Education'),
                    ]:
                        app.amount_var.set(amount)
                        app.date_var.set(day)
                        app.category_var.set(category)
                        app.on_category_selected()
                        if category == 'Education':
                            self.assertEqual(app.bucket_var.get(), BUCKET_LABELS['Self-Inv'])
                            self.assertTrue(app.bucket_menu.instate(['disabled']))
                        app.source_var.set(f'Synthetic {category}')
                        app.add_txn()
                    self.assertEqual(app.period_start.isoformat(), '2022-12-31')
                    self.assertEqual(app.period_end.isoformat(), '2024-01-02')
                    self.assertEqual(app.card_vars['outflow'].get(), '$60.00')
                    self.assertEqual(app.card_vars['available'].get(), '-$60.00')
                    self.assertEqual(str(app.card_labels['available'].cget('foreground')), '#b94a48')
                    app.on_category_selected()
                    self.assertEqual(app.bucket_var.get(), BUCKET_LABELS['Self-Inv'])

                    app.txn_type.set('Income')
                    app.alloc_mode.set(AllocationMode.AUTO_SPLIT.value)
                    app.update_form()
                    self.assertEqual(app.category_var.get(), '')
                    app.category_var.set('Salary')
                    future_day = date.today() + timedelta(days=31)
                    app.amount_var.set('100.00')
                    app.date_var.set(future_day.isoformat())
                    app.add_txn()
                    self.assertEqual(app.period_end, future_day)
                    self.assertEqual(app.card_vars['count'].get(), '4')
                    self.assertEqual(app.card_vars['available'].get(), '$40.00')
                    self.assertEqual(str(app.card_labels['available'].cget('foreground')), '#087e8b')
                    self.assertEqual(app.available_scope_var.get(), 'All records')
                    self.assertTrue(app.period_label_var.get().startswith('All records'))

                    app.summary_group.set('Categories')
                    app.refresh_bucket_table()
                    self.assertEqual(len(app.dash_tree.get_children()), 3)
                    self.assertEqual(app.dash_tree['columns'][0], 'category')
                    self.assertEqual(app.dash_tree.item(app.dash_tree.get_children()[0], 'values')[0], 'Education')
                    self.assertEqual(app.card_vars['available'].get(), '$40.00')

                    # Scope changes update available even while the table shows categories.
                    # January's $50 outflow also carries forward $10 of earlier outflow.
                    app.period_mode.set('Month')
                    app.month_var.set('2024-01')
                    self.assertTrue(app.apply_period())
                    self.assertEqual(app.card_vars['available'].get(), '$40.00')
                    self.assertEqual(app.available_scope_var.get(), 'All records')
                    app.summary_scope.set('Selected period')
                    app.refresh_bucket_table()
                    self.assertEqual(app.dash_tree['columns'][0], 'category')
                    self.assertEqual(app.card_vars['available'].get(), '-$60.00')
                    self.assertEqual(app.available_scope_var.get(), 'Through 2024-01-31')
                    self.assertEqual(str(app.card_labels['available'].cget('foreground')), '#b94a48')
                    self.assertEqual(app.card_vars['outflow'].get(), '$50.00')
                    app.summary_scope.set('All records')
                    app.refresh_bucket_table()
                    self.assertEqual(app.card_vars['available'].get(), '$40.00')
                    self.assertEqual(app.available_scope_var.get(), 'All records')
                    self.assertEqual(str(app.card_labels['available'].cget('foreground')), '#087e8b')
                    app.period_mode.set('All')
                    app.on_period_mode()
                    app.summary_group.set('Budget buckets')
                    app.refresh_bucket_table()
                    self.assertEqual(app.dash_tree['columns'][0], 'bucket')
                    self.assertEqual(app.card_vars['available'].get(), '$40.00')

                    app.history_bucket.set(BUCKET_LABELS['Self-Inv'])
                    app.history_category.set('Education')
                    app.refresh_history()
                    self.assertEqual(len(app.hist_tree.get_children()), 1)
                    self.assertEqual(app.card_vars['count'].get(), '4')
                    app.history_bucket.set('All buckets')
                    app.history_category.set('All categories')
                    app.refresh_history()
                    with patch('main.messagebox.askyesno', return_value=True):
                        earliest = next(item for item in app.hist_tree.get_children()
                                        if app.hist_tree.item(item, 'values')[1] == '2022-12-31')
                        app.hist_tree.selection_set(earliest)
                        app.delete_txn()
                        self.assertEqual(app.period_start.isoformat(), '2024-01-01')
                        for _ in range(3):
                            app.hist_tree.selection_set(app.hist_tree.get_children()[0])
                            app.delete_txn()
                    self.assertEqual(app.card_vars['count'].get(), '0')
                    self.assertEqual(app.period_label_var.get(), 'All records · No transactions')
                    self.assertEqual((app.period_start, app.period_end), (date.today(), date.today()))
                    self.assertEqual(app.card_vars['available'].get(), '$0.00')

                    app.path_var.set(str(Path(directory) / 'another.xlsx'))
                    app.load_file()
                    self.assertEqual(app.applied_mode, 'all')
                    self.assertEqual(app.card_vars['count'].get(), '0')
                    self.assertEqual(app.card_vars['available'].get(), '$0.00')
                    self.assertEqual(app.available_scope_var.get(), 'All records')
                    self.assertIsNone(app._selection_source)
                    self.assertEqual(app.category_var.get(), '')
                    self.assertEqual(app.bucket_var.get(), '')
                    errors.assert_not_called()
            finally:
                app.destroy()


    def test_interest_is_allocated_and_saved_without_increasing_available(self):
        from main import FinanceApp, AllocationMode, BUCKET_LABELS
        from ledger import Bucket

        Path('.artifacts').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir='.artifacts') as directory:
            app = FinanceApp()
            app.withdraw()
            try:
                with patch('main.messagebox.showerror') as errors:
                    app.path_var.set(str(Path(directory) / 'interest.xlsx'))
                    app.load_file()
                    app.period_mode.set('Month')
                    app.summary_scope.set('Selected period')
                    app.month_var.set('2024-02')
                    self.assertTrue(app.apply_period())

                    def save(amount, day):
                        app.amount_var.set(amount)
                        app.date_var.set(day)
                        app.add_txn()

                    def rows():
                        return {values[0]: values[1:] for item in app.dash_tree.get_children()
                                for values in [app.dash_tree.item(item, 'values')]}

                    app.txn_type.set('Income')
                    app.alloc_mode.set(AllocationMode.AUTO_SPLIT.value)
                    app.update_form()
                    app.category_var.set('Salary')
                    app.on_category_selected()
                    save('100.00', '2024-01-10')
                    self.assertEqual(app.card_vars['available'].get(), '$100.00')
                    app.category_var.set('Interest income')
                    app.on_category_selected()
                    self.assertEqual(app.bucket_var.get(), BUCKET_LABELS['Saving'])
                    self.assertTrue(app.bucket_menu.instate(['disabled']))
                    self.assertTrue(app.split_chk.instate(['disabled']))
                    self.assertEqual(app.alloc_mode.get(), AllocationMode.DIRECT.value)
                    save('10.00', '2024-01-15')
                    self.assertEqual(app.ledger.transactions[-1].bucket, 'Saving')
                    self.assertEqual(app.card_vars['available'].get(), '$100.00')

                    app.category_var.set('Salary')
                    app.on_category_selected()
                    self.assertEqual(app.alloc_mode.get(), AllocationMode.AUTO_SPLIT.value)
                    self.assertFalse(app.split_chk.instate(['disabled']))
                    save('100.00', '2024-02-01')
                    app.txn_type.set('Outflow')
                    app.update_form()
                    app.category_var.set('Groceries')
                    app.on_category_selected()
                    save('10.00', '2024-02-02')
                    self.assertEqual(app.dash_tree['columns'], ('bucket', 'allocated', 'spent', 'available'))
                    self.assertEqual([app.dash_tree.heading(key, 'text') for key in app.dash_tree['columns']],
                                     ['Budget Bucket', 'Allocated', 'Used/Saved', 'Available'])
                    self.assertEqual(rows()['Savings'], ('$5.00', '$0.00', '$10.00'))
                    self.assertEqual(rows()['Living'], ('$40.00', '$10.00', '$70.00'))
                    self.assertEqual(app.card_vars['available'].get(), '$190.00')

                    app.txn_type.set('Income')
                    app.update_form()
                    app.category_var.set('Interest income')
                    app.on_category_selected()
                    app.source_var.set('Synthetic February interest')
                    save('2.00', '2024-02-03')
                    self.assertEqual(rows()['Savings'], ('$7.00', '$2.00', '$10.00'))
                    self.assertEqual(app.card_vars['income'].get(), '$102.00')
                    self.assertEqual(app.card_vars['available'].get(), '$190.00')
                    self.assertEqual(app.available_scope_var.get(), 'Through 2024-02-29')
                    self.assertEqual(app.card_vars['outflow'].get(), '$10.00')
                    self.assertEqual(len(app.ledger.transactions), 5)
                    app.history_category.set('Interest income')
                    app.refresh_history()
                    self.assertEqual(len(app.hist_tree.get_children()), 1)
                    values = app.hist_tree.item(app.hist_tree.get_children()[0], 'values')
                    self.assertEqual(values[4:], ('Savings', 'Interest income', 'Synthetic February interest'))

                    app.period_mode.set('All')
                    app.on_period_mode()
                    self.assertEqual(app.card_vars['income'].get(), '$212.00')
                    self.assertEqual(app.period_summary['allocatable_income'], 200)
                    self.assertEqual(rows()['Savings'], ('$22.00', '$12.00', '$10.00'))
                    for bucket, value in zip(Bucket, ('60', '20', '10', '10')):
                        app.ratio_vars[bucket].set(value)
                    app.save_policy()
                    self.assertEqual(rows()['Savings'], ('$32.00', '$12.00', '$20.00'))
                    self.assertEqual(app.period_summary['interest'], 12)
                    app.load_file()
                    self.assertEqual(rows()['Savings'], ('$32.00', '$12.00', '$20.00'))
                    self.assertEqual(app.card_vars['available'].get(), '$190.00')
                    self.assertEqual(app.ledger.transactions[-1].category, 'Interest income')

                    # An empty later month still shows funds available from earlier records.
                    app.period_mode.set('Month')
                    app.month_var.set('2024-03')
                    self.assertTrue(app.apply_period())
                    self.assertEqual(rows()['Savings'], ('$0.00', '$0.00', '$20.00'))
                    self.assertEqual(app.card_vars['available'].get(), '$190.00')
                    self.assertEqual(app.available_scope_var.get(), 'Through 2024-03-31')
                    app.summary_scope.set('All records')
                    app.refresh_bucket_table()
                    self.assertEqual(rows()['Savings'], ('$32.00', '$12.00', '$20.00'))
                    self.assertEqual(app.card_vars['available'].get(), '$190.00')
                    self.assertEqual(app.available_scope_var.get(), 'All records')
                    # Deleting the single income record reverses both budget entries once.
                    interest_id = app.ledger.transactions[-1].txn_id
                    app.period_mode.set('All')
                    app.on_period_mode()
                    selected = next(item for item in app.hist_tree.get_children()
                                    if int(app.hist_tree.item(item, 'values')[0]) == interest_id)
                    app.hist_tree.selection_set(selected)
                    with patch('main.messagebox.askyesno', return_value=True):
                        app.delete_txn()
                    app.load_file()
                    self.assertEqual(rows()['Savings'], ('$30.00', '$10.00', '$20.00'))
                    self.assertEqual(len(app.ledger.transactions), 4)
                    self.assertEqual(app.card_vars['income'].get(), '$210.00')
                    self.assertEqual(app.card_vars['outflow'].get(), '$10.00')
                    self.assertEqual(app.card_vars['available'].get(), '$190.00')
                    errors.assert_not_called()
            finally:
                app.destroy()


    def test_linked_selection_orders_reset_and_income_modes(self):
        from main import FinanceApp, AllocationMode
        from categories import INCOME_CATEGORIES, OUTFLOW_CATEGORIES

        Path('.artifacts').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir='.artifacts') as directory:
            path = Path(directory) / 'linked.xlsx'
            app = FinanceApp()
            app.withdraw()
            try:
                with patch('main.messagebox.showerror') as errors:
                    app.path_var.set(str(path))
                    app.load_file()
                    app.amount_var.set('25.00')
                    app.source_var.set('Synthetic linked selection')
                    app.date_var.set('2024-02-01')

                    def category(value):
                        app.category_var.set(value)
                        app.on_category_selected()

                    def bucket(value):
                        app.bucket_var.set(value)
                        app.on_budget_bucket_selected()

                    self.assertEqual(app.category_menu['values'], OUTFLOW_CATEGORIES)
                    category('Education')
                    self.assertEqual(app.bucket_var.get(), 'Self-improvement')
                    self.assertTrue(app.bucket_menu.instate(['disabled']))
                    # Category-first keeps the full category list and updates its locked bucket.
                    category('Groceries')
                    self.assertEqual(app.bucket_var.get(), 'Living')
                    self.assertTrue(app.bucket_menu.instate(['disabled']))
                    self.assertEqual(app.category_menu['values'], OUTFLOW_CATEGORIES)
                    category('Other')
                    self.assertEqual(app.bucket_var.get(), '')
                    self.assertTrue(app.bucket_menu.instate(['readonly', '!disabled']))
                    app.reset_selection()
                    self.assertEqual((app.category_var.get(), app.bucket_var.get()), ('', ''))
                    self.assertTrue(app.bucket_menu.instate(['readonly', '!disabled']))
                    self.assertEqual(app.amount_var.get(), '25.00')
                    self.assertEqual(app.source_var.get(), 'Synthetic linked selection')
                    self.assertEqual(app.date_var.get(), '2024-02-01')

                    bucket('Investments')
                    self.assertEqual(app.category_menu['values'], ('Investment purchase', 'Other', 'Uncategorized'))
                    self.assertEqual(app.category_var.get(), '')
                    # Before a category is picked, changing the bucket changes the filter.
                    bucket('Savings')
                    self.assertEqual(app.category_menu['values'], ('Savings transfer', 'Other', 'Uncategorized'))
                    category('Savings transfer')
                    self.assertTrue(app.bucket_menu.instate(['disabled']))
                    app.add_txn()
                    self.assertEqual(app.ledger.transactions[-1].bucket, 'Saving')
                    self.assertEqual(app.ledger.transactions[-1].category, 'Savings transfer')
                    self.assertTrue(app.bucket_menu.instate(['disabled']))
                    self.assertEqual(app.category_menu['values'], ('Savings transfer', 'Other', 'Uncategorized'))

                    app.reset_selection()
                    category('Other')
                    self.assertTrue(app.bucket_menu.instate(['readonly', '!disabled']))
                    self.assertIn('shared', app.selection_hint_var.get())
                    bucket('Self-improvement')
                    self.assertTrue(app.bucket_menu.instate(['disabled']))
                    category('Groceries')
                    self.assertEqual(app.bucket_var.get(), 'Living')
                    category('Other')
                    self.assertEqual(app.bucket_var.get(), 'Self-improvement')
                    app.amount_var.set('12.00')
                    app.add_txn()
                    self.assertEqual(app.ledger.transactions[-1].bucket, 'Self-Inv')
                    self.assertEqual(app.ledger.transactions[-1].category, 'Other')

                    # Incompatible stale state cannot be written even outside normal UI events.
                    before = path.read_bytes()
                    app.category_var.set('Groceries')
                    app.amount_var.set('8.00')
                    app.add_txn()
                    errors.assert_called_once()
                    self.assertEqual(path.read_bytes(), before)
                    errors.reset_mock()
                    app.reset_selection()
                    category('Uncategorized')
                    app.add_txn()
                    errors.assert_called_once()
                    self.assertEqual(path.read_bytes(), before)
                    errors.reset_mock()

                    app.txn_type.set('Income')
                    app.update_form()
                    self.assertEqual((app.category_var.get(), app.bucket_var.get()), ('', ''))
                    self.assertEqual(app.category_menu['values'], INCOME_CATEGORIES)
                    bucket('Investments')
                    self.assertNotIn('Interest income', app.category_menu['values'])
                    category('Salary')
                    self.assertTrue(app.bucket_menu.instate(['disabled']))
                    app.add_txn()
                    self.assertEqual(app.ledger.transactions[-1].bucket, 'Invest')
                    app.alloc_mode.set(AllocationMode.AUTO_SPLIT.value)
                    app.on_allocation_mode_changed()
                    self.assertEqual(app.category_menu['values'], INCOME_CATEGORIES)
                    self.assertTrue(app.bucket_menu.instate(['disabled']))
                    app.amount_var.set('100.00')
                    app.add_txn()
                    self.assertIsNone(app.ledger.transactions[-1].bucket)

                    category('Interest income')
                    self.assertEqual(app.bucket_var.get(), 'Savings')
                    self.assertTrue(app.split_chk.instate(['disabled']))
                    app.reset_selection()
                    self.assertEqual(app.alloc_mode.get(), AllocationMode.AUTO_SPLIT.value)
                    self.assertFalse(app.split_chk.instate(['disabled']))
                    self.assertEqual(app.category_var.get(), '')
                    app.alloc_mode.set(AllocationMode.DIRECT.value)
                    app.on_allocation_mode_changed()
                    category('Salary')
                    self.assertTrue(app.bucket_menu.instate(['readonly', '!disabled']))
                    bucket('Living')
                    self.assertTrue(app.bucket_menu.instate(['disabled']))
                    app.txn_type.set('Outflow')
                    app.update_form()
                    self.assertFalse(app.split_chk.winfo_manager())
                    self.assertEqual(app.category_menu['values'], OUTFLOW_CATEGORIES)
                    self.assertTrue(app.bucket_menu.instate(['readonly', '!disabled']))
                    self.assertEqual((app.category_var.get(), app.bucket_var.get()), ('', ''))
                    errors.assert_not_called()
            finally:
                app.destroy()


if __name__ == '__main__':
    unittest.main()
