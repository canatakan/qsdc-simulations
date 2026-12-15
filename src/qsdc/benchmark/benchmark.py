from __future__ import annotations

from dataclasses import dataclass, replace
from math import nan, sqrt
from statistics import fmean
from time import perf_counter

from scipy.stats import t

from qsdc.common.config.base import Config, Fraction, PositiveInt
from qsdc.common.random import ClassicalRandomSource, derive_seed, weighted_random_bits

from .metrics import RunMetrics
from .suite import Suite


class Workload(Config):
    payload_bits: PositiveInt = 10_000
    one_probability: Fraction = 0.5
    seed: int = 33

    def payload(self) -> str:
        return weighted_random_bits(
            self.payload_bits, self.one_probability, ClassicalRandomSource(self.seed)
        )


@dataclass(frozen=True)
class Case:
    simulator: Config
    workload: Workload
    series: str = "default"
    label: str | None = None
    at: tuple[float, ...] = ()

    def repetition(self, number: int) -> Case:
        if number == 0:
            return self

        return replace(
            self,
            simulator=_reseed(self.simulator, number),
            workload=_reseed(self.workload, number),
        )


LAYOUTS = ("comparison", "sweep", "heatmap")


def study_title(name: str) -> str:
    return name.replace("_", " ").capitalize().replace("Ldpc", "LDPC")


@dataclass(frozen=True)
class Benchmark:
    suite: Suite
    name: str
    cases: tuple[Case, ...]
    axes: tuple[str, ...] = ()

    @property
    def layout(self) -> str:
        return LAYOUTS[len(self.axes)]

    @property
    def title(self) -> str:
        return study_title(self.name)


@dataclass(frozen=True)
class RunResult:
    case: Case
    metrics: RunMetrics
    repetitions: tuple[RunMetrics, ...]

    def value(self, metric: str) -> float:
        value = getattr(self.metrics, metric)
        return nan if value is None else value

    def interval(self, metric: str, confidence: float = 0.95) -> float:
        reps = self.repetitions
        if len(reps) < 2:
            return nan

        # Jackknife: pool every repetition but one, once per repetition.
        values = [
            getattr(RunMetrics.pool(reps[:i] + reps[i + 1 :]), metric)
            for i in range(len(reps))
        ]
        values = [value for value in values if value is not None]
        n = len(values)
        if n < 2:
            return nan

        mean = fmean(values)
        error = sqrt((n - 1) / n * sum((value - mean) ** 2 for value in values))

        return t.ppf((1 + confidence) / 2, n - 1) * error


@dataclass(frozen=True)
class BenchmarkResult:
    benchmark: Benchmark
    runs: tuple[RunResult, ...]
    seconds: float


def run_case(suite: Suite, case: Case, payload: str) -> RunMetrics:
    started = perf_counter()
    transmission = suite.simulate(case.simulator, payload)
    return suite.measure(case.simulator, transmission, perf_counter() - started)


def run_benchmark(benchmark: Benchmark, repetitions: int = 1) -> BenchmarkResult:
    started = perf_counter()
    payloads: dict[Workload, str] = {}

    runs = []
    for case in benchmark.cases:
        samples = []
        for number in range(repetitions):
            repetition = case.repetition(number)
            workload = repetition.workload
            if workload not in payloads:
                payloads[workload] = workload.payload()

            samples.append(run_case(benchmark.suite, repetition, payloads[workload]))

        runs.append(RunResult(case, RunMetrics.pool(samples), tuple(samples)))

    return BenchmarkResult(benchmark, tuple(runs), perf_counter() - started)


def _reseed(config: Config, repetition: int) -> Config:
    seed = derive_seed(config.seed, "repetition", repetition)
    return config.model_copy(update={"seed": seed})
