from __future__ import annotations

from argparse import Namespace
from collections.abc import Callable
from math import inf

from qsdc.common.coding.bits import bits_to_bytes, hamming_distance
from qsdc.common.transmission import BaseAttempt, BaseRun, SecurityTest, Transmission

Sends = list[tuple[BaseAttempt, BaseRun]]


def header(title: str) -> None:
    print(f"\n{title}\n{'=' * len(title)}")


def step(title: str) -> None:
    print(f"\n{title}\n{'-' * len(title)}")


def table(
    headers: tuple[str, ...], rows: list[tuple[object, ...]], indent: str = ""
) -> None:
    cells = [tuple(str(cell) for cell in row) for row in rows]
    widths = [
        max(len(h), *(len(row[i]) for row in cells)) for i, h in enumerate(headers)
    ]

    for row in (headers, tuple("-" * w for w in widths), *cells):
        print(
            (indent + "  ".join(cell.ljust(w) for cell, w in zip(row, widths))).rstrip()
        )


def interval(lower: float, upper: float) -> str:
    left = "-inf" if lower == -inf else f"{lower:.4g}"
    right = "inf" if upper == inf else f"{upper:.4g}"
    return f"[{left}, {right})"


def given(args: Namespace, fields: tuple[str, ...]) -> dict[str, object]:
    return {f: getattr(args, f) for f in fields if getattr(args, f) is not None}


def group_by_block(transmission: Transmission) -> list[Sends]:
    blocks: dict[int, Sends] = {}
    for attempt in transmission.attempts:
        for run in attempt.runs:
            blocks.setdefault(run.block.offset, []).append((attempt, run))

    return list(blocks.values())


def most_eventful(blocks: list[Sends], errors: Callable[[BaseRun], int]) -> int:
    def score(sends: Sends) -> tuple[int, int]:
        _, run = sends[-1]
        return len(sends), errors(run)

    return max(range(len(blocks)), key=lambda number: score(blocks[number]))


def show_test(name: str, test: SecurityTest, failed: str = "failed") -> None:
    print(
        f"{name} over all blocks of the attempt: {test.failed} of {test.checks} "
        f"{failed}, rate {test.failure_rate:.3f} vs threshold {test.threshold:.3f} "
        f"(honest {test.expected_failure_rate:.3f}) -> "
        + ("passed" if test.passed else "failed")
    )


def show_recovered(text: str, payload: str, transmission: Transmission) -> None:
    recovered = transmission.recovered_bits
    if recovered is None:
        missing = sum(run.decoded_bits is None for run in transmission.final_runs)
        print(f"No message released: {missing} block(s) failed every send.")
        return

    received = bits_to_bytes(recovered).decode(errors="replace")
    print(
        f"Released bit errors: {hamming_distance(recovered, payload)} / {len(payload)}"
    )
    print(f"Recovered: {received!r} ({'exact' if received == text else 'corrupted'})")
