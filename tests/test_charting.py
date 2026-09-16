"""Headless chart checks; synthetic data only, no Tk window or workbook."""

from io import BytesIO
import unittest

from matplotlib.backends.backend_agg import FigureCanvasAgg

from charting import CHART_TYPES, INCOME_COLOR, OUTFLOW_COLOR, create_figure


class ChartTests(unittest.TestCase):
    def setUp(self):
        self.summary = {
            "income": 1025, "interest": 25, "allocatable_income": 1000, "outflow": 700, "net": 325,
            "buckets": [
                {"bucket": "Living", "allocated": 400, "spent": 450, "used_saved": 450, "remaining": -50},
                {"bucket": "Invest", "allocated": 400, "spent": 250, "used_saved": 250, "remaining": 150},
                {"bucket": "Self-Inv", "allocated": 150, "spent": 0, "used_saved": 0, "remaining": 150},
                {"bucket": "Saving", "allocated": 75, "interest": 25, "spent": 0, "used_saved": 25, "remaining": 50},
            ],
            "categories": [
                {"category": "Groceries", "spent": 300, "count": 1},
                {"category": "Dining Out", "spent": 150, "count": 1},
                {"category": "Investments", "spent": 250, "count": 1},
                {"category": "Travel", "spent": 0, "count": 0},
            ],
        }
        self.series = [
            {"month": "2026-01", "income": 800, "outflow": 1200, "net": -400},
            {"month": "2026-02", "income": 0, "outflow": 0, "net": 0},
            {"month": "2026-03", "income": 1025, "outflow": 700, "net": 325},
        ]

    def render(self, fig):
        FigureCanvasAgg(fig).draw()
        output = BytesIO()
        fig.savefig(output, format="png", dpi=80)
        self.assertTrue(output.getvalue().startswith(b"\x89PNG\r\n\x1a\n"))

    def test_all_chart_types_render_and_export(self):
        for topic, types in CHART_TYPES.items():
            for chart_type in types:
                with self.subTest(topic=topic, chart_type=chart_type):
                    fig = create_figure(topic, chart_type, self.summary, self.series, "2026-01 to 2026-03")
                    self.render(fig)

    def test_empty_and_zero_ranges(self):
        for summary, series in (({}, []), ({"buckets": [{"bucket": "Living", "spent": 0}]},
                                              [{"month": "2026-02", "income": 0, "outflow": 0, "net": 0}])):
            for topic, types in CHART_TYPES.items():
                for chart_type in types:
                    with self.subTest(topic=topic, chart_type=chart_type):
                        fig = create_figure(topic, chart_type, summary, series, "2026-02")
                        self.assertIn("No data to display", [text.get_text() for text in fig.axes[0].texts])
                        self.render(fig)

    def test_net_bars_retain_negative_values_and_sign_colors(self):
        from matplotlib.colors import to_hex

        fig = create_figure("Net cash flow", "Bars", self.summary, self.series, "Last 3 months")
        bars = [bar for bar in fig.axes[0].patches if bar.get_height()]
        self.assertEqual(sorted(bar.get_height() for bar in bars), [-400, 325])
        for bar in bars:
            expected = INCOME_COLOR if bar.get_height() > 0 else OUTFLOW_COLOR
            self.assertEqual(to_hex(bar.get_facecolor()).lower(), expected.lower())

    def test_balanced_cash_flow_still_has_a_chart(self):
        series = [{"month": "2026-01", "income": 100, "outflow": 100, "net": 0}]
        fig = create_figure("Net cash flow", "Line", self.summary, series, "2026-01")
        self.assertTrue(fig.axes[0].axison)
        self.render(fig)

    def test_category_charts_exclude_zero_spending(self):
        fig = create_figure("Outflow by category", "Doughnut", self.summary, self.series, "2026-03")
        self.assertEqual(len(fig.axes[0].patches), 3)
        legend = [text.get_text() for text in fig.axes[0].get_legend().texts]
        self.assertTrue(any("Groceries" in item for item in legend))
        self.assertFalse(any("Travel" in item for item in legend))

    def test_categories_in_one_budget_bucket_remain_separate(self):
        # Groceries and Dining Out are two entries paid from the Living bucket.
        summary = {
            "buckets": [{"bucket": "Living", "spent": 450}],
            "categories": [
                {"category": "Groceries", "spent": 300, "count": 1},
                {"category": "Dining Out", "spent": 150, "count": 1},
            ],
        }
        category = create_figure("Outflow by category", "Horizontal bars", summary, [], "All")
        bucket = create_figure("Outflow by budget bucket", "Horizontal bars", summary, [], "All")
        self.assertEqual([tick.get_text() for tick in category.axes[0].get_yticklabels()],
                         ["Groceries", "Dining Out"])
        self.assertEqual([bar.get_width() for bar in category.axes[0].patches], [300, 150])
        self.assertEqual([tick.get_text() for tick in bucket.axes[0].get_yticklabels()], ["Living"])
        self.assertEqual([bar.get_width() for bar in bucket.axes[0].patches], [450])
        self.render(category)
        self.render(bucket)

    def test_category_chart_never_substitutes_budget_bucket_totals(self):
        for categories in (None, []):
            summary = {"buckets": [{"bucket": "Living", "spent": 450}]}
            if categories is not None:
                summary["categories"] = categories
            for chart_type in CHART_TYPES["Outflow by category"]:
                with self.subTest(categories=categories, chart_type=chart_type):
                    fig = create_figure("Outflow by category", chart_type, summary, [], "All")
                    self.assertIn("No data to display", [text.get_text() for text in fig.axes[0].texts])
                    self.assertEqual(len(fig.axes[0].patches), 0)

    def test_budget_bucket_chart_retains_bucket_names_and_totals(self):
        fig = create_figure("Outflow by budget bucket", "Pie", self.summary, [], "All")
        self.assertEqual(len(fig.axes[0].patches), 2)
        legend = [text.get_text() for text in fig.axes[0].get_legend().texts]
        self.assertIn("Living\n$450.00  (64.3%)", legend)
        self.assertIn("Investments\n$250.00  (35.7%)", legend)

    def test_fifteen_long_category_labels_fit_inside_export(self):
        summary = {"categories": [
            {"category": f"Category {index + 1}: household supplies and personal expenses", "spent": 100 + index,
             "count": 1} for index in range(15)
        ]}
        for chart_type in CHART_TYPES["Outflow by category"]:
            with self.subTest(chart_type=chart_type):
                fig = create_figure("Outflow by category", chart_type, summary, [], "All recorded transactions")
                canvas = FigureCanvasAgg(fig)
                canvas.draw()
                renderer = canvas.get_renderer()
                legend = fig.axes[0].get_legend()
                labels = [legend] if legend else fig.axes[0].get_yticklabels()
                for label in labels:
                    bounds = label.get_window_extent(renderer)
                    self.assertGreaterEqual(bounds.x0, 0)
                    self.assertGreaterEqual(bounds.y0, fig.bbox.height * 0.10)
                    self.assertLessEqual(bounds.x1, fig.bbox.width)
                    self.assertLessEqual(bounds.y1, fig.bbox.height * 0.84)
                self.render(fig)

    def test_long_month_range_uses_sparse_ticks(self):
        series = [{"month": f"{2020 + index // 12}-{index % 12 + 1:02d}",
                   "income": 100, "outflow": 50, "net": 50} for index in range(60)]
        fig = create_figure("Income vs outflow", "Line", self.summary, series, "2020 to 2024")
        self.assertLessEqual(len(fig.axes[0].get_xticks()), 9)
        self.render(fig)

    def test_allocation_note_describes_current_policy(self):
        fig = create_figure("Allocation vs usage", "Grouped bars", self.summary, [], "2026-03")
        text = " ".join(" ".join(item.get_text().split()) for item in fig.texts)
        self.assertIn("current percentages", text)
        self.assertIn("Interest is allocated and saved", text)
        self.assertIn("Available stays unchanged", text)
        self.assertIn("Budget bucket allocation", text)
        self.assertIn("specified budget bucket", text)
        self.assertIn("savings transfers", text)

    def test_allocation_includes_interest_as_allocated_and_saved(self):
        fig = create_figure("Allocation vs usage", "Grouped bars", self.summary, [], "All")
        containers = {bars.get_label(): bars for bars in fig.axes[0].containers}
        self.assertEqual(set(containers), {"Allocated", "Used/Saved"})
        self.assertEqual([bar.get_height() for bar in containers["Allocated"]], [400, 400, 150, 75])
        self.assertEqual([bar.get_height() for bar in containers["Used/Saved"]], [450, 250, 0, 25])

    def test_interest_only_bucket_has_matching_allocated_and_saved_bars(self):
        summary = {
            "income": 75, "interest": 75, "allocatable_income": 0, "outflow": 0, "net": 75,
            "buckets": [{"bucket": "Saving", "allocated": 75, "interest": 75, "spent": 0,
                         "used_saved": 75, "remaining": 0}],
        }
        fig = create_figure("Allocation vs usage", "Grouped bars", summary, [], "All")
        self.assertTrue(fig.axes[0].axison)
        containers = {bars.get_label(): bars for bars in fig.axes[0].containers}
        self.assertEqual([bar.get_height() for bar in containers["Allocated"]], [75])
        self.assertEqual([bar.get_height() for bar in containers["Used/Saved"]], [75])
        self.render(fig)

    def test_interest_saved_is_not_counted_as_outflow(self):
        summary = {
            "buckets": [{"bucket": "Saving", "allocated": 75, "interest": 75, "spent": 0,
                         "used_saved": 75, "remaining": 0}],
            "categories": [{"category": "Interest", "spent": 0, "count": 1}],
        }
        for topic in ("Outflow by category", "Outflow by budget bucket"):
            for chart_type in CHART_TYPES[topic]:
                with self.subTest(topic=topic, chart_type=chart_type):
                    fig = create_figure(topic, chart_type, summary, [], "All")
                    self.assertIn("No data to display", [text.get_text() for text in fig.axes[0].texts])
                    self.assertEqual(len(fig.axes[0].patches), 0)

    def test_allocation_supports_older_summaries_without_used_saved(self):
        summary = {"buckets": [{"bucket": "Living", "allocated": 400, "spent": 150}]}
        fig = create_figure("Allocation vs usage", "Grouped bars", summary, [], "All")
        containers = {bars.get_label(): bars for bars in fig.axes[0].containers}
        self.assertEqual([bar.get_height() for bar in containers["Used/Saved"]], [150])

    def test_income_charts_identify_interest_as_income(self):
        series = [{"month": "2026-03", "income": 75, "interest": 75, "outflow": 0, "net": 75}]
        for chart_type in CHART_TYPES["Income vs outflow"]:
            with self.subTest(chart_type=chart_type):
                fig = create_figure("Income vs outflow", chart_type, {}, series, "2026-03")
                self.assertIn("Income (incl. interest)", [text.get_text() for text in fig.axes[0].get_legend().texts])
                self.assertTrue(any("Income includes received interest" in text.get_text() for text in fig.texts))
                if chart_type == "Grouped bars":
                    self.assertEqual(fig.axes[0].containers[0][0].get_height(), 75)
                    self.assertEqual(fig.axes[0].containers[1][0].get_height(), 0)
                else:
                    self.assertEqual(list(fig.axes[0].lines[0].get_ydata()), [75])
                    self.assertEqual(list(fig.axes[0].lines[1].get_ydata()), [0])

    def test_saved_interest_remains_net_cash_inflow(self):
        series = [{"month": "2026-03", "income": 75, "interest": 75, "outflow": 0, "net": 75}]
        fig = create_figure("Net cash flow", "Bars", {}, series, "2026-03")
        self.assertEqual(fig.axes[0].containers[0][0].get_height(), 75)
        self.assertEqual(fig.axes[0].containers[1][0].get_height(), 0)

    def test_interest_labels_fit_default_chart_size(self):
        for topic in ("Allocation vs usage", "Income vs outflow", "Net cash flow"):
            with self.subTest(topic=topic):
                fig = create_figure(topic, CHART_TYPES[topic][0], self.summary, self.series, "All recorded transactions")
                canvas = FigureCanvasAgg(fig)
                canvas.draw()
                self.assertEqual(tuple(fig.bbox.size), (840, 480))
                renderer = canvas.get_renderer()
                labels = [*fig.texts, fig.axes[0].get_legend(), *fig.axes[0].get_xticklabels()]
                for label in labels:
                    bounds = label.get_window_extent(renderer)
                    self.assertGreaterEqual(bounds.x0, 0)
                    self.assertGreaterEqual(bounds.y0, 0)
                    self.assertLessEqual(bounds.x1, fig.bbox.width)
                    self.assertLessEqual(bounds.y1, fig.bbox.height)

    def test_rejects_unknown_topic_and_incompatible_chart_type(self):
        for topic, chart_type in (("unknown", "Line"), ("Net cash flow", "Pie")):
            with self.assertRaises(ValueError):
                create_figure(topic, chart_type, {}, [], "")


if __name__ == "__main__":
    unittest.main()
