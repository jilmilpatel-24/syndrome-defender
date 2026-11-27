"""Minimum-Weight Perfect Matching (MWPM) decoder, via PyMatching.

Idea: every lit check is an "endpoint" of an error chain. MWPM pairs the lit checks
up (or pairs a check with the boundary) so that the total length of the chains is as
short as possible -> the most likely explanation when errors are rare.

X errors and Z errors are decoded separately:
    Z-checks  -> guess the X errors
    X-checks  -> guess the Z errors
"""

from __future__ import annotations

from functools import lru_cache

import numpy as np
import pymatching

from .surface_code import SurfaceCode, build


@lru_cache(maxsize=None)
def _matchers(distance: int) -> tuple[pymatching.Matching, pymatching.Matching]:
    code = build(distance)
    return (
        pymatching.Matching.from_check_matrix(code.hz),  # finds X errors
        pymatching.Matching.from_check_matrix(code.hx),  # finds Z errors
    )


def decode(code: SurfaceCode, syndrome: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return (x_correction, z_correction), one 0/1 per data qubit."""
    m_x, m_z = _matchers(code.distance)
    syn = np.asarray(syndrome, dtype=np.uint8)
    x_corr = m_x.decode(syn[list(code.z_check_ids)]).astype(np.uint8)
    z_corr = m_z.decode(syn[list(code.x_check_ids)]).astype(np.uint8)
    return x_corr, z_corr


def decode_batch(code: SurfaceCode, syn_z: np.ndarray, syn_x: np.ndarray):
    """Fast batch decoding for threshold statistics (rows = shots)."""
    m_x, m_z = _matchers(code.distance)
    return m_x.decode_batch(syn_z), m_z.decode_batch(syn_x)
