from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, fields
from math import isqrt, log2

from qsdc.common.coding.bits import hamming_distance
from qsdc.common.transmission import Transmission

BIT_RATES = (
    "raw_bit_error_rate",
    "bit_error_rate",
    "erasure_rate",
    "delivered_fraction",
)
BLOCK_RATES = (
    "block_error_rate",
    "rejected_block_rate",
    "undetected_block_rate",
    "goodput",
)
RATES = (*BIT_RATES, *BLOCK_RATES, "information_per_state", "check_failure_rate")
PER_STATE = ("goodput", "information_per_state")


@dataclass(frozen=True)
class RunMetrics:
    payload_bits: int
    error_bits: int
    erased_bits: int
    raw_bits: int
    raw_error_bits: int
    states: int
    blocks: int
    retries: int
    aborted_attempts: int
    checks: int
    failed_checks: int
    rejected_blocks: int
    seconds: float
    symbol_counts: tuple[int, ...]
    decoded_blocks: int | None
    undetected_blocks: int | None
    intact_bits: int | None

    @property
    def delivered_bits(self) -> int:
        return self.payload_bits - self.erased_bits - self.error_bits

    @property
    def bit_error_rate(self) -> float | None:
        released = self.payload_bits - self.erased_bits
        return self.error_bits / released if released else None

    @property
    def raw_bit_error_rate(self) -> float | None:
        return self.raw_error_bits / self.raw_bits if self.raw_bits else None

    @property
    def block_error_rate(self) -> float | None:
        if self.undetected_blocks is None:
            return None

        return self._per_decoded_block(self.rejected_blocks + self.undetected_blocks)

    @property
    def rejected_block_rate(self) -> float | None:
        return self._per_decoded_block(self.rejected_blocks)

    @property
    def undetected_block_rate(self) -> float | None:
        return self._per_decoded_block(self.undetected_blocks)

    @property
    def erasure_rate(self) -> float:
        return self.erased_bits / self.payload_bits

    @property
    def delivered_fraction(self) -> float:
        return self.delivered_bits / self.payload_bits

    @property
    def goodput(self) -> float | None:
        # Bits of a block released wrong do not count, even the right ones.
        return None if self.intact_bits is None else self.intact_bits / self.states

    @property
    def alphabet(self) -> int:
        # The number of symbols. There is one count per sent and decoded pair.
        return isqrt(len(self.symbol_counts))

    @property
    def information_per_symbol(self) -> float:
        # Mutual information between the sent and the decoded symbol.
        n = self.alphabet
        total = sum(self.symbol_counts)
        sent = [sum(self.symbol_count(s, d) for d in range(n)) for s in range(n)]
        decoded = [sum(self.symbol_count(s, d) for s in range(n)) for d in range(n)]

        information = 0.0
        for s in range(n):
            for d in range(n):
                count = self.symbol_count(s, d)
                if count:
                    ratio = count * total / (sent[s] * decoded[d])
                    information += count / total * log2(ratio)

        return information

    @property
    def information_per_state(self) -> float:
        return self.information_per_symbol * sum(self.symbol_counts) / self.states

    @property
    def check_failure_rate(self) -> float:
        return self.failed_checks / self.checks

    def symbol_count(self, sent: int, decoded: int) -> int:
        return self.symbol_counts[self.alphabet * sent + decoded]

    def _per_decoded_block(self, blocks: int | None) -> float | None:
        if blocks is None or not self.decoded_blocks:
            return None

        return blocks / self.decoded_blocks

    def as_dict(self) -> dict[str, object]:
        rates = {rate: getattr(self, rate) for rate in RATES}
        return {**asdict(self), "delivered_bits": self.delivered_bits, **rates}

    @classmethod
    def from_dict(cls, values: dict) -> RunMetrics:
        counts = {field.name: values[field.name] for field in fields(cls)}
        counts["symbol_counts"] = tuple(counts["symbol_counts"])
        return cls(**counts)

    @classmethod
    def pool(cls, metrics: Sequence[RunMetrics]) -> RunMetrics:
        totals = {
            field.name: _total(getattr(m, field.name) for m in metrics)
            for field in fields(cls)
            if field.name != "symbol_counts"
        }

        columns = zip(*(m.symbol_counts for m in metrics))
        counts = tuple(sum(column) for column in columns)

        return cls(**totals, symbol_counts=counts)


def count_blocks(transmission: Transmission, coded: bool) -> dict[str, int | None]:
    attempts = transmission.attempts
    finals = transmission.final_runs
    released = [run for run in finals if run.decoded_bits is not None]
    decoded = [run for attempt in attempts if attempt.accepted for run in attempt.runs]
    rejected = [run for run in decoded if run.decoded_bits is None]
    undetected = [
        run for run in decoded if run.decoded_bits not in (None, run.block.bits)
    ]
    intact = [run for run in released if run.decoded_bits == run.block.bits]

    return {
        "payload_bits": sum(len(run.block.bits) for run in finals),
        "error_bits": sum(
            hamming_distance(run.block.bits, run.decoded_bits) for run in released
        ),
        "erased_bits": sum(len(r.block.bits) for r in finals if r.decoded_bits is None),
        "blocks": len(finals),
        "retries": len(transmission.runs) - len(finals),
        "aborted_attempts": sum(not a.accepted for a in attempts),
        "rejected_blocks": len(rejected),
        "decoded_blocks": len(decoded) if coded else None,
        "undetected_blocks": len(undetected) if coded else None,
        "intact_bits": sum(len(run.block.bits) for run in intact) if coded else None,
    }


def count_channel(
    symbols: Sequence[tuple[str, str]], checks: Sequence, width: int
) -> dict[str, object]:
    # symbol_counts: how often each sent symbol of width bits was decoded as each.
    n = 2**width
    counts = [0] * (n * n)
    for sent, decoded in symbols:
        counts[n * int(sent, 2) + int(decoded, 2)] += 1

    return {
        "raw_bits": sum(len(sent) for sent, _ in symbols),
        "raw_error_bits": sum(hamming_distance(s, d) for s, d in symbols),
        "checks": len(checks),
        "failed_checks": sum(not check.passed for check in checks),
        "symbol_counts": tuple(counts),
    }


def _total(values: Iterable[float | None]) -> float | None:
    values = list(values)
    return None if None in values else sum(values)
