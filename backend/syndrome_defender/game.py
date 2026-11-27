"""Game rules: levels, rounds, judging the player's correction vs. the decoder's."""

from __future__ import annotations

import uuid
from collections import OrderedDict
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from . import decoder, noise
from .surface_code import SurfaceCode, build

LEVELS: list[dict] = [
    {
        "id": 1, "name": "First Flip", "distance": 3, "mode": "bitflip", "p": 0.05,
        "measurement_error": 0.0,
        "lesson": "A bit-flip (X) error lights up the Z-checks next to it. Find the flipped qubit.",
    },
    {
        "id": 2, "name": "Busy Board", "distance": 3, "mode": "bitflip", "p": 0.12,
        "measurement_error": 0.0,
        "lesson": "Two errors next to each other can cancel a check. The syndrome is a clue, not an answer.",
    },
    {
        "id": 3, "name": "Phase Shift", "distance": 3, "mode": "phaseflip", "p": 0.08,
        "measurement_error": 0.0,
        "lesson": "Phase-flip (Z) errors are seen by the other kind of check: the X-checks.",
    },
    {
        "id": 4, "name": "Full Storm", "distance": 3, "mode": "depolarizing", "p": 0.10,
        "measurement_error": 0.0,
        "lesson": "Real noise mixes X, Y and Z. A Y error lights up both kinds of checks.",
    },
    {
        "id": 5, "name": "Bigger Shield", "distance": 5, "mode": "bitflip", "p": 0.05,
        "measurement_error": 0.0,
        "lesson": "A distance-5 code needs 3 errors in a row to fail. More qubits, more protection.",
    },
    {
        "id": 6, "name": "Above Threshold", "distance": 5, "mode": "bitflip", "p": 0.16,
        "measurement_error": 0.0,
        "lesson": "When noise is too high, a bigger code makes things WORSE. That's the threshold.",
    },
    {
        "id": 7, "name": "Lying Sensors", "distance": 3, "mode": "bitflip", "p": 0.06,
        "measurement_error": 0.05,
        "lesson": "Measurements can be wrong too. A lit check might be a false alarm.",
    },
]


@dataclass
class Round:
    id: str
    code: SurfaceCode
    params: dict
    error: noise.PauliError
    observed_syndrome: np.ndarray  # what the player sees (may include readout noise)
    backend: str
    submitted: bool = False


_ROUNDS: "OrderedDict[str, Round]" = OrderedDict()
_MAX_ROUNDS = 500


def level(level_id: int) -> dict:
    for lv in LEVELS:
        if lv["id"] == level_id:
            return lv
    raise KeyError(level_id)


def new_round(
    distance: int,
    p: float,
    mode: str,
    measurement_error: float = 0.0,
    min_errors: int = 1,
    seed: int | None = None,
    backend: str = "qiskit",
) -> Round:
    code = build(distance)
    rng = np.random.default_rng(seed)
    # Re-sample until there is at least `min_errors` errors, so the board is never empty
    for _ in range(1000):
        err = noise.sample_error(code, p, mode, rng)
        if int(np.count_nonzero(err.x | err.z)) >= min_errors:
            break

    if backend == "qiskit":
        sim_seed = int(rng.integers(0, 2**31 - 1))
        syn = noise.measure_syndrome_qiskit(code, err, measurement_error, seed=sim_seed)
    elif backend == "numpy":
        syn = noise.syndrome_numpy(code, err)
        if measurement_error > 0:
            syn = syn ^ (rng.random(syn.shape) < measurement_error).astype(np.uint8)
    else:
        raise ValueError("backend must be 'qiskit' or 'numpy'")

    rnd = Round(
        id=uuid.uuid4().hex[:12],
        code=code,
        params={"distance": distance, "p": p, "mode": mode,
                "measurement_error": measurement_error, "min_errors": min_errors},
        error=err,
        observed_syndrome=syn,
        backend=backend,
    )
    _ROUNDS[rnd.id] = rnd
    while len(_ROUNDS) > _MAX_ROUNDS:
        _ROUNDS.popitem(last=False)
    return rnd


def get_round(round_id: str) -> Round:
    return _ROUNDS[round_id]


def _to_vec(n: int, ids: list[int]) -> np.ndarray:
    v = np.zeros(n, dtype=np.uint8)
    for i in ids:
        if not 0 <= i < n:
            raise ValueError(f"qubit id {i} out of range 0..{n - 1}")
        v[i] ^= 1
    return v


def _judge(code: SurfaceCode, err: noise.PauliError, x_corr: np.ndarray, z_corr: np.ndarray) -> dict:
    x_res = err.x ^ x_corr
    z_res = err.z ^ z_corr
    remaining = code.lit_checks(x_res, z_res)
    flips = code.logical_flips(x_res, z_res)
    cleared = len(remaining) == 0
    logical_error = flips["x_logical_flip"] or flips["z_logical_flip"]
    if not cleared:
        outcome = "checks_still_lit"
    elif logical_error:
        outcome = "logical_error"
    else:
        outcome = "saved"
    return {
        "success": outcome == "saved",
        "outcome": outcome,
        "remaining_lit_checks": remaining,
        "x_logical_flip": flips["x_logical_flip"],
        "z_logical_flip": flips["z_logical_flip"],
        "x_flips": [int(i) for i in np.flatnonzero(x_corr)],
        "z_flips": [int(i) for i in np.flatnonzero(z_corr)],
        "num_flips": int(np.count_nonzero(x_corr) + np.count_nonzero(z_corr)),
    }


def submit(round_id: str, x_flips: list[int], z_flips: list[int], opponent: str = "basic") -> dict:
    if opponent not in decoder.DECODERS:
        raise ValueError(f"opponent must be one of {decoder.DECODERS}")
    rnd = get_round(round_id)
    code = rnd.code
    px = _to_vec(code.num_data, x_flips)
    pz = _to_vec(code.num_data, z_flips)
    player = _judge(code, rnd.error, px, pz)
    if opponent == "smart":
        dx, dz = decoder.decode_smart(code, rnd.observed_syndrome, rnd.params["p"], rnd.params["mode"])
    else:
        dx, dz = decoder.decode(code, rnd.observed_syndrome)
    dec = _judge(code, rnd.error, dx, dz)
    rnd.submitted = True

    if player["success"] and not dec["success"]:
        verdict = "player_beat_decoder"
    elif dec["success"] and not player["success"]:
        verdict = "decoder_won"
    elif player["success"]:
        verdict = "both_saved"
    else:
        verdict = "both_failed"

    # Y Hunter: qubits that truly had a Y error and that the player marked as Y (X + Z)
    true_y = (rnd.error.x & rnd.error.z).astype(bool)
    player_y = (px & pz).astype(bool)
    decoder_y = (dx & dz).astype(bool)

    return {
        "round_id": round_id,
        "opponent": opponent,
        "player": player,
        "decoder": dec,
        "verdict": verdict,
        "y_total": int(true_y.sum()),
        "y_caught": int((true_y & player_y).sum()),
        "y_caught_by_decoder": int((true_y & decoder_y).sum()),
        "true_error": {
            "x": [int(i) for i in np.flatnonzero(rnd.error.x)],
            "z": [int(i) for i in np.flatnonzero(rnd.error.z)],
            "labels": rnd.error.labels(),
        },
        "true_syndrome": code.lit_checks(rnd.error.x, rnd.error.z),
    }


@lru_cache(maxsize=64)
def _threshold_cached(distances: tuple, ps: tuple, mode: str, shots: int, decoders: tuple, seed: int) -> dict:
    curves = []
    for d in distances:
        code = build(d)
        n = code.num_data
        rates = {name: [] for name in decoders}
        for i, p in enumerate(ps):
            # same random errors for every decoder -> a fair comparison
            rng = np.random.default_rng([seed, d, i])
            hit = rng.random((shots, n)) < p
            if mode == "bitflip":
                x, z = hit, np.zeros_like(hit)
            elif mode == "phaseflip":
                x, z = np.zeros_like(hit), hit
            else:
                kind = rng.integers(0, 3, size=(shots, n))
                x, z = hit & (kind != 2), hit & (kind != 0)
            x = x.astype(np.uint8)
            z = z.astype(np.uint8)
            syn_z = (x @ code.hz.T) % 2
            syn_x = (z @ code.hx.T) % 2
            for name in decoders:
                if name == "smart" and mode == "depolarizing":
                    cx, cz = decoder.decode_batch_smart(code, syn_z, syn_x, p)
                else:
                    cx, cz = decoder.decode_batch(code, syn_z, syn_x)
                fail_x = ((x ^ cx) @ code.logical_z) % 2
                fail_z = ((z ^ cz) @ code.logical_x) % 2
                rates[name].append(float(np.mean(fail_x | fail_z)))
        for name in decoders:
            curves.append({"distance": d, "decoder": name, "logical_error_rate": rates[name]})
    return {"mode": mode, "shots": shots, "physical_error_rate": list(ps), "curves": curves}


def threshold(distances: list[int], ps: list[float], mode: str, shots: int,
              decoders: list[str] | None = None, seed: int = 7) -> dict:
    """Logical error rate vs. physical error rate, per code distance and decoder.
    Results are cached, so asking twice is instant."""
    decoders = decoders or ["basic"]
    for name in decoders:
        if name not in decoder.DECODERS:
            raise ValueError(f"decoder must be one of {decoder.DECODERS}")
    return _threshold_cached(tuple(distances), tuple(ps), mode, shots, tuple(decoders), seed)
