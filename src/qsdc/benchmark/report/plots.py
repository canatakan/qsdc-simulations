from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from textwrap import fill

import numpy as np
from matplotlib import rc_context
from matplotlib.axes import Axes
from matplotlib.axis import Axis
from matplotlib.figure import Figure
from matplotlib.patches import Patch
from matplotlib.ticker import MaxNLocator, PercentFormatter

from ..benchmark import BenchmarkResult, RunResult
from ..metrics import PER_STATE
from .format import rate_text, series_name

QUANTITIES = (
    ("bit_error_rate", "Bit error rate"),
    ("delivered_fraction", "Delivered"),
    ("block_error_rate", "Block error rate"),
    ("undetected_block_rate", "Undetected blocks"),
    ("goodput", "Goodput (bits / {use})"),
    ("information_per_state", "Information (bits / {use})"),
    ("check_failure_rate", "Failed checks"),
)
WIDTH = 5.6
STYLE = {
    "font.size": 9.5,
    "axes.titlesize": 10.5,
    "axes.labelsize": 9.5,
    "xtick.labelsize": 9,
    "ytick.labelsize": 9,
    "legend.fontsize": 9,
    "axes.spines.top": False,
    "axes.spines.right": False,
}
LABEL_SIZE = 8
LABEL_WIDTH = 16
COLORS = (
    "#2a78d6",
    "#eb6834",
    "#1baf7a",
    "#eda100",
    "#e87ba4",
    "#008300",
    "#6250d6",
    "#e34948",
)


def write_plots(
    result: BenchmarkResult, rows: list[str], directory: Path
) -> dict[str, str]:
    layout = result.benchmark.layout

    plots = {}
    use = result.benchmark.suite.channel_use
    for metric, name in QUANTITIES:
        measured = [
            (row, run)
            for row, run in zip(rows, result.runs)
            if getattr(run.metrics, metric) is not None
        ]
        if not measured:
            continue

        runs = [run for _, run in measured]
        plots[metric] = f"{metric}.png"
        title = name.format(use=use)
        with rc_context(STYLE):
            if layout == "heatmap":
                figure = _heatmap(result, runs, metric, title)
            elif layout == "sweep":
                figure = _sweep(result, runs, metric, title)
            else:
                rows_measured = [row for row, _ in measured]
                figure = _comparison(result, runs, rows_measured, metric, title)

            figure.savefig(
                directory / plots[metric], dpi=200, bbox_inches="tight", pad_inches=0.02
            )

    return plots


@dataclass(frozen=True)
class Bars:
    groups: list[str]
    positions: np.ndarray
    height: float
    baselines: list[int]

    @classmethod
    def arrange(cls, series: list[str], runs: list[RunResult], rows: list[str]) -> Bars:
        baselines = [series.index(run.case.series) for run in runs]

        if set(rows) == {""}:
            groups = [run.case.series for run in runs]
            positions = [float(groups.index(group)) for group in groups]
            return cls(groups, np.array(positions), 0.8, baselines)

        groups = list(dict.fromkeys(rows))
        shown = [name for name in series if any(r.case.series == name for r in runs)]
        height = 0.8 / len(shown)
        positions = [
            groups.index(row) + height * (shown.index(run.case.series) + 0.5) - 0.4
            for row, run in zip(rows, runs)
        ]
        return cls(groups, np.array(positions), height, baselines)


def _comparison(
    result: BenchmarkResult,
    runs: list[RunResult],
    rows: list[str],
    metric: str,
    title: str,
) -> Figure:
    series = _series(result)
    bars = Bars.arrange(series, runs, rows)
    named = set(rows) != {""}
    values = np.array([run.value(metric) for run in runs])
    errors = np.nan_to_num([run.interval(metric) for run in runs])

    labels = [fill(series_name(group), LABEL_WIDTH) for group in bars.groups]
    counts = [rows.count(group) if named else 1 for group in bars.groups]
    units = sum(
        max(1.1 * (label.count("\n") + 1), count + 0.6)
        for label, count in zip(labels, counts)
    )
    figure = Figure(figsize=(WIDTH, max(1.8, 0.17 * units + 0.9)), layout="constrained")
    axis = figure.subplots()
    axis.barh(
        bars.positions,
        values,
        height=bars.height,
        xerr=errors if errors.any() else None,
        color=[_color(index) for index in bars.baselines],
        error_kw={"capsize": 2.5, "elinewidth": 1, "ecolor": "#172033"},
    )

    right = max(0.01, 1.22 * np.nanmax(values + errors))
    if metric not in PER_STATE:
        right = min(right, 1.18)
    for position, value, error in zip(bars.positions, values, errors):
        axis.annotate(
            rate_text(metric, value),
            (value + error, position),
            xytext=(4, 0),
            textcoords="offset points",
            va="center",
            fontsize=LABEL_SIZE,
        )

    axis.set_yticks(range(len(labels)), labels)
    axis.set_ylim(len(labels) - 0.5, -0.5)
    axis.set_xlim(0.0, right)
    _style(axis, title, metric, axis.xaxis)

    shown = list(dict.fromkeys(series[index] for index in bars.baselines))
    if len(shown) > 1 and set(bars.groups) != set(shown):
        figure.legend(
            handles=[
                Patch(color=_color(series.index(name)), label=series_name(name))
                for name in shown
            ],
            loc="outside lower center",
            ncols=len(shown),
            frameon=False,
        )

    return figure


def _sweep(
    result: BenchmarkResult, runs: list[RunResult], metric: str, title: str
) -> Figure:
    series = _series(result)
    figure = Figure(figsize=(WIDTH, 3.5), layout="constrained")
    axis = figure.subplots()

    for name in series:
        points = sorted(
            (*run.case.at, run.value(metric), run.interval(metric))
            for run in runs
            if run.case.series == name
        )
        if not points:
            continue

        x, y, error = (np.array(column) for column in zip(*points))
        error = np.nan_to_num(error)
        color = _color(series.index(name))
        axis.plot(x, y, marker="o", linewidth=1.8, color=color, label=series_name(name))
        axis.fill_between(x, y - error, y + error, color=color, alpha=0.2, linewidth=0)

    axis.set_xlabel(result.benchmark.axes[0])
    axis.set_xticks(sorted({run.case.at[0] for run in runs}))
    axis.set_ylim(0.0, max(0.01, axis.get_ylim()[1]))
    _style(axis, title, metric, axis.yaxis)
    if len(series) > 1:
        axis.legend(frameon=False)

    return figure


def _heatmap(
    result: BenchmarkResult, runs: list[RunResult], metric: str, title: str
) -> Figure:
    series = [
        name for name in _series(result) if any(r.case.series == name for r in runs)
    ]
    axes_names = result.benchmark.axes
    low, high = _limits([run.value(metric) for run in runs])

    figure = Figure(figsize=(WIDTH, 4.2 * len(series)), layout="constrained")
    panels = figure.subplots(len(series), 1, squeeze=False)[:, 0]
    for axis, name in zip(panels, series):
        cells = {run.case.at: run for run in runs if run.case.series == name}
        xs = sorted({x for x, _ in cells})
        ys = sorted({y for _, y in cells})
        matrix = np.array(
            [
                [cells[x, y].value(metric) if (x, y) in cells else np.nan for x in xs]
                for y in ys
            ]
        )
        image = axis.imshow(
            np.ma.masked_invalid(matrix),
            origin="lower",
            aspect="auto",
            cmap="viridis_r" if metric.endswith("_rate") else "viridis",
            vmin=low,
            vmax=high,
        )

        for (row, column), value in np.ndenumerate(matrix):
            red, green, blue, _ = image.cmap(image.norm(value))
            dark = 0.2126 * red + 0.7152 * green + 0.0722 * blue < 0.5
            axis.text(
                column,
                row,
                rate_text(metric, value),
                ha="center",
                va="center",
                fontsize=LABEL_SIZE,
                color="white" if dark else "black",
            )

        axis.set_xticks(range(len(xs)), [f"{x:g}" for x in xs])
        axis.set_yticks(range(len(ys)), [f"{y:g}" for y in ys])
        axis.set_xlabel(axes_names[0])
        axis.set_ylabel(axes_names[1])
        axis.set_title(series_name(name) if len(series) > 1 else title)

        colorbar = figure.colorbar(image, ax=axis, fraction=0.046, pad=0.03)
        if metric not in PER_STATE:
            colorbar.formatter = PercentFormatter(1.0, decimals=1)
            colorbar.update_ticks()

    if len(series) > 1:
        figure.suptitle(title)

    return figure


def _series(result: BenchmarkResult) -> list[str]:
    return list(dict.fromkeys(run.case.series for run in result.runs))


def _color(index: int) -> str:
    return COLORS[index % len(COLORS)]


def _style(axis: Axes, title: str, metric: str, value_axis: Axis) -> None:
    axis.set_title(title, pad=8)
    axis.grid(alpha=0.3)
    axis.set_axisbelow(True)
    value_axis.set_major_locator(MaxNLocator(5))

    if metric not in PER_STATE:
        top = value_axis.get_view_interval()[1]
        value_axis.set_major_formatter(
            PercentFormatter(1.0, decimals=0 if top >= 0.05 else None)
        )


def _limits(values: list[float]) -> tuple[float, float]:
    finite = [value for value in values if np.isfinite(value)]
    if not finite:
        return 0.0, 1.0

    lower, upper = min(finite), max(finite)
    return (0.0, max(1.0, upper)) if lower == upper else (lower, upper)
