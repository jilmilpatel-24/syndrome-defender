"""Draws the surface-code board as an SVG picture (a string), and finds which qubit was clicked.

Picture layout (distance d):
    data qubit (row r, col c) sits at pixel (M + c*S, M + r*S), row 0 on top
    bulk checks  = rounded squares between 4 qubits
    edge checks  = half discs bulging out of the board, between 2 qubits
Colours: amber = Z-check (sees X errors), blue = X-check (sees Z errors). Lit checks pulse (CSS class "lit").
"""

from __future__ import annotations

from ..surface_code import SurfaceCode

S = 110  # pixels between neighbouring qubits
M = 90   # margin around the grid (room for the half discs)

# ---- colours (same as the Unity version) ----------------------------------
BG = "#0E1320"
X_OFF, X_ON = "#19294A", "#4F9DFF"
Z_OFF, Z_ON = "#3A2A16", "#FFB23F"
QUBIT = "#DCE3F0"
MARK = {"X": "#FF6B6B", "Z": "#B57BFF", "Y": "#4ADE80"}
TRUE_ERROR = "#FF3B5C"
DECODER = "#22D3EE"
DIM = "#9AA4B8"

CSS = """
.lit { animation: sd-pulse 1.1s ease-in-out infinite; }
@keyframes sd-pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.55; } }
"""


def size(code: SurfaceCode) -> tuple[int, int]:
    w = (code.distance - 1) * S + 2 * M
    return w, w


def px(x: float, y: float) -> tuple[float, float]:
    return M + x * S, M + y * S


def qubit_at(code: SurfaceCode, x: float, y: float) -> int | None:
    """Qubit under a click at picture coordinates (x, y), or None."""
    best, best_d2 = None, (0.35 * S) ** 2
    for q, (cx, cy) in enumerate(code.data_xy):
        qx, qy = px(cx, cy)
        d2 = (qx - x) ** 2 + (qy - y) ** 2
        if d2 < best_d2:
            best, best_d2 = q, d2
    return best


def _check_shape(code: SurfaceCode, chk, fill: str, extra: str) -> str:
    d = code.distance
    h = S / 2
    if len(chk.qubits) == 4:  # bulk: square between 4 qubits
        cx, cy = px(chk.x, chk.y)
        a = S * 0.97
        return (f'<rect x="{cx - a / 2:.1f}" y="{cy - a / 2:.1f}" width="{a:.1f}" height="{a:.1f}" '
                f'rx="10" fill="{fill}" {extra}/>')
    # boundary: half disc on the edge, bulging outward
    if chk.y < 0:                      # top edge
        cx, cy = px(chk.x, 0)
        path = f"M{cx - h} {cy} A{h} {h} 0 0 1 {cx + h} {cy} Z"
    elif chk.y > d - 1:                # bottom edge
        cx, cy = px(chk.x, d - 1)
        path = f"M{cx - h} {cy} A{h} {h} 0 0 0 {cx + h} {cy} Z"
    elif chk.x < 0:                    # left edge
        cx, cy = px(0, chk.y)
        path = f"M{cx} {cy - h} A{h} {h} 0 0 0 {cx} {cy + h} Z"
    else:                              # right edge
        cx, cy = px(d - 1, chk.y)
        path = f"M{cx} {cy - h} A{h} {h} 0 0 1 {cx} {cy + h} Z"
    return f'<path d="{path}" fill="{fill}" {extra}/>'


def render(
    code: SurfaceCode,
    lit: set[int],
    marks: dict[int, str],
    reveal_truth: list[str] | None = None,
    reveal_decoder: dict[int, str] | None = None,
) -> str:
    """SVG content for the board.

    lit:            check ids that glow
    marks:          qubit -> "X" | "Z" | "Y" (the player's corrections)
    reveal_truth:   after Submit, label per qubit ("I", "X", "Z", "Y") of the REAL error
    reveal_decoder: after Submit, qubit -> letter the decoder applied
    """
    w, h = size(code)
    parts = [f'<rect x="0" y="0" width="{w}" height="{h}" fill="{BG}"/>']

    for chk in code.checks:
        on = chk.id in lit
        if chk.kind == "X":
            fill = X_ON if on else X_OFF
        else:
            fill = Z_ON if on else Z_OFF
        parts.append(_check_shape(code, chk, fill, 'class="lit"' if on else ""))

    r = 0.21 * S
    for q, (cx, cy) in enumerate(code.data_xy):
        x, y = px(cx, cy)
        m = marks.get(q, "")
        parts.append(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{MARK.get(m, QUBIT)}"/>')
        if m:
            parts.append(f'<text x="{x}" y="{y + 0.5 * r:.1f}" text-anchor="middle" font-size="{r * 1.5:.0f}" '
                         f'font-weight="700" fill="white" font-family="sans-serif">{m}</text>')
        # qubit number, small, bottom-left
        parts.append(f'<text x="{x - 0.33 * S:.1f}" y="{y + 0.38 * S:.1f}" text-anchor="middle" font-size="13" '
                     f'fill="{DIM}" font-family="sans-serif">{q}</text>')

        if reveal_truth is not None and reveal_truth[q] != "I":
            parts.append(f'<circle cx="{x}" cy="{y}" r="{r * 1.45:.1f}" fill="none" stroke="{TRUE_ERROR}" stroke-width="6"/>')
            parts.append(f'<text x="{x - 0.38 * S:.1f}" y="{y - 0.26 * S:.1f}" text-anchor="middle" font-size="22" '
                         f'font-weight="700" fill="{TRUE_ERROR}" font-family="sans-serif">{reveal_truth[q]}</text>')
        if reveal_decoder and q in reveal_decoder:
            bx, by = x + 0.27 * S, y - 0.27 * S
            parts.append(f'<circle cx="{bx:.1f}" cy="{by:.1f}" r="{0.13 * S:.1f}" fill="{DECODER}"/>')
            parts.append(f'<text x="{bx:.1f}" y="{by + 6:.1f}" text-anchor="middle" font-size="17" font-weight="700" '
                         f'fill="{BG}" font-family="sans-serif">{reveal_decoder[q]}</text>')

    return "".join(parts)
