import numpy as np

from qsdc.common.coding.universal_hash import UniversalHash


def random_bits(length, rng):
    return "".join(rng.choice(["0", "1"], length))


def test_preimage_hashes_to_the_output():
    rng = np.random.default_rng(1)
    hashing = UniversalHash(64, 20, seed=2)
    for _ in range(10):
        output = random_bits(20, rng)
        payload = hashing.preimage(output, random_bits(hashing.free_bits, rng))

        assert len(payload) == 64
        assert hashing.hash(payload) == output
