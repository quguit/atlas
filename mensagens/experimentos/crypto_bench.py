"""E6: custo da criptografia de ponta a ponta no cliente (PyNaCl / libsodium)."""
from __future__ import annotations

import json
import statistics
import time

import nacl.utils
from nacl.public import Box, PrivateKey
from nacl.secret import SecretBox


def _bench(fn, n: int, rounds: int = 5) -> dict:
    per_op = []
    for _ in range(rounds):
        t = time.perf_counter()
        for _ in range(n):
            fn()
        per_op.append((time.perf_counter() - t) / n * 1e6)
    return {"us_mean": statistics.mean(per_op), "us_stdev": statistics.stdev(per_op),
            "rounds": rounds, "ops_per_round": n}


def run(size: int = 256, n: int = 20000) -> dict:
    a, b = PrivateKey.generate(), PrivateKey.generate()
    box_ab, box_ba = Box(a, b.public_key), Box(b, a.public_key)
    msg = nacl.utils.random(size)
    enc = box_ab.encrypt(msg)
    key = nacl.utils.random(SecretBox.KEY_SIZE)
    sbox = SecretBox(key)
    senc = sbox.encrypt(msg)
    return {
        "message_bytes": size,
        "box_encrypt": _bench(lambda: box_ab.encrypt(msg), n),
        "box_decrypt": _bench(lambda: box_ba.decrypt(enc), n),
        "secretbox_encrypt": _bench(lambda: sbox.encrypt(msg), n),
        "secretbox_decrypt": _bench(lambda: sbox.decrypt(senc), n),
        "box_new_shared_key": _bench(lambda: Box(a, b.public_key), 2000),
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
