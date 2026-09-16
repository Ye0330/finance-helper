import unittest
from enum import Enum

from categories import (
    CATEGORY_BUCKET_DEFAULTS, INCOME_CATEGORIES, INTEREST_CATEGORY,
    OUTFLOW_CATEGORIES, categories_for_bucket, category_buckets,
)


BUCKETS = ('Living', 'Invest', 'Self-Inv', 'Saving')


class CategoryRelationshipTests(unittest.TestCase):
    def test_mapped_outflow_categories_have_one_matching_bucket(self):
        for category in OUTFLOW_CATEGORIES:
            if category in ('Other', 'Uncategorized'):
                continue
            with self.subTest(category=category):
                self.assertEqual(category_buckets(category, 'Outflow'), (CATEGORY_BUCKET_DEFAULTS[category],))
        self.assertEqual(category_buckets('Education', 'Outflow'), ('Self-Inv',))
        self.assertEqual(category_buckets('Investment purchase', 'Outflow'), ('Invest',))
        self.assertEqual(category_buckets('Savings transfer', 'Outflow'), ('Saving',))
        self.assertEqual(category_buckets('Groceries', 'Outflow'), ('Living',))

    def test_generic_outflow_categories_are_shared_across_every_bucket(self):
        for category in ('Other', 'Uncategorized'):
            self.assertEqual(category_buckets(category, 'Outflow'), BUCKETS)
            for bucket in BUCKETS:
                self.assertIn(category, categories_for_bucket('Outflow', bucket))

    def test_ordinary_income_keeps_bucket_flexibility(self):
        for category in ('Salary', 'Freelance', 'Scholarship', 'Government', 'Dividends', 'Other income', 'Uncategorized'):
            with self.subTest(category=category):
                self.assertEqual(category_buckets(category, 'Income'), BUCKETS)
                for bucket in BUCKETS:
                    self.assertIn(category, categories_for_bucket('Income', bucket))

    def test_interest_income_is_only_compatible_with_savings(self):
        self.assertEqual(category_buckets(INTEREST_CATEGORY, 'Income'), ('Saving',))
        self.assertIn(INTEREST_CATEGORY, categories_for_bucket('Income', 'Saving'))
        for bucket in ('Living', 'Invest', 'Self-Inv'):
            self.assertNotIn(INTEREST_CATEGORY, categories_for_bucket('Income', bucket))
        self.assertEqual(category_buckets(INTEREST_CATEGORY, 'Outflow'), ())

    def test_filters_are_complete_and_preserve_original_choice_order(self):
        for flow, choices in (('Income', INCOME_CATEGORIES), ('Outflow', OUTFLOW_CATEGORIES)):
            all_filtered = set()
            for bucket in BUCKETS:
                with self.subTest(flow=flow, bucket=bucket):
                    filtered = categories_for_bucket(flow, bucket)
                    expected = tuple(category for category in choices if bucket in category_buckets(category, flow))
                    self.assertEqual(filtered, expected)
                    self.assertIsInstance(filtered, tuple)
                    all_filtered.update(filtered)
            self.assertEqual(all_filtered, set(choices))

    def test_unselected_bucket_shows_all_choices_only_for_the_selected_flow(self):
        self.assertEqual(categories_for_bucket('Income'), INCOME_CATEGORIES)
        self.assertEqual(categories_for_bucket('Outflow', None), OUTFLOW_CATEGORIES)
        self.assertEqual(category_buckets('Salary', 'Outflow'), ())
        self.assertEqual(category_buckets('Groceries', 'Income'), ())
        self.assertNotIn('Salary', categories_for_bucket('Outflow', 'Living'))
        self.assertNotIn('Groceries', categories_for_bucket('Income', 'Living'))

    def test_enum_flow_and_bucket_values_are_supported(self):
        class Flow(Enum):
            INCOME = 'Income'
            OUTFLOW = 'Outflow'

        class Bucket(Enum):
            SAVING = 'Saving'
            LIVING = 'Living'

        self.assertEqual(category_buckets(INTEREST_CATEGORY, Flow.INCOME), ('Saving',))
        self.assertEqual(category_buckets('Groceries', Flow.OUTFLOW), ('Living',))
        self.assertEqual(categories_for_bucket(Flow.INCOME, Bucket.SAVING), INCOME_CATEGORIES)
        self.assertEqual(categories_for_bucket(Flow.OUTFLOW, Bucket.LIVING), categories_for_bucket('Outflow', 'Living'))

    def test_unknown_choices_and_legacy_labels_are_not_offered(self):
        for category in (None, '', 'Unknown', 'Interest', 'Interest & Dividends'):
            for flow in ('Income', 'Outflow'):
                with self.subTest(category=category, flow=flow):
                    self.assertEqual(category_buckets(category, flow), ())
        for flow in (None, '', 'Expense', 'Invalid'):
            self.assertEqual(category_buckets('Uncategorized', flow), ())
            self.assertEqual(categories_for_bucket(flow), ())
            self.assertEqual(categories_for_bucket(flow, 'Living'), ())
        for bucket in ('', 'Split', 'Savings', 'Unknown'):
            self.assertEqual(categories_for_bucket('Income', bucket), ())
            self.assertEqual(categories_for_bucket('Outflow', bucket), ())


if __name__ == '__main__':
    unittest.main()
