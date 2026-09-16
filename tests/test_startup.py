"""Startup stays lightweight; deferred charts always show the latest ledger."""
from datetime import datetime
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


class StartupImportTests(unittest.TestCase):
    def test_original_path_option_remains_available(self):
        result = subprocess.run(
            [sys.executable, 'main.py', '--path', 'synthetic.xlsx', '--help'],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('--path', result.stdout)
        self.assertIn('--ledger', result.stdout)

    def test_importing_app_does_not_load_plotting_or_excel_libraries(self):
        result = subprocess.run(
            [sys.executable, '-c',
             "import sys; import main; "
             "assert 'matplotlib' not in sys.modules; "
             "assert 'openpyxl' not in sys.modules"],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


@unittest.skipUnless(os.environ.get('FINANCE_HELPER_GUI_TESTS') == '1', 'Opt-in: requires a desktop')
class StartupChartTests(unittest.TestCase):
    def test_failed_startup_load_does_not_leave_loading_status(self):
        from main import FinanceApp

        with patch('main.messagebox.showerror') as errors:
            app = FinanceApp(auto_load_path=Path('.artifacts') / 'invalid.txt')
            try:
                self.assertIsNone(app.ledger)
                self.assertIn('Could not load ledger', app.status_var.get())
                errors.assert_called_once()
            finally:
                app.destroy()

    def test_deferred_chart_refreshes_after_hidden_edits_and_period_changes(self):
        from main import FinanceApp
        from ledger import ExcelStorage, Ledger, TxnType

        Path('.artifacts').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir='.artifacts') as directory:
            path = Path(directory) / 'startup.xlsx'
            ledger = Ledger(ExcelStorage(path))
            ledger.add(TxnType.INCOME, 100, 'Synthetic income', '', 'Living',
                       datetime(2024, 1, 1), 'Salary')
            app = FinanceApp()
            app.withdraw()
            self.addCleanup(app.destroy)
            callback_errors = []
            app.report_callback_exception = lambda *args: callback_errors.append(args)
            with patch('main.messagebox.showerror') as errors:
                app.path_var.set(str(path))
                app.load_file()
                app.update()
                self.assertIsNone(app.chart_canvas)
                self.assertIsNone(app.figure)
                self.assertEqual(app.card_vars['count'].get(), '1')

                app.notebook.select(app.chart_tab)
                app.update()
                canvas, first_figure = app.chart_canvas, app.figure
                self.assertIsNotNone(canvas)
                self.assertIsNotNone(first_figure)
                self.assertFalse(app._chart_dirty)

                app.notebook.select(app.overview_tab)
                app.update()
                app.notebook.select(app.chart_tab)
                app.update()
                self.assertIs(app.figure, first_figure)

                app.notebook.select(app.overview_tab)
                app.update()
                app.ledger.add(TxnType.OUTFLOW, 25, 'Synthetic groceries', '', 'Living',
                               datetime(2024, 2, 1), 'Groceries')
                app.refresh()
                app.period_mode.set('Month')
                app.month_var.set('2024-02')
                self.assertTrue(app.apply_period())
                self.assertIs(app.figure, first_figure)
                app.notebook.select(app.chart_tab)
                app.update()
                self.assertIs(app.chart_canvas, canvas)
                self.assertIsNot(app.figure, first_figure)
                self.assertEqual(app.period_summary['outflow'], 25)
                self.assertEqual(max(bar.get_height() for bar in app.figure.axes[0].patches), 25)

                # A new ledger loaded while Charts is hidden must replace the old chart.
                app.notebook.select(app.overview_tab)
                app.update()
                old_figure = app.figure
                app.path_var.set(str(Path(directory) / 'empty.xlsx'))
                app.load_file()
                self.assertIs(app.figure, old_figure)
                app.notebook.select(app.chart_tab)
                app.update()
                self.assertIsNot(app.figure, old_figure)
                self.assertIn('No data to display', [text.get_text() for text in app.figure.axes[0].texts])

                # Refreshing a visible chart remains immediate and export uses it.
                previous = app.figure
                app.refresh()
                self.assertIsNot(app.figure, previous)
                output = Path(directory) / 'deferred-chart.png'
                with patch('main.filedialog.asksaveasfilename', return_value=str(output)):
                    app.export_chart()
                self.assertTrue(output.read_bytes().startswith(b'\x89PNG\r\n\x1a\n'))
                self.assertEqual(callback_errors, [])
                errors.assert_not_called()


if __name__ == '__main__':
    unittest.main()
