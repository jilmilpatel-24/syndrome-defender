"""Rotated surface code layout.

Picture a d x d grid of **data qubits** (they hold the information).
Between them sit **checks** (stabilizers). Each check looks at the 2 or 4
data qubits at its corners and reports the *parity* of errors there:

* a **Z-check** lights up when an odd number of its qubits have an X (bit-flip) error;
* an **X-check** lights up when an odd number of its qubits have a Z (phase-flip) error.

The pattern of lit checks is the **syndrome**. It tells you roughly where the
errors are, but never exactly which qubits flipped.

Coordinates (used by Unity to draw the board):
    data qubit (row r, col c) sits at (x=c, y=r), r and c in 0..d-1
    a check sits between four data qubits at (x=j-0.5, y=i-0.5), i and j in 0..d

Logical operators:
    * logical X = X on a full **column**  (an X error chain from top to bottom is invisible)
    * logical Z = Z on a full **row**     (a Z error chain from left to right is invisible)
    So an X-error correction fails if the leftover X errors flip a row an odd number of times,
    and a Z-error correction fails if the leftover Z errors flip a column an odd number of times.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np


@dataclass(frozen=True)
class Check:
    id: int
    kind: str  # "X" or "Z"
    x: float
    y: float
    qubits: tuple[int, ...]


@dataclass(frozen=True)
class SurfaceCode:
    distance: int
    data_xy: tuple[tuple[int, int], ...]  # (x, y) per data qubit
    checks: tuple[Check, ...]
    hx: np.ndarray = field(repr=False)  # X-checks  x data qubits   (detect Z errors)
    hz: np.ndarray = field(repr=False)  # Z-checks  x data qubits   (detect X errors)
    x_check_ids: tuple[int, ...] = ()
    z_check_ids: tuple[int, ...] = ()
    logical_x: np.ndarray = field(default=None, repr=False)  # column 0
    logical_z: np.ndarray = field(default=None, repr=False)  # row 0

    @property
    def num_data(self) -> int:
        return self.distance * self.distance

    def qubit_index(self, row: int, col: int) -> int:
        return row * self.distance + col

    # ---- syndromes ---------------------------------------------------
    def syndrome(self, x_err: np.ndarray, z_err: np.ndarray) -> np.ndarray:
        """Return a 0/1 value per check (indexed by check.id)."""
        out = np.zeros(len(self.checks), dtype=np.uint8)
        out[list(self.z_check_ids)] = (self.hz @ x_err) % 2
        out[list(self.x_check_ids)] = (self.hx @ z_err) % 2
        return out

    def lit_checks(self, x_err: np.ndarray, z_err: np.ndarray) -> list[int]:
        return [int(i) for i in np.flatnonzero(self.syndrome(x_err, z_err))]

    # ---- logical failure ---------------------------------------------
    def logical_flips(self, x_residual: np.ndarray, z_residual: np.ndarray) -> dict[str, bool]:
        """Given leftover errors (error XOR correction) that clear the syndrome,
        report whether they flipped the logical qubit."""
        return {
            "x_logical_flip": bool((self.logical_z @ x_residual) % 2),
            "z_logical_flip": bool((self.logical_x @ z_residual) % 2),
        }

    def to_json(self) -> dict:
        return {
            "distance": self.distance,
            "num_data": self.num_data,
            "data_qubits": [
                {"id": q, "x": x, "y": y} for q, (x, y) in enumerate(self.data_xy)
            ],
            "checks": [
                {"id": c.id, "kind": c.kind, "x": c.x, "y": c.y, "qubits": list(c.qubits)}
                for c in self.checks
            ],
            "logical_x_qubits": [int(i) for i in np.flatnonzero(self.logical_x)],
            "logical_z_qubits": [int(i) for i in np.flatnonzero(self.logical_z)],
        }


@lru_cache(maxsize=None)
def build(distance: int) -> SurfaceCode:
    d = distance
    if d < 3 or d % 2 == 0:
        raise ValueError("distance must be an odd number >= 3")

    def q(r: int, c: int) -> int:
        return r * d + c

    data_xy = tuple((c, r) for r in range(d) for c in range(d))

    raw: list[tuple[str, float, float, tuple[int, ...]]] = []
    for i in range(d + 1):
        for j in range(d + 1):
            kind = "X" if (i + j) % 2 == 0 else "Z"
            corners = [(i - 1, j - 1), (i - 1, j), (i, j - 1), (i, j)]
            qubits = tuple(q(r, c) for r, c in corners if 0 <= r < d and 0 <= c < d)
            bulk = 1 <= i <= d - 1 and 1 <= j <= d - 1
            top_bottom = (i in (0, d)) and 1 <= j <= d - 1
            left_right = (j in (0, d)) and 1 <= i <= d - 1
            keep = bulk or (top_bottom and kind == "X") or (left_right and kind == "Z")
            if keep:
                raw.append((kind, j - 0.5, i - 0.5, qubits))

    checks = tuple(Check(k, kind, x, y, qs) for k, (kind, x, y, qs) in enumerate(raw))
    x_ids = tuple(c.id for c in checks if c.kind == "X")
    z_ids = tuple(c.id for c in checks if c.kind == "Z")

    def matrix(ids):
        m = np.zeros((len(ids), d * d), dtype=np.uint8)
        for row, cid in enumerate(ids):
            m[row, list(checks[cid].qubits)] = 1
        return m

    logical_x = np.zeros(d * d, dtype=np.uint8)
    logical_x[[q(r, 0) for r in range(d)]] = 1  # column 0
    logical_z = np.zeros(d * d, dtype=np.uint8)
    logical_z[[q(0, c) for c in range(d)]] = 1  # row 0

    return SurfaceCode(
        distance=d,
        data_xy=data_xy,
        checks=checks,
        hx=matrix(x_ids),
        hz=matrix(z_ids),
        x_check_ids=x_ids,
        z_check_ids=z_ids,
        logical_x=logical_x,
        logical_z=logical_z,
    )
