"""Chart choices and bucket names without importing the plotting library."""

CHART_TYPES = {
    "Income vs outflow": ("Grouped bars", "Line"),
    "Net cash flow": ("Bars", "Line"),
    "Outflow by category": ("Doughnut", "Pie", "Horizontal bars"),
    "Outflow by budget bucket": ("Doughnut", "Pie", "Horizontal bars"),
    "Allocation vs usage": ("Grouped bars",),
}

BUCKET_LABELS = {
    "Living": "Living",
    "Invest": "Investments",
    "Self-Inv": "Self-improvement",
    "Saving": "Savings",
    "Unclassified": "Unclassified",
}
