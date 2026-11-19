import pytest

from qsdc.benchmark.benchmark import Workload
from qsdc.benchmark.metrics import RunMetrics
from qsdc.benchmark.studies.catalog import Catalog
from qsdc.benchmark.studies.srikara.suite import SRIKARA
from qsdc.protocols.srikara.config import NOISES, SimulatorConfig
from qsdc.protocols.srikara.simulator.protocol import Simulator

PAYLOAD = "101001110010"


def measure(simulator: Simulator, payload: str) -> RunMetrics:
    return SRIKARA.measure(simulator.config, simulator.transmit(payload), 0.0)


def test_ideal_run_delivers_every_bit():
    metrics = measure(Simulator(SimulatorConfig()), PAYLOAD)

    assert metrics.delivered_fraction == 1.0
    assert (metrics.bit_error_rate, metrics.erasure_rate) == (0.0, 0.0)
    assert metrics.aborted_attempts == 0
    assert (metrics.states, metrics.goodput) == (16, None)


def test_noiseless_channel_carries_three_bits_per_message_state():
    every_symbol = "000001010011100101110111"
    metrics = measure(Simulator(SimulatorConfig()), every_symbol)

    assert metrics.information_per_state == pytest.approx(3 / 4)


def test_aborted_attempts_count_erasures_and_retry_states(reject_every_other_run):
    single = measure(Simulator(SimulatorConfig(), reject_every_other_run()), PAYLOAD)
    retried = measure(
        Simulator(SimulatorConfig(max_attempts=2), reject_every_other_run()),
        PAYLOAD,
    )

    assert single.delivered_fraction == 0.0
    assert (single.delivered_bits, single.erased_bits, single.bit_error_rate) == (
        0,
        12,
        None,
    )

    assert retried.delivered_fraction == 1.0
    assert retried.states == 32
    assert (retried.blocks, retried.retries, retried.aborted_attempts) == (4, 4, 1)

    # Aborted sends end after their 2 control checks; accepted ones also check a decoy.
    assert (retried.checks, retried.failed_checks) == (20, 8)
    assert retried.raw_bits == 12


def test_noise_dependent_comparisons_run_every_case_under_every_baseline():
    ladder = {study.name: study for study in Catalog(SRIKARA).studies(Workload())}[
        "optimization_comparison"
    ]
    steps = len(ladder.cases) // len(NOISES)

    assert [case.series for case in ladder.cases] == [
        noise for noise in NOISES for _ in range(steps)
    ]

    for case in ladder.cases:
        assert case.simulator.noise == NOISES[case.series]


def test_block_error_rate_counts_the_blocks_a_code_rejects(corrupt_first_message):
    uncoded = measure(Simulator(SimulatorConfig(), corrupt_first_message()), PAYLOAD)
    parity = measure(
        Simulator(
            SimulatorConfig(intervals="gray", error_correction="parity"),
            corrupt_first_message(),
        ),
        PAYLOAD,
    )

    assert (parity.decoded_blocks, parity.rejected_blocks) == (6, 1)
    assert (parity.undetected_blocks, parity.intact_bits) == (0, 10)
    assert (parity.bit_error_rate, parity.block_error_rate) == (0.0, 1 / 6)
    assert parity.goodput == 10 / parity.states
    assert uncoded.bit_error_rate > 0
    assert (uncoded.block_error_rate, uncoded.goodput) == (None, None)
