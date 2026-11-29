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
        "id": 1, "word": "QUBIT", "time_limit": 4, "name": "First Flip", "distance": 3, "mode": "bitflip", "p": 0.05,
        "measurement_error": 0.0,
        "lesson": "A bit-flip (X) error lights up the Z-checks next to it. Find the flipped qubit.",
    },
    {
        "id": 2, "word": "NOISE", "time_limit": 5, "name": "Busy Board", "distance": 3, "mode": "bitflip", "p": 0.12,
        "measurement_error": 0.0,
        "lesson": "Two errors next to each other can cancel a check. The syndrome is a clue, not an answer.",
    },
    {
        "id": 3, "word": "PHASE", "time_limit": 4, "name": "Phase Shift", "distance": 3, "mode": "phaseflip", "p": 0.08,
        "measurement_error": 0.0,
        "lesson": "Phase-flip (Z) errors are seen by the other kind of check: the X-checks.",
    },
    {
        "id": 4, "word": "PAULI", "time_limit": 7, "name": "Full Storm", "distance": 3, "mode": "depolarizing", "p": 0.10,
        "measurement_error": 0.0,
        "lesson": "Real noise mixes X, Y and Z. A Y error lights up both kinds of checks.",
    },
    {
        "id": 5, "word": "CODES", "time_limit": 7, "name": "Bigger Shield", "distance": 5, "mode": "bitflip", "p": 0.05,
        "measurement_error": 0.0,
        "lesson": "A distance-5 code needs 3 errors in a row to fail. More qubits, more protection.",
    },
    {
        "id": 6, "word": "ERROR", "time_limit": 7, "name": "Above Threshold", "distance": 5, "mode": "bitflip", "p": 0.16,
        "measurement_error": 0.0,
        "lesson": "When noise is too high, a bigger code makes things WORSE. That's the threshold.",
    },
    {
        "id": 7, "word": "CHECK", "time_limit": 5, "name": "Lying Sensors", "distance": 3, "mode": "bitflip", "p": 0.06,
        "measurement_error": 0.05,
        "lesson": "Measurements can be wrong too. A lit check might be a false alarm.",
    },
    {
        "id": 8, "word": "GUESS", "time_limit": 7, "name": "Close Call", "distance": 3, "mode": "bitflip", "p": 0.10,
        "measurement_error": 0.0, "close_call": True,
        "lesson": "Two different stories explain the same alarms, and only one saves the qubit. "
                  "Count the flips: the story with fewer is usually the true one.",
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


@lru_cache(maxsize=4)
def _story_table(distance: int) -> dict:
    """For a small bit-flip board: every X-error pattern, grouped by the alarms it lights.

    Two patterns that light the same alarms are two "stories" for the same board. They either flip the
    stored data the same way (same story, harmless difference) or opposite ways (different stories, and
    only one of them can be right). For each alarm pattern we keep the fewest-flip pattern of each kind.
    """
    code = build(distance)
    n = code.num_data
    if n > 16:
        raise ValueError("story table is only built for small boards (d = 3)")
    allv = ((np.arange(2 ** n)[:, None] >> np.arange(n)) & 1).astype(np.uint8)
    syn = (allv @ code.hz.T) % 2
    cls = (allv @ code.logical_z) % 2
    weight = allv.sum(axis=1)
    table: dict = {}
    for i in np.argsort(weight, kind="stable"):
        key = (syn[i].tobytes(), int(cls[i]))
        if key not in table:
            table[key] = allv[i]
    return table


def two_stories(code: SurfaceCode, x_err: np.ndarray) -> list[dict]:
    """The two fewest-flip explanations of the amber alarms that `x_err` lights, fewest flips first.
    They differ by a full column, so exactly one of them saves the qubit."""
    table = _story_table(code.distance)
    syn = ((code.hz @ x_err) % 2).astype(np.uint8).tobytes()
    stories = []
    for cls in (0, 1):
        v = table[(syn, cls)]
        stories.append({"flips": int(v.sum()), "qubits": [int(q) for q in np.flatnonzero(v)],
                        "is_true": bool(((v ^ x_err) @ code.logical_z) % 2 == 0)})
    return sorted(stories, key=lambda s: s["flips"])


def new_round(
    distance: int,
    p: float,
    mode: str,
    measurement_error: float = 0.0,
    min_errors: int = 1,
    seed: int | None = None,
    backend: str = "qiskit",
    close_call: bool = False,
) -> Round:
    code = build(distance)
    rng = np.random.default_rng(seed)
    if close_call and mode != "bitflip":
        raise ValueError("close-call rounds use bit-flip noise")
    # Re-sample until there is at least `min_errors` errors, so the board is never empty.
    # A close-call round also needs two stories that differ by exactly one flip: a real decision.
    stories = None
    for _ in range(5000):
        err = noise.sample_error(code, p, mode, rng)
        if int(np.count_nonzero(err.x | err.z)) < min_errors:
            continue
        if not close_call:
            break
        stories = two_stories(code, err.x)
        if stories[1]["flips"] - stories[0]["flips"] == 1:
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
                "measurement_error": measurement_error, "min_errors": min_errors,
                "close_call": close_call, "stories": stories},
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


def fixable_kinds(mode: str) -> set[str]:
    """Which checks the level's noise can light. With X-only noise only Z-checks (amber) can see an error, so a lit
    X-check (blue) can only be a lying sensor, and nobody should 'fix' it with a Z."""
    return {"bitflip": {"Z"}, "phaseflip": {"X"}}.get(mode, {"X", "Z"})


def _respect_noise(mode: str, dx: np.ndarray, dz: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Drop corrections of a kind the noise can't produce (only matters when a sensor lies)."""
    kinds = fixable_kinds(mode)
    if "Z" not in kinds:   # Z-checks (amber) see X errors: no amber, no X fixes
        dx = np.zeros_like(dx)
    if "X" not in kinds:   # X-checks (blue) see Z errors
        dz = np.zeros_like(dz)
    return dx, dz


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
    dx, dz = _respect_noise(rnd.params["mode"], dx, dz)
    dec = _judge(code, rnd.error, dx, dz)
    rnd.submitted = True

    # "Good call": the player's fix and the decoder's fix are the same story (they differ only by
    # check patterns), i.e. the player made the most likely choice, whatever the noise actually did.
    rx, rz = px ^ dx, pz ^ dz
    same_story = (not code.syndrome(rx, rz).any()
                  and not any(code.logical_flips(rx, rz).values()))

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
        "good_call": bool(same_story),
        "stories": rnd.params.get("stories"),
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


def hint(round_id: str) -> dict:
    """What the Hint button may reveal, from the most likely fix (MWPM on the alarms the player sees)."""
    rnd = get_round(round_id)
    code = rnd.code
    syn = rnd.observed_syndrome
    dx, dz = _respect_noise(rnd.params["mode"], *decoder.decode(code, syn))
    fix = sorted(set(np.flatnonzero(dx)) | set(np.flatnonzero(dz)))
    kinds = fixable_kinds(rnd.params["mode"])
    lit = {i for i, v in enumerate(syn) if v and code.checks[i].kind in kinds}
    near = sorted({q for chk in code.checks if chk.id in lit for q in chk.qubits})
    first = None
    if fix:
        q = int(fix[0])
        first = {"qubit": q, "letter": "Y" if dx[q] and dz[q] else ("X" if dx[q] else "Z")}
    return {"fewest_fixes": len(fix), "lit": len(lit), "near_alarms": [int(q) for q in near], "one_fix": first}


HINT_COST = 25
TIMEOUT_PENALTY = 25      # Timed mode: running out of time without saving the qubit
TIME_LEFT_BONUS = 10      # Timed mode: per whole second left on the clock when you save it
WORD_BONUS = 100          # Timed mode: every letter of the level's word protected
SPEED_BONUS = ((8.0, 30), (15.0, 15))   # (seconds, bonus) for a save made within that time
STREAK_STEP, STREAK_MAX = 10, 40


def round_points(saved: bool, beat: bool, y_caught: int = 0, seconds: float | None = None,
                 streak: int = 0, hints: int = 0, good_call: bool = False,
                 time_left: float | None = None, timed_out: bool = False) -> dict:
    """Points for one round, as a breakdown the game can show.

    streak = consecutive saves INCLUDING this one. A lost round that was still the most likely choice
    (good_call) earns a small consolation: the player decided well and the noise was unlucky.
    Timed mode passes time_left (seconds on the countdown) instead of seconds: whole seconds left pay
    TIME_LEFT_BONUS each, and a round lost because the clock ran out costs TIMEOUT_PENALTY.
    """
    parts: list[tuple[str, int]] = []
    if saved:
        parts.append(("Qubit saved", 100))
    if beat:
        parts.append(("Beat the decoder", 50))
    if y_caught:
        parts.append(("Y Hunter", 25 * y_caught))
    if saved and time_left is not None and int(time_left) > 0:
        parts.append((f"Time left {int(time_left)} s", TIME_LEFT_BONUS * int(time_left)))
    if saved and seconds is not None and time_left is None:
        for limit, bonus in SPEED_BONUS:
            if seconds <= limit:
                parts.append((f"Fast (under {limit:.0f} s)", bonus))
                break
    if saved and streak >= 2:
        parts.append((f"Streak ×{streak}", min(STREAK_STEP * (streak - 1), STREAK_MAX)))
    if not saved and good_call:
        parts.append(("Right call, unlucky noise", 25))
    gross = sum(v for _, v in parts)
    penalty = min(HINT_COST * hints, gross)
    if hints:
        parts.append((f"Hints used ×{hints}", -penalty))
    total = gross - penalty
    if timed_out and not saved:
        parts.append(("Time's up", -TIMEOUT_PENALTY))
        total -= TIMEOUT_PENALTY
    return {"total": total, "parts": parts}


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
