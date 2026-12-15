from qsdc.benchmark.metrics import RunMetrics, count_blocks
from qsdc.common.transmission import (
    BaseAttempt,
    BaseBlock,
    BaseRun,
    SecurityTest,
    Transmission,
)

COUNTS = {
    "payload_bits": 192,
    "error_bits": 0,
    "erased_bits": 0,
    "raw_bits": 192,
    "raw_error_bits": 0,
    "states": 256,
    "blocks": 64,
    "retries": 0,
    "aborted_attempts": 0,
    "checks": 128,
    "failed_checks": 0,
    "rejected_blocks": 0,
    "seconds": 0.0,
    "symbol_counts": [1, 0, 0, 1],
}
ABORTED = SecurityTest(checks=1, failed=1, expected_failure_rate=0.0, threshold=0.0)


def test_block_counts_pool_into_one_rate():
    counts = {**COUNTS, "decoded_blocks": 4, "intact_bits": 96}
    one = RunMetrics.from_dict({**counts, "rejected_blocks": 1, "undetected_blocks": 1})
    other = RunMetrics.from_dict({**counts, "undetected_blocks": 0})
    pooled = RunMetrics.pool([one, other])

    assert pooled.rejected_block_rate == 1 / 8
    assert pooled.undetected_block_rate == 1 / 8
    assert pooled.block_error_rate == 2 / 8
    assert pooled.goodput == 192 / 512


def test_a_decoded_block_is_released_right_or_wrong_or_rejected():
    blocks = [BaseBlock(offset, "01") for offset in (0, 2, 4)]
    aborted = BaseAttempt(0, (ABORTED,), tuple(BaseRun(b, None) for b in blocks))
    decoded = BaseAttempt(
        1,
        (),
        (BaseRun(blocks[0], "01"), BaseRun(blocks[1], None), BaseRun(blocks[2], "11")),
    )
    counts = count_blocks(Transmission((aborted, decoded)), coded=True)

    assert counts["decoded_blocks"] == 3
    assert (counts["rejected_blocks"], counts["undetected_blocks"]) == (1, 1)
    assert (counts["error_bits"], counts["intact_bits"]) == (1, 2)


def test_a_retry_decides_what_the_receiver_holds():
    block = BaseBlock(0, "01")
    first = BaseAttempt(0, (), (BaseRun(block, None),))
    second = BaseAttempt(1, (), (BaseRun(block, "01"),))
    counts = count_blocks(Transmission((first, second)), coded=True)

    assert (counts["decoded_blocks"], counts["rejected_blocks"]) == (2, 1)
    assert (counts["intact_bits"], counts["erased_bits"]) == (2, 0)
