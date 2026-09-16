import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from openpyxl import Workbook, load_workbook

from ledger import Bucket, ExcelStorage, Ledger, TxnType


class LedgerLoadingTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path('.artifacts') / f'ledger_loading_{uuid4().hex}'
        self.directory.mkdir(parents=True)
        self.path = self.directory / 'test_ledger.xlsx'
        self.addCleanup(self.directory.rmdir)
        self.addCleanup(self.path.unlink, missing_ok=True)

    def workbook(self, headers=None, rows=(), settings=None):
        wb = Workbook()
        try:
            ws = wb.active
            ws.title = 'Transactions'
            ws.append(headers or ['TxnID', 'TimestampISO', 'Type', 'Amount', 'Source', 'Bucket'])
            for row in rows:
                ws.append(row)
            ws = wb.create_sheet('Settings')
            ws.append(['Key', 'Value'])
            for row in settings or [('living', 0.4), ('invest', 0.3), ('self_improve', 0.2), ('saving', 0.1)]:
                ws.append(row)
            wb.save(self.path)
        finally:
            wb.close()
        return ExcelStorage(self.path)

    def test_current_ledger_opens_once_without_rewriting_file(self):
        storage = self.workbook(rows=[
            [1, '2026-09-01', 'Income', 100, 'Work', 'Split'],
            [2, '2026-09-02', 'Outflow', -12, 'Food', 'Living'],
        ])
        before = self.path.read_bytes()
        with patch.object(storage, '_open_workbook', wraps=storage._open_workbook) as opened:
            ledger = Ledger(storage)
        opened.assert_called_once_with()
        self.assertEqual(ledger.policy.ratios[Bucket.LIVING], 0.4)
        self.assertEqual([txn.amount for txn in ledger.transactions], [100, 12])
        self.assertEqual(len(storage.load_warnings), 1)
        self.assertEqual(self.path.read_bytes(), before)

    def test_reload_sees_external_changes_to_transactions_and_policy(self):
        storage = self.workbook(rows=[[1, '2026-09-01', 'Outflow', -10, 'Food', 'Living']])
        ledger = Ledger(storage)
        self.assertTrue(storage.load_warnings)
        wb = load_workbook(self.path)
        try:
            wb['Transactions']['D2'] = 20
            wb['Transactions'].append([2, '2026-09-02', 'Income', 100, 'Work', 'Split'])
            wb['Settings']['B2'] = 0.1
            wb['Settings']['B3'] = 0.6
            wb.save(self.path)
        finally:
            wb.close()
        with patch.object(storage, '_open_workbook', wraps=storage._open_workbook) as opened:
            ledger.reload()
        opened.assert_called_once_with()
        self.assertEqual([txn.amount for txn in ledger.transactions], [20, 100])
        self.assertAlmostEqual(ledger.policy.ratios[Bucket.LIVING], 0.1)
        self.assertAlmostEqual(ledger.policy.ratios[Bucket.INVEST], 0.6)
        self.assertEqual(storage.load_warnings, [])

    def test_legacy_ledger_migrates_and_loads_in_one_open(self):
        headers = ['Note', 'ExpenseKind', 'Amount', 'TxnID', 'Method', 'Type', 'TimestampISO', 'Source']
        storage = self.workbook(headers=headers, rows=[
            ['Food', 'Necessary', 10, 1, 'cash', 'Expense', '2026-08-01', 'Groceries'],
            ['Course', 'Optional', 20, 2, 'bank', 'Expense', '2026-08-02', 'Class'],
            ['Salary', None, 100, 3, 'bank', 'Income', '2026-08-03', 'Work'],
        ])
        with patch.object(storage, '_open_workbook', wraps=storage._open_workbook) as opened:
            ledger = Ledger(storage)
        opened.assert_called_once_with()
        self.assertEqual([txn.bucket for txn in ledger.transactions], ['Living', 'Self-Inv', None])
        self.assertEqual([txn.txn_type for txn in ledger.transactions], [TxnType.OUTFLOW, TxnType.OUTFLOW, TxnType.INCOME])
        self.assertEqual([txn.note for txn in ledger.transactions], ['Food', 'Course', 'Salary'])
        wb = load_workbook(self.path)
        try:
            self.assertEqual([cell.value for cell in wb['Transactions'][1]], headers + ['Bucket'])
            self.assertEqual(wb['Transactions']['E2'].value, 'cash')
        finally:
            wb.close()
        before = self.path.read_bytes()
        ledger.reload()
        self.assertEqual(self.path.read_bytes(), before)

    def test_workbook_is_closed_after_success_or_validation_error(self):
        cases = [
            ({}, None),
            ({'headers': ['TxnID', 'TimestampISO', 'Type', 'Amount']}, 'missing required columns'),
            ({'settings': [('living', 'bad')]}, 'invalid allocation ratio'),
            ({'rows': [[1, 'invalid', 'Outflow', 10, 'Food', 'Living']]}, 'All transactions'),
        ]
        for arguments, error in cases:
            with self.subTest(error=error):
                storage = self.workbook(**arguments)
                wb = load_workbook(self.path)
                with patch.object(storage, '_open_workbook', return_value=wb), patch.object(wb, 'close', wraps=wb.close) as closed:
                    if error:
                        with self.assertRaisesRegex(ValueError, error):
                            Ledger(storage)
                    else:
                        Ledger(storage)
                closed.assert_called_once_with()

    def test_failed_reload_keeps_previous_policy_and_transactions(self):
        storage = self.workbook(rows=[[1, '2026-09-01', 'Income', 100, 'Work', 'Split']])
        ledger = Ledger(storage)
        old_policy, old_transactions = ledger.policy, ledger.transactions
        self.workbook(rows=[[1, 'invalid', 'Income', 100, 'Work', 'Split']], settings=[('living', 1)])
        with self.assertRaisesRegex(ValueError, 'All transactions'):
            ledger.reload()
        self.assertIs(ledger.policy, old_policy)
        self.assertIs(ledger.transactions, old_transactions)
        self.assertEqual(len(storage.load_warnings), 1)


if __name__ == '__main__':
    unittest.main()
