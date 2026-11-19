import csv
import json
from dataclasses import replace

from qsdc.benchmark import cli
from qsdc.benchmark.benchmark import Benchmark, Case, Workload, run_benchmark
from qsdc.benchmark.metrics import RunMetrics
from qsdc.benchmark.report.report import load_result, rerender, write_report
from qsdc.benchmark.studies.srikara.suite import SRIKARA
from qsdc.protocols.srikara.config import SimulatorConfig


def test_repetitions_use_new_seeds_and_pool_their_counts():
    config = SimulatorConfig(backend="sf-sampled", tolerance_sigmas=3.0)
    case = Case(config, Workload(payload_bits=30))
    [single] = run_benchmark(Benchmark(SRIKARA, "once", (case,))).runs
    [repeated] = run_benchmark(
        Benchmark(SRIKARA, "thrice", (case,)), repetitions=3
    ).runs

    assert replace(repeated.repetitions[0], seconds=0) == replace(
        single.metrics, seconds=0
    )
    assert len({m.raw_error_bits for m in repeated.repetitions}) > 1
    assert repeated.metrics.payload_bits == 90
    assert repeated.metrics == RunMetrics.pool(repeated.repetitions)


def test_heatmap_report_has_one_figure_per_quantity(tmp_path):
    workload = Workload(payload_bits=6)
    benchmark = Benchmark(
        SRIKARA,
        "grid",
        tuple(
            Case(
                SimulatorConfig(alpha_variance_snu=a, tolerance_sigmas=t),
                workload,
                series=f"tolerance {t}",
                at=(a, r),
            )
            for t in (1.0, 2.0)
            for a in (1.0, 2.0)
            for r in (0.1, 0.2)
        ),
        axes=("alpha", "r"),
    )
    report = write_report(run_benchmark(benchmark), tmp_path)

    assert sorted(path.name for path in (report / "plots").iterdir()) == [
        "bit_error_rate.png",
        "check_failure_rate.png",
        "delivered_fraction.png",
        "information_per_state.png",
    ]

    runs = json.loads((report / "results.json").read_text())["runs"]
    assert {run["metrics"]["delivered_fraction"] for run in runs} == {1.0}


def test_cli_runs_a_study_into_a_browsable_report(tmp_path):
    cli.main(
        [
            "srikara",
            "run",
            "--study",
            "squeezing_distributions",
            "--payload-bits",
            "6",
            "--output-root",
            str(tmp_path),
        ],
    )

    [results] = (tmp_path / "squeezing_distributions").glob("run_*/results.json")
    document = json.loads(results.read_text())
    assert document["benchmark"]["layout"] == "comparison"
    assert len(document["runs"]) == 9
    assert {run["workload"]["payload_bits"] for run in document["runs"]} == {6}

    with (results.parent / "runs.csv").open() as handle:
        assert len(list(csv.DictReader(handle))) == 9

    assert (results.parent / "plots" / "bit_error_rate.png").is_file()
    assert (
        "Squeezing r: U[0.115, 1.151]" in (results.parent / "report.html").read_text()
    )
    assert "squeezing_distributions/run_" in (tmp_path / "index.html").read_text()


def test_reports_can_be_rerendered_without_simulating(tmp_path):
    case = Case(SimulatorConfig(), Workload(payload_bits=6))
    result = run_benchmark(Benchmark(SRIKARA, "tiny", (case,)), repetitions=2)
    report = write_report(result, tmp_path)

    assert load_result(report / "results.json", SRIKARA).runs == result.runs

    (report / "report.html").unlink()
    rerender(report / "results.json", SRIKARA)

    assert (report / "report.html").is_file()
    assert (report / "plots" / "bit_error_rate.png").is_file()


def test_parallel_studies_match_serial_results(tmp_path):
    studies = ("ideal_backend_check", "paper_baseline")
    documents = []

    for workers in (1, 2):
        root = tmp_path / str(workers)
        cli.main(
            [
                "srikara",
                "run",
                "--study",
                studies[0],
                "--study",
                studies[1],
                "--payload-bits",
                "6",
                "--repetitions",
                "2",
                "--workers",
                str(workers),
                "--output-root",
                str(root),
            ]
        )

        reports = []
        for name in studies:
            [path] = (root / name).glob("run_*/results.json")
            result = load_result(path, SRIKARA)
            reports.append(
                tuple(
                    replace(
                        run,
                        metrics=replace(run.metrics, seconds=0),
                        repetitions=tuple(
                            replace(m, seconds=0) for m in run.repetitions
                        ),
                    )
                    for run in result.runs
                )
            )
            assert (path.parent / "report.html").is_file()
            assert (path.parent / "runs.csv").is_file()
            assert list((path.parent / "plots").glob("*.png"))
            assert f"{name}/run_" in (root / "index.html").read_text()

        documents.append(reports)

    assert documents[0] == documents[1]


def test_report_shows_block_rates_and_goodput_only_with_a_code(tmp_path):
    def html(config: SimulatorConfig, name: str) -> str:
        case = Case(config, Workload(payload_bits=192))
        benchmark = Benchmark(SRIKARA, name, (case,))
        report = write_report(run_benchmark(benchmark), tmp_path)
        return (report / "report.html").read_text()

    parity = SimulatorConfig(intervals="gray", error_correction="parity")
    coded = html(parity, "coded")
    uncoded = html(SimulatorConfig(), "uncoded")
    for plot in ("block_error_rate", "undetected_block_rate", "goodput"):
        assert f'src="plots/{plot}.png"' in coded
        assert f'src="plots/{plot}.png"' not in uncoded
    assert 'src="plots/information_per_state.png"' in uncoded
