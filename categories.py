"""Transaction purposes, separate from the budget buckets that fund them."""

OUTFLOW_CATEGORIES = (
    'Housing',
    'Groceries',
    'Dining Out',
    'Transport',
    'Bills & Utilities',
    'Shopping',
    'Entertainment',
    'Health & Fitness',
    'Education',
    'Travel',
    'Gifts & Donations',
    'Investment purchase',
    'Savings transfer',
    'Other',
    'Uncategorized',
)

INTEREST_CATEGORY = 'Interest income'

INCOME_CATEGORIES = (
    'Salary',
    'Freelance',
    'Scholarship',
    'Government',
    INTEREST_CATEGORY,
    'Dividends',
    'Other income',
    'Uncategorized',
)

CATEGORIES = tuple(dict.fromkeys(OUTFLOW_CATEGORIES + INCOME_CATEGORIES))

CATEGORY_BUCKET_DEFAULTS = {
    name: 'Living'
    for name in OUTFLOW_CATEGORIES
    if name not in {'Other', 'Uncategorized'}
}
CATEGORY_BUCKET_DEFAULTS.update({
    'Education': 'Self-Inv',
    'Investment purchase': 'Invest',
    'Savings transfer': 'Saving',
    INTEREST_CATEGORY: 'Saving',
})

_BUDGET_BUCKETS = ('Living', 'Invest', 'Self-Inv', 'Saving')


def _flow_categories(flow):
    flow = getattr(flow, 'value', flow)
    if flow == 'Income':
        return INCOME_CATEGORIES
    if flow == 'Outflow':
        return OUTFLOW_CATEGORIES
    return ()


def category_buckets(category, flow):
    """Return compatible raw budget buckets for a selectable category and flow."""
    if category not in _flow_categories(flow):
        return ()
    default = CATEGORY_BUCKET_DEFAULTS.get(category)
    return (default,) if default is not None else _BUDGET_BUCKETS


def categories_for_bucket(flow, bucket=None):
    """Keep the flow's category order while filtering by the selected bucket."""
    choices = _flow_categories(flow)
    bucket = getattr(bucket, 'value', bucket)
    if bucket is None:
        return choices
    if bucket not in _BUDGET_BUCKETS:
        return ()
    return tuple(category for category in choices if bucket in category_buckets(category, flow))


def category_name(value):
    """Normalize blanks while retaining historical, unrecognized category names."""
    if value is None:
        return 'Uncategorized'
    return str(value).strip() or 'Uncategorized'


def is_interest_category(value):
    """Recognize explicit interest labels without guessing combined legacy income."""
    return category_name(value).casefold() in ('interest income', 'interest')
