from __future__ import annotations

import csv
import json
import math
import shutil
from collections import Counter
from pathlib import Path
from time import time_ns

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from ..benchmark import (
    Benchmark,
    BenchmarkResult,
    Case,
    RunResult,
    Workload,
    study_title,
)
from ..metrics import RunMetrics
from ..studies.catalog import Catalog
from ..suite import Suite
from .format import duration, rate_text, series_name
from .plots import QUANTITIES, write_plots

TEMPLATES = Path(__file__).parent / "templates"

COLUMNS = (
    ("Bits", "Raw BER", "raw_bit_error_rate"),
    ("Bits", "BER", "bit_error_rate"),
    ("Bits", "Erasures", "erasure_rate"),
    ("Bits", "Delivered", "delivered_fraction"),
    ("Blocks", "Block error rate", "block_error_rate"),
    ("Blocks", "Rejected", "rejected_block_rate"),
    ("Blocks", "Undetected", "undetected_block_rate"),
    ("Blocks", "Goodput (bits / {use})", "goodput"),
    ("Channel and checks", "Information (bits / {use})", "information_per_state"),
    ("Channel and checks", "Failed checks", "check_failure_rate"),
    ("Channel and checks", "Aborted attempts", "aborted_attempts"),
    ("Run", "Blocks", "blocks"),
    ("Run", "Bits / block", "block_bits"),
    ("Run", "Retries", "retries"),
    ("Run", "Time", "seconds"),
)
COUNTS = ("aborted_attempts", "blocks", "block_bits", "retries", "seconds")
CARDS = (
    ("Bit error rate", "bit_error_rate", False),
    ("Block error rate", "block_error_rate", False),
    ("Payload delivered", "delivered_fraction", True),
    ("Goodput (bits / {use})", "goodput", True),
)
OTHER = {"title": "Other"}
_templates = Environment(
    loader=FileSystemLoader(TEMPLATES),
    autoescape=True,
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
)


def parameters(suite: Suite, case: Case) -> dict[str, str]:
    simulator, workload = case.simulator, case.workload
    noise = next(
        (name for name, preset in suite.noises.items() if preset == simulator.noise),
        None,
    )

    return {
        **suite.parameters(simulator),
        "Noise": noise or simulator.noise.model_dump_json(exclude_defaults=True),
        "Simulation seed": str(simulator.seed),
        "Payload bits": str(workload.payload_bits),
        "Probability of one": f"{workload.one_probability:g}",
        "Payload seed": str(workload.seed),
    }


def conditions(benchmark: Benchmark) -> list[str]:
    values = [parameters(benchmark.suite, case) for case in benchmark.cases]
    varying = [key for key in values[0] if len({value[key] for value in values}) > 1]
    if len({case.series for case in benchmark.cases}) > 1:
        varying = [key for key in varying if key != "Noise"]

    return [
        case.label or ", ".join(f"{key}: {value[key]}" for key in varying)
        for case, value in zip(benchmark.cases, values)
    ]


def run_labels(benchmark: Benchmark) -> list[str]:
    return [
        condition or case.series
        for condition, case in zip(conditions(benchmark), benchmark.cases)
    ]


def write_report(result: BenchmarkResult, root: Path) -> Path:
    directory = root / result.benchmark.name / f"run_{time_ns()}"
    _write(result, directory)
    return directory


def rerender(results: Path, suite: Suite) -> None:
    result = load_result(results, suite)
    shutil.rmtree(results.parent / "plots", ignore_errors=True)
    _write(result, results.parent)


def load_result(results: Path, suite: Suite) -> BenchmarkResult:
    document = json.loads(results.read_text())
    runs = tuple(
        RunResult(
            Case(
                suite.config.model_validate(run["simulator"]),
                Workload.model_validate(run["workload"]),
                run["series"],
                run["label"],
                tuple(run["at"]),
            ),
            RunMetrics.from_dict(run["metrics"]),
            tuple(RunMetrics.from_dict(values) for values in run["repetitions"]),
        )
        for run in document["runs"]
    )

    info = document["benchmark"]
    benchmark = Benchmark(
        suite, info["name"], tuple(run.case for run in runs), tuple(info["axes"])
    )

    return BenchmarkResult(benchmark, runs, document["summary"]["simulation_seconds"])


def _write(result: BenchmarkResult, directory: Path) -> None:
    (directory / "plots").mkdir(parents=True)
    rows = [row for row, _ in _rows(result.benchmark)]
    plots = write_plots(result, rows, directory / "plots")

    document = _document(result)
    (directory / "results.json").write_text(json.dumps(document, indent=2) + "\n")
    _write_csv(document["runs"], result.benchmark.axes, directory / "runs.csv")

    shutil.copy(TEMPLATES / "style.css", directory / "style.css")
    html = _html(result, document["summary"], plots)
    (directory / "report.html").write_text(html)


def _document(result: BenchmarkResult) -> dict[str, object]:
    benchmark = result.benchmark
    runs = [
        {
            "id": position,
            "series": run.case.series,
            "at": list(run.case.at),
            "label": run.case.label,
            "simulator": run.case.simulator.model_dump(mode="json"),
            "workload": run.case.workload.model_dump(mode="json"),
            "metrics": run.metrics.as_dict(),
            "repetitions": [metrics.as_dict() for metrics in run.repetitions],
        }
        for position, run in enumerate(result.runs, start=1)
    ]

    return {
        "benchmark": {
            "name": benchmark.name,
            "layout": benchmark.layout,
            "axes": list(benchmark.axes),
        },
        "summary": {
            "runs": len(result.runs),
            "repetitions": len(result.runs[0].repetitions),
            "states": sum(run.metrics.states for run in result.runs),
            "simulation_seconds": sum(run.metrics.seconds for run in result.runs),
        },
        "runs": runs,
    }


def _write_csv(runs: list[dict], axes: tuple[str, ...], path: Path) -> None:
    rows = [_csv_row(run, axes) for run in runs]
    columns = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def _html(result: BenchmarkResult, summary: dict, plots: dict[str, str]) -> str:
    benchmark = result.benchmark
    suite = benchmark.suite
    runs = result.runs

    columns = [
        (group, header.format(use=suite.channel_use), metric)
        for group, header, metric in COLUMNS
        if metric in COUNTS or _measured(runs, metric)
    ]
    first = {next(h for g, h, _ in columns if g == group) for group, _, _ in columns}

    cases = [
        {"id": position, "condition": label, "series": series_name(run.case.series)}
        for position, (run, label) in enumerate(
            zip(runs, run_labels(benchmark)), start=1
        )
    ]

    return _templates.get_template("report.html").render(
        title=benchmark.title,
        summary=summary,
        payload_bits=benchmark.cases[0].workload.payload_bits,
        cards=[
            {"name": name.format(use=suite.channel_use), **card}
            for name, rate, higher in CARDS
            if (card := _card(result, rate, higher))
        ],
        quantities=_quantities(result, plots),
        symbol=suite.symbol,
        groups=Counter(group for group, _, _ in columns),
        headers=[
            {"name": header, "first": header in first} for _, header, _ in columns
        ],
        shared=_shared_parameters(benchmark),
        show_series=len({case.series for case in benchmark.cases}) > 1,
        table=[
            {**case, "cells": [_column(suite, run, metric) for _, _, metric in columns]}
            for case, run in zip(cases, runs)
        ],
        matrices=[
            {**case, **_symbol_matrix(suite, run)} for case, run in zip(cases, runs)
        ],
    )


def _shared_parameters(benchmark: Benchmark) -> dict[str, str]:
    values = [parameters(benchmark.suite, case) for case in benchmark.cases]
    return {
        key: value
        for key, value in values[0].items()
        if all(other[key] == value for other in values)
    }


def write_index(root: Path, suite: Suite) -> Path:
    catalog = Catalog(suite)
    latest: dict[str, tuple[Path, dict]] = {}
    executions: Counter[str] = Counter()

    for path in sorted(root.rglob("results.json")):
        document = json.loads(path.read_text())
        name = document["benchmark"]["name"]
        executions[name] += 1
        latest[name] = (path.parent / "report.html", document)

    groups: dict[str, dict] = {}
    for name in sorted(latest, key=lambda name: (catalog.study_order(name), name)):
        report, document = latest[name]
        summary = document["summary"]
        group = catalog.study_groups.get(name, "other")
        if group not in groups:
            groups[group] = {**catalog.groups.get(group, OTHER), "rows": []}

        groups[group]["rows"].append(
            {
                "name": study_title(name),
                "layout": document["benchmark"]["layout"],
                "href": report.relative_to(root).as_posix(),
                "executions": executions[name],
                "runs": summary["runs"],
                "repetitions": summary["repetitions"],
                "seconds": duration(summary["simulation_seconds"]),
            }
        )

    root.mkdir(parents=True, exist_ok=True)
    shutil.copy(TEMPLATES / "style.css", root / "style.css")

    index = root / "index.html"
    index.write_text(
        _templates.get_template("index.html").render(
            title=f"{suite.title} benchmark results", groups=groups
        )
    )

    return index


def _quantities(
    result: BenchmarkResult, plots: dict[str, str]
) -> list[dict[str, object]]:
    use = result.benchmark.suite.channel_use
    return [
        {
            "id": metric,
            "name": name.format(use=use),
            "plot": plots[metric],
            "tables": _tables(result, metric),
        }
        for metric, name in QUANTITIES
        if metric in plots
    ]


def _tables(result: BenchmarkResult, metric: str) -> list[dict[str, object]]:
    benchmark = result.benchmark
    axes = benchmark.axes
    runs = result.runs
    if len(axes) == 2:
        keys = [
            (run.case.series, f"{run.case.at[1]:g}", f"{run.case.at[0]:g}")
            for run in runs
        ]
        corner = f"{axes[1]} ↓ {axes[0]} →"
    elif axes:
        keys = [("", f"{run.case.at[0]:g}", run.case.series) for run in runs]
        corner = axes[0]
    else:
        keys = [("", row, case.series) for row, case in _rows(benchmark)]
        corner = "Condition"

    cells = {
        key: run
        for key, run in zip(keys, runs)
        if getattr(run.metrics, metric) is not None
    }
    tables = []
    for group in dict.fromkeys(group for group, _, _ in keys):
        rows = list(dict.fromkeys(row for g, row, _ in cells if g == group))
        columns = list(dict.fromkeys(column for g, _, column in keys if g == group))
        tables.append(
            {
                "title": series_name(group) if group else None,
                "corner": corner,
                "columns": [series_name(column) for column in columns],
                "rows": [
                    {
                        "label": row,
                        "cells": [
                            _rate(cells[group, row, column], metric)
                            if (group, row, column) in cells
                            else _cell("—")
                            for column in columns
                        ],
                    }
                    for row in rows
                ],
            }
        )

    return tables


def _symbol_matrix(suite: Suite, run: RunResult) -> dict[str, object]:
    metrics = run.metrics
    labels = suite.symbols(run.case.simulator)
    counts = [
        [metrics.symbol_count(int(s, 2), int(d, 2)) for d in labels] for s in labels
    ]

    rows = []
    for label, row in zip(labels, counts):
        total = sum(row) or 1
        cells = [{"count": count, "share": count / total} for count in row]
        rows.append({"label": label, "cells": cells})

    total = sum(map(sum, counts))
    correct = sum(counts[i][i] for i in range(len(labels))) / total if total else None

    return {
        "labels": labels,
        "rows": rows,
        "correct": f"{correct:.1%}" if correct is not None else "—",
        "information": f"{metrics.information_per_symbol:.3f}",
    }


def _csv_row(run: dict, axes: tuple[str, ...]) -> dict[str, object]:
    metrics = dict(run["metrics"])
    counts = metrics.pop("symbol_counts")
    n = math.isqrt(len(counts))
    width = (n - 1).bit_length()
    symbols = {}
    for s in range(n):
        for d in range(n):
            symbols[f"{s:0{width}b}->{d:0{width}b}"] = counts[n * s + d]

    fields = {k: v for k, v in run.items() if k not in ("at", "metrics", "repetitions")}
    coordinates = dict(zip(axes, run["at"]))

    return _flatten({**fields, **coordinates, "metrics": metrics, "symbols": symbols})


def _flatten(record: dict, prefix: str = "") -> dict[str, object]:
    flat: dict[str, object] = {}
    for key, value in record.items():
        if isinstance(value, dict):
            flat.update(_flatten(value, f"{prefix}{key}."))
        else:
            flat[prefix + key] = value

    return flat


def _cell(value: object, interval: str | None = None) -> dict[str, object]:
    return {"value": value, "interval": interval}


def _column(suite: Suite, run: RunResult, metric: str) -> dict[str, object]:
    if metric == "seconds":
        return _cell(duration(run.metrics.seconds))
    if metric == "block_bits":
        return _cell(suite.block_bits(run.case.simulator) or "—")
    if metric in COUNTS:
        return _cell(getattr(run.metrics, metric))

    return _rate(run, metric)


def _rate(run: RunResult, rate: str) -> dict[str, object]:
    value = getattr(run.metrics, rate)
    if value is None:
        return _cell("—")

    interval = run.interval(rate)
    if math.isnan(interval) or interval == 0:
        return _cell(rate_text(rate, value, 4))

    return _cell(rate_text(rate, value, 4), rate_text(rate, interval, 4))


def _measured(runs: tuple[RunResult, ...], rate: str) -> bool:
    return any(getattr(run.metrics, rate) is not None for run in runs)


def _card(result: BenchmarkResult, rate: str, higher: bool) -> dict[str, str]:
    benchmark = result.benchmark
    series = benchmark.cases[0].series
    cases = [
        (getattr(run.metrics, rate), label)
        for run, label in zip(result.runs, run_labels(benchmark))
        if run.case.series == series and getattr(run.metrics, rate) is not None
    ]
    if not cases:
        return {}

    first = cases[0]
    best = max(
        enumerate(cases),
        key=lambda item: (item[1][0] if higher else -item[1][0], item[0]),
    )[1]
    where = (
        f", {series_name(series)}"
        if any(case.series != series for case in benchmark.cases)
        else ""
    )
    if best is first:
        return {
            "first": "",
            "best": rate_text(rate, first[0], 4),
            "cases": first[1] + where,
        }

    return {
        "first": rate_text(rate, first[0], 4),
        "best": rate_text(rate, best[0], 4),
        "cases": f"{first[1]} → {best[1]}{where}",
    }


def _rows(benchmark: Benchmark) -> list[tuple[str, RunResult]]:
    # A comparison runs the same cases under every baseline, so the n-th case of
    # each baseline shares a row, named as most baselines name it.
    names = conditions(benchmark)
    positions: Counter[str] = Counter()
    named: dict[int, list[str]] = {}
    keys = []
    for name, case in zip(names, benchmark.cases):
        position = positions[case.series]
        positions[case.series] += 1
        named.setdefault(position, []).append(name)
        keys.append(position)

    labels = {
        position: Counter(row).most_common(1)[0][0] for position, row in named.items()
    }
    return [(labels[key], case) for key, case in zip(keys, benchmark.cases)]
