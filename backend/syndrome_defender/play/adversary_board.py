"""SVG board for the Adversary mode: one syndrome round of the circuit, the Noise player's faults on it,
hook footprints, and (after Submit) the decoder's fix and the logical chain it completed."""

from __future__ import annotations

from ..circuit_noise import Memory
from . import board
from .board import FONT, M, S, px

AMBER = "#F5A524"
AMBER_SOFT = "#FFD27A"
CYAN = board.DECODER


def check_at(code, x: float, y: float) -> int | None:
    """Check tile (or edge half disc) under a click at picture coordinates (x, y)."""
    d = code.distance
    for chk in code.checks:
        if len(chk.qubits) == 4:
            cx, cy = px(chk.x, chk.y)
            if abs(x - cx) < S / 2 and abs(y - cy) < S / 2:
                return chk.id
            continue
        if chk.y < 0:
            (ex, ey), out = px(chk.x, 0), (0, -1)
        elif chk.y > d - 1:
            (ex, ey), out = px(chk.x, d - 1), (0, 1)
        elif chk.x < 0:
            (ex, ey), out = px(0, chk.y), (-1, 0)
        else:
            (ex, ey), out = px(d - 1, chk.y), (1, 0)
        dx, dy = x - ex, y - ey
        if dx * dx + dy * dy < (S / 2) ** 2 and dx * out[0] + dy * out[1] > 0:
            return chk.id
    return None


def _check_center(code, chk) -> tuple[float, float]:
    d = code.distance
    if len(chk.qubits) == 4:
        return px(chk.x, chk.y)
    if chk.y < 0:
        x, y = px(chk.x, 0)
        return x, y - 0.24 * S
    if chk.y > d - 1:
        x, y = px(chk.x, d - 1)
        return x, y + 0.24 * S
    if chk.x < 0:
        x, y = px(0, chk.y)
        return x - 0.24 * S, y
    x, y = px(d - 1, chk.y)
    return x + 0.24 * S, y


def render(mem: Memory, view: str, lit: set[int], frame_x: set[int], faults_here: list, fix: set[int] = frozenset(),
           residual: set[int] = frozenset()) -> str:
    """
    view:        "Z" or "X": which kind of check is being shown lit
    lit:         check ids with an alarm (detector flipped) in this round
    frame_x:     data qubits carrying an X error at the start of this round (earlier faults, hooks...)
    faults_here: (location, Pauli) faults the player placed in this round
    fix:         data qubits the decoder flipped (shown after Submit)
    residual:    error + fix: if this crosses the board, the logical qubit is lost
    """
    code = mem.code
    w, h = board.size(code)
    parts = [f'<rect x="0" y="0" width="{w}" height="{h}" fill="transparent"/>']

    dots = []
    for chk in sorted(code.checks, key=lambda c: c.id in lit):
        kx = chk.kind == "X"
        on = chk.id in lit and chk.kind == view
        dim = chk.kind != view
        if on:
            fill, stroke, dot = board.X_LIT if kx else board.Z_LIT
            attrs = f'fill="{fill}" stroke="{stroke}" stroke-width="2.5" class="lit" data-k="{"x" if kx else "z"}"'
        else:
            fill, stroke = board.X_QUIET if kx else board.Z_QUIET
            attrs = f'fill="{fill}" stroke="{stroke}" stroke-width="1.5"' + (' opacity=".55"' if dim else "")
        shape, (dx, dy) = board._check_shape(code, chk, attrs)
        parts.append(shape)
        if on:
            dots.append(f'<ellipse cx="{dx:.1f}" cy="{dy:.1f}" rx="7" ry="7" fill="{dot}" class="defect"/>')
    parts.extend(dots)

    # faults on checks: mid-CNOT (with hook footprint) and measurement flips
    for key, pauli in faults_here:
        if key[0] not in ("cnot", "meas"):
            continue
        chk = code.checks[key[2]]
        cx, cy = _check_center(code, chk)
        if key[0] == "meas":
            parts.append(f'<rect x="{cx - 24:.1f}" y="{cy - 13:.1f}" width="48" height="26" rx="6" fill="#0A0F17" '
                         f'stroke="{AMBER}" stroke-width="2" stroke-dasharray="4 3"/>')
            parts.append(f'<text x="{cx:.1f}" y="{cy + 5:.1f}" text-anchor="middle" font-size="13" font-weight="700" '
                         f'fill="{AMBER}" font-family="{FONT}">FLIP</text>')
            continue
        foot = mem.hook_footprint(key, pauli)
        if foot:
            xs = [px(*code.data_xy[q])[0] for q in foot]
            ys = [px(*code.data_xy[q])[1] for q in foot]
            pad = 0.2 * S
            parts.append(f'<rect x="{min(xs) - pad:.1f}" y="{min(ys) - pad:.1f}" width="{max(xs) - min(xs) + 2 * pad:.1f}" '
                         f'height="{max(ys) - min(ys) + 2 * pad:.1f}" rx="{pad:.1f}" fill="none" stroke="{AMBER}" '
                         f'stroke-width="2.5"/>')
            if len(foot) >= 2:
                parts.append(f'<text x="{max(xs) + pad + 8:.1f}" y="{min(ys) - pad + 14:.1f}" font-size="14" '
                             f'font-weight="700" fill="{AMBER}" font-family="{FONT}">HOOK</text>')
        parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="13" fill="#0A0F17" stroke="{AMBER}" stroke-width="2.5"/>')
        parts.append(f'<text x="{cx:.1f}" y="{cy + 5:.1f}" text-anchor="middle" font-size="14" font-weight="700" '
                     f'fill="{AMBER}" font-family="{FONT}">{pauli}{key[3]}</text>')

    # the logical chain left behind (error + fix), after Submit
    for q in residual:
        x, y = px(*code.data_xy[q])
        parts.append(f'<rect x="{x - 0.3 * S:.1f}" y="{y - 0.3 * S:.1f}" width="{0.6 * S:.1f}" height="{0.6 * S:.1f}" '
                     f'rx="10" fill="none" stroke="{AMBER}" stroke-width="1.6" stroke-dasharray="5 4" opacity=".9"/>')

    # data qubits
    placed = {key[2]: (key, pauli) for key, pauli in faults_here if key[0] in ("data", "idle")}
    for q, (cx, cy) in enumerate(code.data_xy):
        x, y = px(cx, cy)
        if q in placed:
            key, pauli = placed[q]
            stroke = "#FFFFFF" if key[0] == "data" else AMBER_SOFT
            dash = '' if key[0] == "data" else ' stroke-dasharray="4 3"'
            parts.append(f'<circle cx="{x}" cy="{y}" r="{0.17 * S:.1f}" fill="{AMBER}" stroke="{stroke}" '
                         f'stroke-opacity=".7" stroke-width="2"{dash} class="qmark"/>')
            parts.append(f'<text x="{x}" y="{y + 7:.1f}" text-anchor="middle" font-size="19" font-weight="700" '
                         f'fill="#0A0F17" font-family="{FONT}">{pauli}</text>')
            if key[0] == "idle":
                parts.append(f'<text x="{x}" y="{y + 0.36 * S:.1f}" text-anchor="middle" font-size="11" '
                             f'fill="{AMBER_SOFT}" font-family="{FONT}">idle</text>')
        elif q in frame_x:
            parts.append(f'<circle cx="{x}" cy="{y}" r="{0.12 * S:.1f}" fill="{AMBER}" stroke="{AMBER_SOFT}" '
                         f'stroke-width="2.5"/>')
        else:
            parts.append(f'<circle cx="{x}" cy="{y}" r="{0.12 * S:.1f}" fill="{board.BG}" stroke="{board.QUBIT_RING}" '
                         f'stroke-width="2.5"/>')
        if q in fix:
            parts.append(f'<circle cx="{x}" cy="{y}" r="{0.21 * S:.1f}" fill="none" stroke="{CYAN}" stroke-width="3"/>')
    return "".join(parts)
