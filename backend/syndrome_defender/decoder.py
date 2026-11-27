"""Decoders: the player's rivals.

BASIC: Minimum-Weight Perfect Matching (MWPM), via PyMatching.
    Every lit check is an "endpoint" of an error chain. MWPM pairs the lit checks up
    (or pairs a check with the boundary) so that the total length of the chains is as
    short as possible -> the most likely explanation when errors are rare.
    X errors and Z errors are decoded as two SEPARATE puzzles:
        Z-checks (amber) -> guess the X errors
        X-checks (blue)  -> guess the Z errors
    It never notices that one Y error explains an amber AND a blue alarm at the same spot.

SMART (Y-aware, "correlated" MWPM):
    1. Solve both puzzles with the basic decoder.
    2. Where the Z-puzzle put a fix, an X error is now much more likely (it may be a Y),
       so make those qubits cheap in the X-puzzle and solve it again. Same the other way.
    This only matters for depolarizing noise (X, Y and Z mixed). For pure bit-flip or
    phase-flip noise there is nothing to correlate, so SMART == BASIC.
    Measured: 5-19% fewer lost qubits than BASIC on depolarizing noise (see tests).
"""

from __future__ import annotations

from functools import lru_cache

import numpy as np
import pymatching

from .surface_code import SurfaceCode, build

DECODERS = ("basic", "smart")

# Weight of an edge that the other puzzle already flagged: chance of the missing
# half of a Y given the other half is ~1/2, i.e. log(1) = 0. A small positive value
# keeps PyMatching happy and still makes those edges nearly free.
_CHEAP = 0.05


@lru_cache(maxsize=None)
def _matchers(distance: int) -> tuple[pymatching.Matching, pymatching.Matching]:
    code = build(distance)
    return (
        pymatching.Matching.from_check_matrix(code.hz),  # finds X errors
        pymatching.Matching.from_check_matrix(code.hx),  # finds Z errors
    )


def decode(code: SurfaceCode, syndrome: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """BASIC decoder. Return (x_correction, z_correction), one 0/1 per data qubit."""
    m_x, m_z = _matchers(code.distance)
    syn = np.asarray(syndrome, dtype=np.uint8)
    x_corr = m_x.decode(syn[list(code.z_check_ids)]).astype(np.uint8)
    z_corr = m_z.decode(syn[list(code.x_check_ids)]).astype(np.uint8)
    return x_corr, z_corr


def decode_batch(code: SurfaceCode, syn_z: np.ndarray, syn_x: np.ndarray):
    """BASIC, fast batch decoding for threshold statistics (rows = shots)."""
    m_x, m_z = _matchers(code.distance)
    return m_x.decode_batch(syn_z), m_z.decode_batch(syn_x)


# --------------------------------------------------------------------------
# SMART (Y-aware) decoder
# --------------------------------------------------------------------------
def _base_weight(p: float) -> float:
    q = min(max(2 * p / 3, 1e-9), 0.5 - 1e-9)  # chance of an X (or Z) component under depolarizing noise
    return float(np.log((1 - q) / q))


_memo: dict = {}


def _reweighted(h: np.ndarray, syn: np.ndarray, flagged: np.ndarray, base: float, key) -> np.ndarray:
    """MWPM on parity matrix h where `flagged` qubits are cheap."""
    k = (key, syn.tobytes(), flagged.tobytes())
    hit = _memo.get(k)
    if hit is not None:
        return hit
    if not flagged.any() or not syn.any():
        out = None  # caller keeps the basic answer
    else:
        w = np.where(flagged == 1, _CHEAP, base)
        out = pymatching.Matching.from_check_matrix(h, weights=w).decode(syn).astype(np.uint8)
    if len(_memo) > 200_000:
        _memo.clear()
    _memo[k] = out
    return out


def decode_smart(code: SurfaceCode, syndrome: np.ndarray, p: float, mode: str) -> tuple[np.ndarray, np.ndarray]:
    """SMART decoder for one round. Falls back to BASIC unless the noise mixes X and Z."""
    x_basic, z_basic = decode(code, syndrome)
    if mode != "depolarizing":
        return x_basic, z_basic
    syn = np.asarray(syndrome, dtype=np.uint8)
    syn_z = syn[list(code.z_check_ids)]
    syn_x = syn[list(code.x_check_ids)]
    base = _base_weight(p)
    key = (code.distance, round(p, 6))
    x_new = _reweighted(code.hz, syn_z, z_basic, base, key + ("x",))
    z_new = _reweighted(code.hx, syn_x, x_basic, base, key + ("z",))
    return (x_basic if x_new is None else x_new), (z_basic if z_new is None else z_new)


def decode_batch_smart(code: SurfaceCode, syn_z: np.ndarray, syn_x: np.ndarray, p: float):
    """SMART batch decoding (depolarizing noise). Repeated patterns are cached."""
    cx, cz = decode_batch(code, syn_z, syn_x)
    cx = cx.astype(np.uint8).copy()
    cz = cz.astype(np.uint8).copy()
    base = _base_weight(p)
    key = (code.distance, round(p, 6))
    for s in range(cx.shape[0]):
        # both use the BASIC answer of the other puzzle (computed before either is overwritten)
        x_new = _reweighted(code.hz, syn_z[s].astype(np.uint8), cz[s], base, key + ("x",))
        z_new = _reweighted(code.hx, syn_x[s].astype(np.uint8), cx[s], base, key + ("z",))
        if x_new is not None:
            cx[s] = x_new
        if z_new is not None:
            cz[s] = z_new
    return cx, cz
