import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook, load_workbook

from categories import (
    CATEGORIES, CATEGORY_BUCKET_DEFAULTS, INCOME_CATEGORIES, INTEREST_CATEGORY,
    category_name, is_interest_category,
)
from ledger import AllocationPolicy, Bucket, ExcelStorage, Ledger, Transaction, TxnType, validate_amount


class LedgerTests(unittest.TestCase):
    def setUp(self):
        Path('.artifacts').mkdir(exist_ok=True)
        self.tempdir = tempfile.TemporaryDirectory(dir='.artifacts')
        self.addCleanup(self.tempdir.cleanup)
        self.path = Path(self.tempdir.name) / 'test_ledger.xlsx'

    def workbook(self, headers=None, rows=(), settings=None, sheet='Transactions'):
        wb = Workbook()
        try:
            ws = wb.active
            ws.title = sheet
            ws.append(headers or ['TxnID', 'TimestampISO', 'Type', 'Amount', 'Source', 'Note', 'Bucket'])
            for row in rows:
                ws.append(row)
            if settings is not None:
                settings_sheet = wb.create_sheet('Settings')
                for row in settings:
                    settings_sheet.append(row)
            wb.save(self.path)
        finally:
            wb.close()
        return ExcelStorage(self.path)

    def test_selected_date_is_persisted_and_reload_does_not_rewrite_new_schema(self):
        storage = ExcelStorage(self.path)
        ledger = Ledger(storage)
        selected = datetime(2024, 2, 29, 13, 45, 12)
        ledger.add(TxnType.INCOME, '123.45', 'Salary', 'Backdated', None, timestamp=selected)
        ledger.add(TxnType.OUTFLOW, 23.45, 'Books', '', Bucket.SELF_IMPROVE.value, timestamp=selected)
        before = self.path.read_bytes()
        restored = Ledger(ExcelStorage(self.path))
        self.assertEqual(restored.transactions[0].timestamp, selected)
        self.assertEqual(restored.transactions[0].amount, 123.45)
        self.assertEqual(restored.transactions[0].source, 'Salary')
        self.assertEqual(restored.transactions[0].note, '', 'New workbooks no longer contain a Note column.')
        self.assertEqual(restored.transactions[1].bucket, 'Self-Inv')
        self.assertEqual(self.path.read_bytes(), before)

    def test_new_workbook_has_category_and_description_storage_without_note(self):
        storage = ExcelStorage(self.path)
        storage.ensure_initialized()
        wb = load_workbook(self.path)
        try:
            self.assertEqual(
                [cell.value for cell in wb['Transactions'][1]],
                ['TxnID', 'TimestampISO', 'Type', 'Amount', 'Source', 'Bucket', 'Category'],
            )
        finally:
            wb.close()

    def test_legacy_bucket_schema_loads_uncategorized_without_rewriting(self):
        storage = self.workbook(rows=[
            [1, '2026-09-01', 'Outflow', 25, 'Dinner with friends', 'Keep this legacy note', 'Living'],
            [2, '2026-09-02', 'Income', 100, 'Work', 'Old income note', 'Split'],
        ])
        before = self.path.read_bytes()
        ledger = Ledger(storage)
        self.assertEqual([txn.category for txn in ledger.transactions], ['Uncategorized', 'Uncategorized'])
        self.assertEqual(ledger.transactions[0].source, 'Dinner with friends')
        self.assertEqual(ledger.transactions[0].note, 'Keep this legacy note')
        self.assertEqual(self.path.read_bytes(), before)

    def test_next_add_appends_only_category_and_preserves_legacy_data(self):
        headers = ['TxnID', 'TimestampISO', 'Type', 'Amount', 'Source', 'Note', 'Bucket', 'Custom']
        old_row = [1, '2026-09-01', 'Outflow', 25, 'Dinner with friends', 'Keep this legacy note', 'Living', 'Keep custom value']
        storage = self.workbook(headers=headers, rows=[old_row])
        ledger = Ledger(storage)
        ledger.add(TxnType.OUTFLOW, 8, 'Morning coffee', '', 'Living', category='Dining Out')
        wb = load_workbook(self.path)
        try:
            ws = wb['Transactions']
            self.assertEqual([cell.value for cell in ws[1]], headers + ['Category'])
            self.assertEqual([cell.value for cell in ws[2]], old_row + [None])
            self.assertEqual(ws['E3'].value, 'Morning coffee')
            self.assertEqual(ws['I3'].value, 'Dining Out')
        finally:
            wb.close()
        restored = storage.load_txns()
        self.assertEqual(restored[0].category, 'Uncategorized')
        self.assertEqual(restored[0].note, 'Keep this legacy note')
        self.assertEqual(restored[1].category, 'Dining Out')

    def test_categories_roundtrip_independently_of_budget_buckets(self):
        ledger = Ledger(ExcelStorage(self.path))
        ledger.add(TxnType.OUTFLOW, 10, 'A book', '', 'Living', category='Education')
        ledger.add(TxnType.OUTFLOW, 20, 'A course', '', 'Self-Inv', category='Education')
        ledger.add(TxnType.OUTFLOW, 30, 'Supermarket', '', 'Living', category='Groceries')
        ledger.add(TxnType.INCOME, 100, 'Work', '', None, category='Salary')
        ledger.add(TxnType.INCOME, 500, 'University award', '', None, category='Scholarship')
        ledger.add(TxnType.INCOME, 200, 'Youth Allowance', '', 'Living', category='Government')
        ledger.reload()
        self.assertEqual(
            [(txn.bucket, txn.category) for txn in ledger.transactions],
            [('Living', 'Education'), ('Self-Inv', 'Education'), ('Living', 'Groceries'), (None, 'Salary'),
             (None, 'Scholarship'), ('Living', 'Government')],
        )

    def test_invalid_categories_are_rejected_before_any_file_mutation(self):
        storage = self.workbook()
        ledger = Ledger(storage)
        before = self.path.read_bytes()
        for ttype, bucket, category in [
            (TxnType.OUTFLOW, 'Living', 'Typo'),
            (TxnType.OUTFLOW, 'Living', 'Salary'),
            (TxnType.INCOME, None, 'Groceries'),
        ]:
            with self.subTest(category=category), self.assertRaisesRegex(ValueError, 'valid category'):
                ledger.add(ttype, 10, 'Description', '', bucket, category=category)
            self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(ledger.transactions, [])

    def test_interest_is_recorded_once_and_allocated_and_saved_together(self):
        ledger = Ledger(ExcelStorage(self.path))
        ledger.add(TxnType.INCOME, 100, 'Pay', '', None, category='Salary')
        baseline, _ = ledger.get_summary()
        original = next(row for row in baseline if row['bucket'] == 'Saving')
        ledger.add(TxnType.INCOME, 12.34, 'Bank interest', '', 'Saving', category=INTEREST_CATEGORY)
        ledger.reload()
        interest = ledger.transactions[-1]
        self.assertEqual((interest.bucket, interest.category, interest.amount), ('Saving', INTEREST_CATEGORY, 12.34))
        self.assertEqual(len(ledger.transactions), 2)
        self.assertTrue(all(txn.txn_type == TxnType.INCOME for txn in ledger.transactions))
        rows, income = ledger.get_summary()
        savings = next(row for row in rows if row['bucket'] == 'Saving')
        self.assertEqual(income, 112.34)
        self.assertAlmostEqual(sum(row['allocated'] for row in rows), 112.34)
        self.assertEqual(savings['interest'], 12.34)
        self.assertAlmostEqual(savings['allocated'], original['allocated'] + 12.34)
        self.assertEqual(savings['used_saved'], 12.34)
        self.assertEqual(savings['spent'], 0)
        self.assertEqual(savings['remaining'], original['remaining'])
        ledger.delete(interest.txn_id)
        ledger.reload()
        self.assertEqual(ledger.get_summary(), (baseline, 100))
        self.assertEqual(len(ledger.transactions), 1)

    def test_interest_outside_savings_is_rejected_before_file_mutation(self):
        storage = self.workbook()
        ledger = Ledger(storage)
        before = self.path.read_bytes()
        for bucket in (None, 'Split', 'Legacy', 'Living', 'Invest', 'Self-Inv'):
            with self.subTest(bucket=bucket), self.assertRaisesRegex(ValueError, 'budget bucket'):
                ledger.add(TxnType.INCOME, 10, 'Interest', '', bucket, category=INTEREST_CATEGORY)
            self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(ledger.transactions, [])

    def test_direct_storage_rejects_interest_outside_savings_before_creating_file(self):
        storage = ExcelStorage(self.path)
        for bucket in (None, 'Split', 'Legacy', 'Living', 'Invest', 'Self-Inv'):
            txn = Transaction(1, datetime(2026, 9, 1), TxnType.INCOME, 10, 'Interest', '', bucket, INTEREST_CATEGORY)
            with self.subTest(bucket=bucket), self.assertRaisesRegex(ValueError, 'Interest income.*budget bucket'):
                storage.add_txn(txn)
            self.assertFalse(self.path.exists())

    def test_direct_storage_rejects_split_interest_without_changing_existing_file(self):
        storage = self.workbook()
        before = self.path.read_bytes()
        txn = Transaction(1, datetime(2026, 9, 1), TxnType.INCOME, 10, 'Interest', '', 'Split', INTEREST_CATEGORY)
        with self.assertRaisesRegex(ValueError, 'Interest income.*budget bucket'):
            storage.add_txn(txn)
        self.assertEqual(self.path.read_bytes(), before)

    def test_dividends_remain_ordinary_income_and_may_be_automatically_allocated(self):
        ledger = Ledger(ExcelStorage(self.path))
        ledger.add(TxnType.INCOME, 100, 'Dividend', '', None, category='Dividends')
        ledger.reload()
        self.assertEqual((ledger.transactions[0].bucket, ledger.transactions[0].category), (None, 'Dividends'))
        rows, income = ledger.get_summary()
        self.assertEqual(income, 100)
        self.assertEqual(sum(row['allocated'] for row in rows), 100)
        self.assertEqual(sum(row['interest'] for row in rows), 0)

    def test_legacy_combined_interest_label_is_preserved_without_rewriting_or_reclassifying(self):
        storage = self.workbook(
            headers=['TxnID', 'TimestampISO', 'Type', 'Amount', 'Source', 'Bucket', 'Category'],
            rows=[[1, '2026-09-01', 'Income', 100, 'Income', 'Split', 'Interest & Dividends']],
        )
        before = self.path.read_bytes()
        ledger = Ledger(storage)
        self.assertEqual(ledger.transactions[0].category, 'Interest & Dividends')
        self.assertIsNone(ledger.transactions[0].bucket)
        self.assertEqual(self.path.read_bytes(), before)
        rows, _ = ledger.get_summary()
        self.assertEqual(sum(row['allocated'] for row in rows), 100)
        self.assertEqual(sum(row['interest'] for row in rows), 0)

    def test_legacy_split_interest_is_loaded_unchanged_and_assigned_to_unclassified_summary(self):
        storage = self.workbook(
            headers=['TxnID', 'TimestampISO', 'Type', 'Amount', 'Source', 'Bucket', 'Category'],
            rows=[[1, '2026-09-01', 'Income', 25, 'Bank interest', 'Split', 'Interest']],
        )
        before = self.path.read_bytes()
        ledger = Ledger(storage)
        self.assertEqual(ledger.transactions[0].category, 'Interest')
        self.assertIsNone(ledger.transactions[0].bucket)
        self.assertEqual(self.path.read_bytes(), before)
        rows, _ = ledger.get_summary()
        unclassified = next(row for row in rows if row['bucket'] == 'Unclassified')
        self.assertEqual(unclassified['interest'], 25)
        self.assertEqual(sum(row['allocated'] for row in rows), 25)
        self.assertEqual(unclassified['used_saved'], 25)
        self.assertEqual(unclassified['remaining'], 0)

    def test_historical_interest_in_other_bucket_is_preserved_on_load(self):
        storage = self.workbook(
            headers=['TxnID', 'TimestampISO', 'Type', 'Amount', 'Source', 'Bucket', 'Category'],
            rows=[[1, '2026-09-01', 'Income', 25, 'Bank interest', 'Living', INTEREST_CATEGORY]],
        )
        before = self.path.read_bytes()
        ledger = Ledger(storage)
        self.assertEqual((ledger.transactions[0].bucket, ledger.transactions[0].category), ('Living', INTEREST_CATEGORY))
        self.assertEqual(self.path.read_bytes(), before)
        rows, _ = ledger.get_summary()
        living = next(row for row in rows if row['bucket'] == 'Living')
        self.assertEqual(living['interest'], 25)
        self.assertEqual(living['remaining'], 0)
        self.assertEqual(living['used_saved'], 25)
        self.assertEqual(sum(row['allocated'] for row in rows), 25)

    def test_direct_storage_rejects_invalid_category_before_creating_file(self):
        txn = Transaction(1, datetime(2026, 9, 1), TxnType.OUTFLOW, 10, 'Description', '', 'Living', 'Typo')
        with self.assertRaisesRegex(ValueError, 'valid category'):
            ExcelStorage(self.path).add_txn(txn)
        self.assertFalse(self.path.exists())

    def test_reordered_category_header_and_historical_labels_are_preserved(self):
        storage = self.workbook(
            headers=['Category', 'Note', 'Amount', 'Bucket', 'Type', 'Source', 'TxnID', 'TimestampISO'],
            rows=[
                ['Pet supplies', 'Legacy note', 10, 'Living', 'Outflow', 'Dog food', 1, '2026-09-01'],
                ['  ', None, 20, 'Invest', 'Outflow', 'Fund', 2, '2026-09-02'],
            ],
        )
        before = self.path.read_bytes()
        ledger = Ledger(storage)
        self.assertEqual([txn.category for txn in ledger.transactions], ['Pet supplies', 'Uncategorized'])
        self.assertEqual(self.path.read_bytes(), before)
        ledger.add(TxnType.OUTFLOW, 5, 'Milk', '', 'Living', category='Groceries')
        restored = storage.load_txns()
        self.assertEqual(restored[0].category, 'Pet supplies')
        self.assertEqual(restored[-1].category, 'Groceries')
        self.assertEqual(restored[-1].source, 'Milk')

    def test_category_defaults_and_blank_normalization(self):
        self.assertEqual(len(CATEGORIES), len(set(CATEGORIES)))
        self.assertEqual(CATEGORY_BUCKET_DEFAULTS['Education'], 'Self-Inv')
        self.assertEqual(CATEGORY_BUCKET_DEFAULTS['Investment purchase'], 'Invest')
        self.assertEqual(CATEGORY_BUCKET_DEFAULTS['Savings transfer'], 'Saving')
        self.assertEqual(CATEGORY_BUCKET_DEFAULTS['Groceries'], 'Living')
        self.assertEqual(CATEGORY_BUCKET_DEFAULTS[INTEREST_CATEGORY], 'Saving')
        self.assertNotIn('Uncategorized', CATEGORY_BUCKET_DEFAULTS)
        self.assertNotIn('Salary', CATEGORY_BUCKET_DEFAULTS)
        self.assertEqual(category_name(None), 'Uncategorized')
        self.assertEqual(category_name('  '), 'Uncategorized')
        self.assertEqual(category_name(' Pets '), 'Pets')
        self.assertIn(INTEREST_CATEGORY, INCOME_CATEGORIES)
        self.assertIn('Dividends', INCOME_CATEGORIES)
        self.assertNotIn('Interest & Dividends', INCOME_CATEGORIES)
        for label in ('Interest income', 'Interest', '  INTEREST INCOME  '):
            self.assertTrue(is_interest_category(label))
        for label in (None, '', 'Dividends', 'Interest & Dividends', 'Other income'):
            self.assertFalse(is_interest_category(label))

    def test_invalid_amounts_are_rejected_before_any_persistence(self):
        ledger = Ledger(ExcelStorage(self.path))
        before = self.path.read_bytes()
        invalid_values = [-1, 0, float('nan'), float('inf'), float('-inf'), '1.001', 'nope', None, '1e500']
        for value in invalid_values:
            with self.subTest(value=value), self.assertRaises(ValueError):
                ledger.add(TxnType.INCOME, value, '', '', None)
            self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(ledger.transactions, [])
        self.assertEqual(validate_amount('0.01'), 0.01)
        self.assertEqual(validate_amount('12.340'), 12.34)

    def test_invalid_policy_update_preserves_existing_policy(self):
        policy = AllocationPolicy()
        before = policy.ratios.copy()
        invalid_values = [(-1, 2, 0, 0), (0, 0, 0, 0), (float('nan'), 1, 1, 1), (1, float('inf'), 1, 1), (None, 1, 1, 1)]
        for values in invalid_values:
            with self.subTest(values=values), self.assertRaises(ValueError):
                policy.update(*values)
            self.assertEqual(policy.ratios, before)
        storage = ExcelStorage(self.path)
        storage.ensure_initialized()
        contents = self.path.read_bytes()
        policy.ratios[Bucket.LIVING] = float('nan')
        with self.assertRaises(ValueError):
            storage.save_policy(policy)
        self.assertEqual(self.path.read_bytes(), contents)

    def test_unknown_historical_buckets_are_included_in_lifetime_summary(self):
        storage = self.workbook(rows=[
            [1, '2025-01-01T00:00:00', 'Income', 100, '', '', 'Legacy'],
            [2, '2026-09-01T00:00:00', 'Outflow', 30, '', '', 'Legacy'],
            [3, '2026-09-01T00:00:00', 'Outflow', 20, '', '', 'Invest'],
        ])
        ledger = Ledger(storage)
        rows, income = ledger.get_summary()
        buckets = {row['bucket']: row for row in rows}
        self.assertEqual(income, 100)
        self.assertEqual(buckets['Unclassified'], {'bucket': 'Unclassified', 'allocated': 100.0, 'interest': 0.0,
                                                 'spent': 30.0, 'used_saved': 30.0, 'remaining': 70.0})
        self.assertEqual(sum(row['spent'] for row in rows), 50)

    def test_reordered_headers_and_empty_first_column_allow_loading_and_deletion(self):
        storage = self.workbook(
            headers=['Note', 'Amount', 'Bucket', 'Type', 'Source', 'TxnID', 'TimestampISO'],
            rows=[
                [None, 10, 'Living', 'Outflow', '', 8, '2026-09-01'],
                [None, 20, 'Invest', 'Outflow', '', '9', '2026-09-02'],
            ])
        self.assertEqual([txn.txn_id for txn in storage.load_txns()], [8, 9])
        self.assertEqual(storage.next_id(), 10)
        self.assertTrue(storage.delete_txn(9))
        self.assertEqual([txn.txn_id for txn in storage.load_txns()], [8])
        self.assertFalse(storage.delete_txn(99))
        ledger = Ledger(storage)
        ledger.add(TxnType.INCOME, 5, 'Gift', '', None, timestamp=datetime(2026, 9, 3))
        self.assertEqual(storage.load_txns()[-1].source, 'Gift')

    def test_old_schema_migration_uses_headers_and_preserves_columns(self):
        headers = ['Note', 'ExpenseKind', 'Amount', 'TxnID', 'Method', 'Type', 'TimestampISO', 'Source']
        storage = self.workbook(headers=headers, rows=[
            ['Food', 'Necessary', 10, 1, 'cash', 'Expense', '2026-08-01', 'Groceries'],
            ['Course', 'Optional', 20, 2, 'bank', 'Expense', '2026-08-02', 'Class'],
            ['Salary', None, 100, 3, 'bank', 'Income', '2026-08-03', 'Work'],
        ])
        transactions = storage.load_txns()
        self.assertEqual([txn.bucket for txn in transactions], ['Living', 'Self-Inv', None])
        self.assertEqual([txn.txn_type for txn in transactions], [TxnType.OUTFLOW, TxnType.OUTFLOW, TxnType.INCOME])
        self.assertEqual([txn.note for txn in transactions], ['Food', 'Course', 'Salary'])
        wb = load_workbook(self.path)
        try:
            self.assertEqual([cell.value for cell in wb['Transactions'][1]], headers + ['Bucket'])
            self.assertEqual(wb['Transactions']['E2'].value, 'cash')
        finally:
            wb.close()
        before = self.path.read_bytes()
        storage.load_txns()
        self.assertEqual(self.path.read_bytes(), before)

    def test_invalid_rows_and_legacy_negative_values_have_visible_warnings(self):
        storage = self.workbook(rows=[
            [1, '2026-09-01', 'Outflow', -15, '', '', 'Living'],
            [2, '2026-09-01', 'Outflow', 'nan', '', '', 'Living'],
            [3, 'wrong date', 'Income', 30, '', '', 'Split'],
            [None, '2026-09-01', 'Outflow', 20, '', '', 'Living'],
            [5, '2026-09-01', 'Outflow', 'inf', '', '', 'Living'],
        ])
        before = self.path.read_bytes()
        transactions = storage.load_txns()
        self.assertEqual(len(transactions), 1)
        self.assertEqual(transactions[0].amount, 15)
        self.assertEqual(len(storage.load_warnings), 5)
        self.assertIn('absolute value', storage.load_warnings[0])
        self.assertIn('Row 5', storage.load_warnings[3])
        self.assertEqual(storage.next_id(), 6, 'Invalid records must still reserve their existing IDs.')
        self.assertEqual(self.path.read_bytes(), before)

    def test_missing_or_duplicate_required_headers_raise_without_modifying_file(self):
        invalid_headers = [
            ['TxnID', 'TimestampISO', 'Type', 'Bucket'],
            ['TxnID', 'TimestampISO', 'Type', 'Amount'],
            ['TxnID', 'TimestampISO', 'Type', 'Amount', 'Amount', 'Bucket'],
        ]
        for headers in invalid_headers:
            with self.subTest(headers=headers):
                storage = self.workbook(headers=headers)
                before = self.path.read_bytes()
                with self.assertRaisesRegex(ValueError, 'missing required columns|duplicate columns'):
                    storage.load_txns()
                self.assertEqual(self.path.read_bytes(), before)

    def test_missing_sheet_and_corrupt_workbook_raise_clear_errors(self):
        storage = self.workbook(sheet='Wrong sheet')
        with self.assertRaisesRegex(ValueError, 'missing the Transactions'):
            storage.load_txns()
        self.path.write_bytes(b'not a workbook')
        with self.assertRaisesRegex(ValueError, 'Cannot read ledger'):
            storage.load_txns()

    def test_all_invalid_rows_raise_instead_of_showing_empty_statistics(self):
        storage = self.workbook(rows=[[1, 'invalid', 'Outflow', 5, '', '', 'Living']])
        with self.assertRaisesRegex(ValueError, 'All transactions in Transactions are invalid'):
            storage.load_txns()
        self.assertEqual(len(storage.load_warnings), 1)

    def test_corrupt_settings_raise_instead_of_silently_using_defaults(self):
        for settings in [
            [['Key'], ['living']],
            [['Key', 'Value'], ['living', 'bad']],
            [['Key', 'Value'], ['living', 0.5], ['living', 0.3]],
            [['Key', 'Value'], ['living', 'nan']],
        ]:
            with self.subTest(settings=settings):
                storage = self.workbook(settings=settings)
                before = self.path.read_bytes()
                with self.assertRaises(ValueError):
                    storage.load_policy()
                self.assertEqual(self.path.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
