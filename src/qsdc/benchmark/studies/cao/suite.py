from __future__ import annotations

from pathlib import Path

from qsdc.common.transmission import Transmission
from qsdc.protocols.cao.config import NOISES, PRESETS, SimulatorConfig
from qsdc.protocols.cao.simulator.mapping import interval_code
from qsdc.protocols.cao.simulator.protocol import Simulator

from ...metrics import RunMetrics, count_blocks, count_channel
from ...suite import Suite


class CaoSuite(Suite):
    name = "cao"
    config = SimulatorConfig
    presets = PRESETS
    noises = NOISES
    studies = Path(__file__).with_name("studies.yaml")
    output_root = Path(__file__).parents[2] / "results" / "cao"
    channel_use = "pair"
    symbol = "box"

    def simulate(self, config: SimulatorConfig, payload: str) -> Transmission:
        return Simulator(config).transmit(payload)

    def measure(
        self, config: SimulatorConfig, transmission: Transmission, seconds: float
    ) -> RunMetrics:
        attempts = transmission.attempts
        symbols = [
            (signal.box.bits, signal.decoded_bits)
            for run in transmission.runs
            for signal in run.signals
        ]
        checks = [
            c for attempt in attempts for c in attempt.channel + attempt.authentication
        ]

        return RunMetrics(
            **count_blocks(transmission, coded=True),
            **count_channel(symbols, checks, config.box_bits + config.detection_bits),
            states=sum(attempt.pairs for attempt in attempts),
            seconds=seconds,
        )

    def parameters(self, config: SimulatorConfig) -> dict[str, str]:
        reconciliation = config.reconciliation
        syndrome = (
            "none"
            if reconciliation is None
            else f"{reconciliation.syndrome_fraction:g}"
        )

        return {
            "Backend": config.backend,
            "Random source": config.random_source,
            "Squeezing r": f"{config.squeeze_r:.4g}",
            "Modulation variance (SNU)": f"{config.modulation_variance_snu:g}",
            "Boxes per block": str(config.boxes),
            "Payload bits per box": str(config.box_bits),
            "Detection bits per box": str(config.detection_bits),
            "Check pairs per block and test": str(config.check_pairs),
            "Check tolerance (sigma)": f"{config.check_tolerance_sigmas:g}",
            "Syndrome fraction": syndrome,
            "Message bits per block": str(config.block_bits),
            "Max attempts": str(config.max_attempts),
        }

    def symbols(self, config: SimulatorConfig) -> tuple[str, ...]:
        return interval_code(config).labels

    def block_bits(self, config: SimulatorConfig) -> int:
        return config.block_bits


CAO = CaoSuite()
