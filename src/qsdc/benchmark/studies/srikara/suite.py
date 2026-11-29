from __future__ import annotations

from pathlib import Path

from qsdc.common.transmission import Transmission
from qsdc.protocols.srikara.config import NOISES, PRESETS, SimulatorConfig
from qsdc.protocols.srikara.constants import INTERVAL_CODES
from qsdc.protocols.srikara.simulator.protocol import Simulator

from ...metrics import RunMetrics, count_blocks, count_channel
from ...suite import Suite

BLOCK_BITS = {"parity": 2, "secded": 12}


class SrikaraSuite(Suite):
    name = "srikara"
    config = SimulatorConfig
    presets = PRESETS
    noises = NOISES
    studies = Path(__file__).with_name("studies.yaml")
    output_root = Path(__file__).parents[2] / "results" / "srikara"

    def simulate(self, config: SimulatorConfig, payload: str) -> Transmission:
        return Simulator(config).transmit(payload)

    def measure(
        self, config: SimulatorConfig, transmission: Transmission, seconds: float
    ) -> RunMetrics:
        attempts = transmission.attempts
        symbols = [
            (m.sent_bits, m.decoded_bits)
            for run in transmission.runs
            for m in run.messages
        ]
        checks = [c for attempt in attempts for c in attempt.controls + attempt.decoys]

        return RunMetrics(
            **count_blocks(transmission, coded=self.block_bits(config) is not None),
            **count_channel(symbols, checks, 3),
            states=sum(len(attempt.states) for attempt in attempts),
            seconds=seconds,
        )

    def parameters(self, config: SimulatorConfig) -> dict[str, str]:
        parameters = {
            "Backend": config.backend,
            "Random source": config.random_source,
            "Alpha variance (SNU)": f"{config.alpha_variance_snu:g}",
            "Squeezing r": str(config.squeeze_r),
            "Theta / pi": str(config.theta_pi),
            "Tolerance (sigma)": f"{config.tolerance_sigmas:g}",
            "Intervals": config.intervals,
            "Axis policy": config.axis_policy,
            "Error correction": config.error_correction,
            "Max attempts": str(config.max_attempts),
        }

        if config.error_correction == "ldpc":
            parameters.update(
                {
                    "LDPC data bits": str(config.ldpc.data_bits),
                    "LDPC parity bits": str(config.ldpc.parity_bits),
                    "LDPC column weight": str(config.ldpc.column_weight),
                    "LDPC iterations": str(config.ldpc.max_iterations),
                    "LDPC seed": str(config.ldpc.seed),
                }
            )

        return parameters

    def symbols(self, config: SimulatorConfig) -> tuple[str, ...]:
        return INTERVAL_CODES[config.intervals].labels

    def block_bits(self, config: SimulatorConfig) -> int | None:
        if config.error_correction == "ldpc":
            return config.ldpc.data_bits

        return BLOCK_BITS.get(config.error_correction)


SRIKARA = SrikaraSuite()
