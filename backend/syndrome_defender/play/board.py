"""Draws the surface-code board as an SVG picture (a string), and finds which qubit was clicked.

Picture layout (distance d):
    data qubit (row r, col c) sits at pixel (M + c*S, M + r*S), row 0 on top
    bulk checks  = rounded squares between 4 qubits
    edge checks  = half discs bulging out of the board, between 2 qubits
Colours: amber = Z-check (sees X errors), blue = X-check (sees Z errors).
A lit check gets a bright outline, a soft glow and a pulsing "defect" dot in its middle.
"""

from __future__ import annotations

from ..surface_code import SurfaceCode

S = 110  # pixels between neighbouring qubits
M = 90   # margin around the grid (room for the half discs)

# ---- colours ----------------------------------------------------------------
BG = "#0A0F17"
# (fill, outline) when quiet, (fill, outline, dot) when lit
X_QUIET = ("#0F1F33", "#1D3654")
Z_QUIET = ("#1E170C", "#3B2C13")
X_LIT = ("#1D5296", "#5AA9FF", "#BFDDFF")
Z_LIT = ("#9A5F0D", "#FBBF24", "#FFE3A3")
X_ON, Z_ON = X_LIT[1], Z_LIT[1]  # the colour people call "blue" / "amber" in the text

QUBIT_RING = "#C3CCD9"
MARK = {"X": "#F87171", "Z": "#A78BFA", "Y": "#34D399"}
TRUE_ERROR = "#FB7185"
DECODER = "#38BDF8"
LIAR = "#E879F9"   # a check whose reading was wrong (Level 7, faulty sensors)
DIM = "#5B6779"
FONT = "'JetBrains Mono', Consolas, monospace"

CSS = f"""
.sd-board svg {{ cursor: pointer; }}
.lit {{ animation: sd-glow 1.6s ease-in-out infinite; }}
.lit[data-k="x"] {{ --glow: rgba(90,169,255,.55); }}
.lit[data-k="z"] {{ --glow: rgba(251,191,36,.55); }}
@keyframes sd-glow {{
  0%, 100% {{ filter: drop-shadow(0 0 3px var(--glow)); }}
  50%      {{ filter: drop-shadow(0 0 12px var(--glow)); }}
}}
.defect {{ animation: sd-dot 1.6s ease-in-out infinite; transform-box: fill-box; transform-origin: center; }}
@keyframes sd-dot {{ 0%, 100% {{ opacity: 1; transform: scale(1); }} 50% {{ opacity: .55; transform: scale(.7); }} }}
.hint {{ animation: sd-hint 1.2s ease-in-out infinite; }}
@keyframes sd-hint {{ 0%, 100% {{ opacity: 1; }} 50% {{ opacity: .35; }} }}
.qmark {{ filter: drop-shadow(0 0 6px rgba(255,255,255,.18)); }}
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


def _check_shape(code: SurfaceCode, chk, attrs: str) -> tuple[str, tuple[float, float]]:
    """SVG for one check, plus the point where its 'defect' dot goes."""
    d = code.distance
    h = S / 2 - 3
    if len(chk.qubits) == 4:  # bulk: square between 4 qubits
        cx, cy = px(chk.x, chk.y)
        a = S - 6
        return (f'<rect x="{cx - a / 2:.1f}" y="{cy - a / 2:.1f}" width="{a:.1f}" height="{a:.1f}" rx="8" {attrs}/>',
                (cx, cy))
    # boundary: half disc on the edge, bulging outward
    if chk.y < 0:                      # top edge
        cx, cy = px(chk.x, 0)
        path, dot = f"M{cx - h} {cy} A{h} {h} 0 0 1 {cx + h} {cy} Z", (cx, cy - 0.22 * S)
    elif chk.y > d - 1:                # bottom edge
        cx, cy = px(chk.x, d - 1)
        path, dot = f"M{cx - h} {cy} A{h} {h} 0 0 0 {cx + h} {cy} Z", (cx, cy + 0.22 * S)
    elif chk.x < 0:                    # left edge
        cx, cy = px(0, chk.y)
        path, dot = f"M{cx} {cy - h} A{h} {h} 0 0 0 {cx} {cy + h} Z", (cx - 0.22 * S, cy)
    else:                              # right edge
        cx, cy = px(d - 1, chk.y)
        path, dot = f"M{cx} {cy - h} A{h} {h} 0 0 1 {cx} {cy + h} Z", (cx + 0.22 * S, cy)
    return f'<path d="{path}" {attrs}/>', dot


def render(
    code: SurfaceCode,
    lit: set[int],
    marks: dict[int, str],
    reveal_truth: list[str] | None = None,
    reveal_decoder: dict[int, str] | None = None,
    hints: dict[int, str] | None = None,
    liars: dict[int, str] | None = None,
) -> str:
    """SVG content for the board.

    lit:            check ids that glow
    marks:          qubit -> "X" | "Z" | "Y" (the player's corrections)
    reveal_truth:   after Submit, label per qubit ("I", "X", "Z", "Y") of the REAL error
    reveal_decoder: after Submit, qubit -> letter the decoder applied
    hints:          qubit -> ring colour, for the Hint button ("look here")
    liars:          after Submit with faulty sensors, check id -> "fake" (lit, but no error there) or
                    "missed" (an error was there, but the check read dark)
    """
    w, h = size(code)
    parts = [f'<rect x="0" y="0" width="{w}" height="{h}" fill="transparent"/>']

    # quiet checks first, lit ones on top so their glow isn't covered
    dots = []
    for chk in sorted(code.checks, key=lambda c: c.id in lit):
        on = chk.id in lit
        kx = chk.kind == "X"
        if on:
            fill, stroke, dot = X_LIT if kx else Z_LIT
            attrs = f'fill="{fill}" stroke="{stroke}" stroke-width="2.5" class="lit" data-k="{"x" if kx else "z"}"'
        else:
            fill, stroke = X_QUIET if kx else Z_QUIET
            attrs = f'fill="{fill}" stroke="{stroke}" stroke-width="1.5"'
        shape, (dx, dy) = _check_shape(code, chk, attrs)
        parts.append(shape)
        if on:
            dots.append(f'<ellipse cx="{dx:.1f}" cy="{dy:.1f}" rx="7" ry="7" fill="{dot}" class="defect"/>')
    parts.extend(dots)

    for chk in code.checks:
        kind = (liars or {}).get(chk.id)
        if not kind:
            continue
        shape, (dx, dy) = _check_shape(code, chk, f'fill="none" stroke="{LIAR}" stroke-width="3.5" '
                                                  f'stroke-dasharray="8 6" class="liar"')
        parts.append(shape)
        ty = dy + (22 if kind == "missed" else 5)  # a missed check still shows its real dot; keep clear of it
        parts.append(f'<text x="{dx:.1f}" y="{ty:.1f}" text-anchor="middle" font-size="13" font-weight="700" '
                     f'fill="{LIAR}" font-family="{FONT}" letter-spacing="1">{kind.upper()}</text>')

    r = 0.12 * S
    for q, (cx, cy) in enumerate(code.data_xy):
        x, y = px(cx, cy)
        m = marks.get(q, "")

        if hints and q in hints:
            parts.append(f'<circle cx="{x}" cy="{y}" r="{0.25 * S:.1f}" fill="none" stroke="{hints[q]}" '
                         f'stroke-width="3" stroke-dasharray="3 5" stroke-linecap="round" class="hint"/>')

        if reveal_truth is not None and reveal_truth[q] != "I":
            # the real error: dashed red ring + its letter
            parts.append(f'<circle cx="{x}" cy="{y}" r="{0.27 * S:.1f}" fill="none" stroke="{TRUE_ERROR}" '
                         f'stroke-width="2.5" stroke-dasharray="6 4"/>')
            parts.append(f'<text x="{x - 0.3 * S:.1f}" y="{y - 0.24 * S:.1f}" text-anchor="middle" font-size="17" '
                         f'font-weight="700" fill="{TRUE_ERROR}" font-family="{FONT}">{reveal_truth[q]}</text>')

        if m:
            rm = 0.17 * S
            parts.append(f'<circle cx="{x}" cy="{y}" r="{rm:.1f}" fill="{MARK[m]}" stroke="#FFFFFF" '
                         f'stroke-opacity=".55" stroke-width="2" class="qmark"/>')
            parts.append(f'<text x="{x}" y="{y + 7:.1f}" text-anchor="middle" font-size="20" font-weight="700" '
                         f'fill="{BG}" font-family="{FONT}">{m}</text>')
        else:
            parts.append(f'<circle cx="{x}" cy="{y}" r="{r:.1f}" fill="{BG}" stroke="{QUBIT_RING}" stroke-width="2.5"/>')

        if reveal_decoder and q in reveal_decoder:
            bx, by = x + 0.24 * S, y - 0.24 * S
            parts.append(f'<circle cx="{bx:.1f}" cy="{by:.1f}" r="{0.11 * S:.1f}" fill="{DECODER}" '
                         f'stroke="{BG}" stroke-width="2.5"/>')
            parts.append(f'<text x="{bx:.1f}" y="{by + 5:.1f}" text-anchor="middle" font-size="14" font-weight="700" '
                         f'fill="{BG}" font-family="{FONT}">{reveal_decoder[q]}</text>')

    return "".join(parts)
