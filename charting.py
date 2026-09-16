"""Finance charts shared by the Tk interface and headless PNG export.

This module deliberately does not import pyplot or select a GUI backend. The
caller owns the returned Figure and can attach FigureCanvasTkAgg or Agg to it.
"""

from functools import lru_cache
from math import ceil, isfinite
from textwrap import fill

import matplotlib as mpl
from matplotlib import font_manager
from matplotlib.figure import Figure
from matplotlib.text import Text
from matplotlib.ticker import FuncFormatter, MaxNLocator

from chart_options import BUCKET_LABELS, CHART_TYPES

INCOME_COLOR = "#198579"
OUTFLOW_COLOR = "#D36B57"
TEXT_COLOR = "#24344B"
MUTED_COLOR = "#69778B"
BUCKET_COLORS = {
    "Living": "#518AB8",
    "Invest": "#198579",
    "Self-Inv": "#A687BE",
    "Saving": "#DBAA54",
    "Unclassified": "#8793A4",
}


@lru_cache(maxsize=1)
def _font_family():
    available = {font.name for font in font_manager.fontManager.ttflist}
    for name in ("Segoe UI", "DejaVu Sans", "Arial"):
        if name in available:
            return name
    return "DejaVu Sans"


def _number(value):
    """Keep malformed external records from producing invalid axes or pies."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return number if isfinite(number) else 0.0


def _money(value, _position=None):
    sign = "-" if value < 0 else ""
    amount = abs(value)
    if amount >= 1_000_000:
        return f"{sign}${amount / 1_000_000:,.1f}m"
    if amount >= 10_000:
        return f"{sign}${amount / 1_000:,.1f}k"
    if 0 < amount < 10:
        return f"{sign}${amount:,.2f}"
    return f"{sign}${amount:,.0f}"


def _exact_money(value):
    sign = "-" if value < 0 else ""
    return f"{sign}${abs(value):,.2f}"


def _style_axis(ax, horizontal=False):
    ax.set_facecolor("white")
    ax.set_axisbelow(True)
    ax.grid(axis="x" if horizontal else "y", color="#E5EBF1", linewidth=0.8)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#DBE2EB")
    ax.tick_params(axis="both", length=0, colors=MUTED_COLOR, pad=9)
    value_axis = ax.xaxis if horizontal else ax.yaxis
    value_axis.set_major_formatter(FuncFormatter(_money))
    value_axis.set_major_locator(MaxNLocator(nbins=6, min_n_ticks=3))
    if horizontal:
        ax.set_xlabel("Total outflow ($)", color=MUTED_COLOR, labelpad=10)
    else:
        ax.set_ylabel("Amount ($)", color=MUTED_COLOR, labelpad=10)


def _empty(ax, message):
    ax.set_axis_off()
    ax.text(0.5, 0.54, "No data to display", transform=ax.transAxes,
            ha="center", va="center", color=TEXT_COLOR, fontsize=14, fontweight="bold")
    ax.text(0.5, 0.42, fill(message, width=78), transform=ax.transAxes,
            ha="center", va="center", color=MUTED_COLOR, fontsize=10)


def _month_ticks(ax, series):
    count = len(series)
    step = max(1, ceil(count / 8))
    indexes = list(range(0, count, step))
    if count and indexes[-1] != count - 1:
        indexes.append(count - 1)
    labels = [str(series[index]["month"]) for index in indexes]
    ax.set_xticks(indexes, labels, rotation=30 if count > 8 else 0,
                  ha="right" if count > 8 else "center")
    ax.set_xlim(-0.65, max(0.65, count - 0.35))


def _bar_labels(ax, bars, values):
    ax.bar_label(bars, labels=[_money(value) if value else "" for value in values],
                 padding=4, fontsize=8, color=TEXT_COLOR)


def _flow_chart(ax, chart_type, series):
    incomes = [_number(row.get("income")) for row in series]
    outflows = [_number(row.get("outflow")) for row in series]
    if not series or not any(incomes + outflows):
        _empty(ax, "No income or outflow in this period. Adjust the date range or add a transaction.")
        return
    _style_axis(ax)
    positions = list(range(len(series)))
    if chart_type == "Grouped bars":
        first = ax.bar([x - 0.19 for x in positions], incomes, width=0.34,
                       color=INCOME_COLOR, label="Income (incl. interest)", zorder=3)
        second = ax.bar([x + 0.19 for x in positions], outflows, width=0.34,
                        color=OUTFLOW_COLOR, label="Total outflow", zorder=3)
        if len(series) <= 6:
            _bar_labels(ax, first, incomes)
            _bar_labels(ax, second, outflows)
    else:
        ax.plot(positions, incomes, color=INCOME_COLOR, label="Income (incl. interest)", marker="o",
                markersize=4, linewidth=2.2)
        ax.plot(positions, outflows, color=OUTFLOW_COLOR, label="Total outflow", marker="o",
                markersize=4, linewidth=2.2)
    ax.set_ylim(bottom=0, top=max(incomes + outflows) * 1.22)
    _month_ticks(ax, series)
    ax.legend(loc="upper left", ncols=2, frameon=False, labelcolor=TEXT_COLOR)


def _net_chart(ax, chart_type, series):
    values = [_number(row.get("net")) for row in series]
    has_activity = any(_number(row.get("income")) or _number(row.get("outflow")) for row in series)
    if not series or (not any(values) and not has_activity):
        _empty(ax, "No transactions in this period. Adjust the date range or add a transaction.")
        return
    _style_axis(ax)
    positions = list(range(len(series)))
    ax.axhline(0, color="#8793A4", linewidth=1.1)
    if chart_type == "Bars":
        positive = [max(0, value) for value in values]
        negative = [min(0, value) for value in values]
        positive_bars = ax.bar(positions, positive, width=0.52, color=INCOME_COLOR, label="Net inflow", zorder=3)
        negative_bars = ax.bar(positions, negative, width=0.52, color=OUTFLOW_COLOR, label="Net outflow", zorder=3)
        if len(series) <= 12:
            _bar_labels(ax, positive_bars, positive)
            _bar_labels(ax, negative_bars, negative)
    else:
        ax.plot(positions, values, color="#518AB8", linewidth=2.1, zorder=3, label="Net cash flow")
        ax.scatter(positions, values, c=[INCOME_COLOR if value >= 0 else OUTFLOW_COLOR for value in values],
                   s=30, zorder=4)
        ax.fill_between(positions, values, 0, where=[value >= 0 for value in values],
                        color=INCOME_COLOR, alpha=0.10, interpolate=True)
        ax.fill_between(positions, values, 0, where=[value <= 0 for value in values],
                        color=OUTFLOW_COLOR, alpha=0.12, interpolate=True)
    low, high = min(values + [0]), max(values + [0])
    padding = max(high - low, 1) * 0.24
    ax.set_ylim(low - padding, high + padding)
    _month_ticks(ax, series)
    ax.legend(loc="upper left", ncols=2, frameon=False, labelcolor=TEXT_COLOR)


def _outflow_chart(fig, ax, chart_type, groups, *, by_bucket=False):
    rows = sorted((row for row in groups if _number(row.get("spent")) > 0),
                  key=lambda row: _number(row.get("spent")), reverse=True)
    if not rows:
        _empty(ax, "No outflow in this period. If income is recorded, try Income vs outflow.")
        return
    labels = ([BUCKET_LABELS.get(row.get("bucket"), "Unclassified") for row in rows]
              if by_bucket else [str(row.get("category") or "Uncategorized") for row in rows])
    values = [_number(row["spent"]) for row in rows]
    palette = mpl.colormaps["tab20"]
    color_order = list(range(0, 20, 2)) + list(range(1, 20, 2))
    colors = ([BUCKET_COLORS.get(row.get("bucket"), BUCKET_COLORS["Unclassified"]) for row in rows]
              if by_bucket else [palette(color_order[index % 20]) for index in range(len(rows))])
    total = sum(values)
    if chart_type == "Horizontal bars":
        wrapped_labels = [fill(label, width=26) for label in labels]
        label_lines = max(label.count("\n") + 1 for label in wrapped_labels)
        fig.set_size_inches(10.0, max(4.8, (len(rows) * (0.20 * label_lines + 0.16) + 1) / 0.58))
        fig.subplots_adjust(left=0.28, right=0.96)
        _style_axis(ax, horizontal=True)
        positions = list(range(len(rows)))
        bars = ax.barh(positions, values, color=colors, height=0.58, zorder=3)
        ax.set_yticks(positions, wrapped_labels)
        ax.tick_params(axis="y", labelsize=9)
        ax.invert_yaxis()
        ax.bar_label(bars, labels=[f"{_exact_money(value)}  ({value / total:.1%})" for value in values],
                     padding=7, fontsize=9, color=TEXT_COLOR)
        ax.set_xlim(0, max(values) * 1.60)
        return
    # Keep labels outside the pie, with a second column for larger category sets.
    columns = 2 if len(rows) > 8 else 1
    wrapped_labels = [fill(label, width=23 if columns == 2 else 29) for label in labels]
    label_lines = max(label.count("\n") + 1 for label in wrapped_labels)
    legend_rows = ceil(len(rows) / columns)
    legend_height = legend_rows * (label_lines + 1) * 0.16 + max(0, legend_rows - 1) * 0.09
    fig.set_size_inches(11.8 if columns == 2 else 8.4, max(4.8, (legend_height + 0.3) / 0.64))
    fig.subplots_adjust(left=0.04, right=0.43 if columns == 2 else 0.56, bottom=0.15, top=0.79)
    wedgeprops = {"edgecolor": "white", "linewidth": 2}
    if chart_type == "Doughnut":
        wedgeprops["width"] = 0.34
    wedges, _, autotexts = ax.pie(
        values, colors=colors, startangle=90, counterclock=False,
        wedgeprops=wedgeprops, autopct=lambda pct: f"{pct:.0f}%" if pct >= 5 else "",
        pctdistance=0.82 if chart_type == "Doughnut" else 0.65,
        textprops={"color": "white", "fontsize": 10, "fontweight": "bold"},
    )
    for label in autotexts:
        label.set_color("white")
    ax.set_aspect("equal")
    if chart_type == "Doughnut":
        ax.text(0, 0.12, "Total outflow", ha="center", va="center", color=MUTED_COLOR, fontsize=11)
        ax.text(0, -0.12, _exact_money(total), ha="center", va="center",
                color=TEXT_COLOR, fontweight="bold", fontsize=13 if total < 1_000_000 else 10)
    ax.legend(wedges, [f"{label}\n{_exact_money(value)}  ({value / total:.1%})"
                       for label, value in zip(wrapped_labels, values)],
              loc="center left", bbox_to_anchor=(0.45 if columns == 2 else 0.58, 0.47),
              bbox_transform=fig.transFigure, frameon=False, ncols=columns,
              columnspacing=1.7, labelspacing=0.7, fontsize=9,
              labelcolor=TEXT_COLOR, handlelength=1)


def _allocation_chart(ax, buckets):
    rows = [row for row in buckets if row.get("bucket") in BUCKET_LABELS]
    allocations = [_number(row.get("allocated")) for row in rows]
    used_saved = [_number(row.get("used_saved", row.get("spent", 0))) for row in rows]
    if not rows or not any(allocations + used_saved):
        _empty(ax, "No allocations or usage in this period. Adjust the date range or add a transaction.")
        return
    _style_axis(ax)
    positions = list(range(len(rows)))
    first = ax.bar([x - 0.19 for x in positions], allocations, width=0.34,
                   color=INCOME_COLOR, label="Allocated", zorder=3)
    second = ax.bar([x + 0.19 for x in positions], used_saved, width=0.34,
                    color=OUTFLOW_COLOR, label="Used/Saved", zorder=3)
    _bar_labels(ax, first, allocations)
    _bar_labels(ax, second, used_saved)
    ax.set_xticks(positions, [BUCKET_LABELS[row["bucket"]] for row in rows])
    ax.set_ylim(bottom=0, top=max(allocations + used_saved) * 1.24)
    ax.legend(loc="upper left", ncols=2, frameon=False, labelcolor=TEXT_COLOR)


def create_figure(topic, chart_type, summary, series, period_label):
    """Build a chart from already-filtered analytics data.

    ``summary`` contains a ``buckets`` list with
    bucket/allocated/interest/spent/used_saved/remaining
    and a ``categories`` list with category/spent/count;
    ``series`` contains month/income/outflow/net rows in chronological order.
    Interest is income and increases allocated and used_saved equally; spent
    remains actual outflow and does not include received interest.
    Unknown topic/type combinations raise ValueError instead of showing an
    unrelated chart. Export with ``figure.savefig(path, dpi=160)``.
    """
    if topic not in CHART_TYPES:
        raise ValueError(f"Unknown chart topic: {topic}")
    if chart_type not in CHART_TYPES[topic]:
        raise ValueError(f"{topic} does not support chart type: {chart_type}")
    family = _font_family()
    style = {
        "font.family": family,
        "font.size": 10,
        "axes.unicode_minus": False,
        "text.color": TEXT_COLOR,
        "axes.labelcolor": MUTED_COLOR,
    }
    with mpl.rc_context(style):
        fig = Figure(figsize=(8.4, 4.8), dpi=100, facecolor="#F8FAFC")
        ax = fig.add_subplot(111)
        fig.subplots_adjust(left=0.12, right=0.96, bottom=0.20, top=0.78)
        title = {
            "Income vs outflow": "Monthly income and total outflow",
            "Net cash flow": "Monthly net cash flow",
            "Outflow by category": "Outflow by category",
            "Outflow by budget bucket": "Outflow by budget bucket",
            "Allocation vs usage": "Budget bucket allocation and usage",
        }[topic]
        fig.text(0.08, 0.94, title, fontsize=16, fontweight="bold", color=TEXT_COLOR)
        fig.text(0.08, 0.88, str(period_label), fontsize=10, color=MUTED_COLOR)
        note = {
            "Income vs outflow": "Income includes received interest. Total outflow includes spending, investments and savings transfers.",
            "Net cash flow": "Net cash flow = income (including received interest) - total outflow. Positive values show net inflow; negative values show net outflow.",
            "Outflow by category": "Shares use actual outflow in the selected period. Investments are included in total outflow.",
            "Outflow by budget bucket": "Budget buckets group actual outflow by its source of funds. Investments are included in total outflow.",
            "Allocation vs usage": "Automatic non-interest income uses current percentages; targeted income stays in its specified budget bucket. Interest is allocated and saved; Available stays unchanged. Used/Saved includes spending, investments and savings transfers.",
        }[topic]
        fig.text(0.08, 0.045, fill(note, width=105), fontsize=8.5, color=MUTED_COLOR)
        rows = list(series or [])
        buckets = list((summary or {}).get("buckets", []))
        if topic == "Income vs outflow":
            _flow_chart(ax, chart_type, rows)
        elif topic == "Net cash flow":
            _net_chart(ax, chart_type, rows)
        elif topic == "Outflow by category":
            _outflow_chart(fig, ax, chart_type, list((summary or {}).get("categories", [])))
        elif topic == "Outflow by budget bucket":
            _outflow_chart(fig, ax, chart_type, buckets, by_bucket=True)
        else:
            _allocation_chart(ax, buckets)
        # Preserve the selected font when a GUI or savefig draws outside rc_context.
        for artist in fig.findobj(Text):
            artist.set_fontfamily(family)
        return fig
