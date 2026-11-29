"""Syndrome Defender, the game itself, written in Python with NiceGUI (it shows up as a web page).

Screens:
    menu   -> pick a level, pick your rival decoder, or open the Threshold Lab
    game   -> 5 rounds per level: read the lit checks, mark corrections, submit, see the reveal
    lab    -> charts: the threshold (bit-flip noise) and basic vs smart decoder (X/Y/Z noise)

All the physics lives in the existing backend modules (game.py, noise.py, decoder.py, surface_code.py):
this file only draws things and reacts to clicks.
"""

from __future__ import annotations

import math
import threading
import time

from nicegui import app, run, ui

from .. import adversary as adv
from .. import game
from .. import transfer
from ..surface_code import build
from . import board
from .adversary_view import AdversaryView

ROUNDS_PER_LEVEL = 5
PHYSICAL_RATES = [0.02, 0.04, 0.06, 0.08, 0.10, 0.12, 0.14, 0.16]
LAB_BITFLIP = dict(distances=[3, 5, 7], ps=PHYSICAL_RATES, mode="bitflip", shots=20000, decoders=["basic"])
LAB_MIXED = dict(distances=[3, 5, 7], ps=PHYSICAL_RATES, mode="depolarizing", shots=3000, decoders=["basic", "smart"])

# colours for text (same palette as the board)
GOOD, BAD, WARN, CYAN, DIM, AMBER = "#34D399", "#F87171", "#FBBF24", "#38BDF8", "#8B97A8", "#F5A524"
DIST_COLOR = {3: "#F5A524", 5: "#5AA9FF", 7: "#34D399"}
NOISE_NAME = {"bitflip": "X (bit-flip)", "phaseflip": "Z (phase-flip)", "depolarizing": "X, Y and Z"}
NOISE_SHORT = {"bitflip": "X noise", "phaseflip": "Z noise", "depolarizing": "X/Y/Z noise"}

FONTS = ('<link rel="preconnect" href="https://fonts.googleapis.com">'
         '<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&'
         'family=JetBrains+Mono:wght@400;500;600;700&family=Space+Grotesk:wght@500;600;700&display=swap" '
         'rel="stylesheet">')

LOGO = ('<svg width="30" height="30" viewBox="0 0 32 32"><path d="M16 2.5 28 9.25v13.5L16 29.5 4 22.75V9.25z" '
        'fill="none" stroke="#F5A524" stroke-width="2.4" stroke-linejoin="round"/>'
        '<circle cx="16" cy="16" r="4.2" fill="#F5A524"/></svg>')

PAGE_CSS = board.CSS + """
:root {
  --bg: #0A0F17; --panel: #111823; --panel2: #161F2C; --line: #222D3E; --line2: #2C3A4F;
  --text: #E6EDF6; --dim: #8B97A8; --faint: #5B6779;
  --amber: #F5A524; --cyan: #38BDF8; --good: #34D399; --bad: #F87171;
}
body, .q-page, .q-layout, .nicegui-content { background: var(--bg) !important; }
body { color: var(--text); font-family: 'Inter', 'Segoe UI', system-ui, sans-serif; -webkit-font-smoothing: antialiased; }
.nicegui-content { padding: 0 !important; gap: 0 !important; }
.sd-display { font-family: 'Space Grotesk', 'Segoe UI', system-ui, sans-serif; }
.sd-mono { font-family: 'JetBrains Mono', Consolas, monospace; }
.sd-dim { color: var(--dim); }
.sd-faint { color: var(--faint); }

/* top bar */
.sd-top { width: 100%; display: flex; align-items: center; justify-content: space-between; gap: 16px;
          padding: 10px 24px; border-bottom: 1px solid var(--line); background: rgba(10,15,23,.85);
          position: sticky; top: 0; z-index: 10; backdrop-filter: blur(8px); }
.sd-brand { font-family: 'Space Grotesk', sans-serif; font-weight: 700; font-size: 17px; letter-spacing: .14em; color: var(--text); }
.sd-sep { width: 1px; height: 22px; background: var(--line2); }
.sd-sub { color: var(--dim); font-size: 13px; }
.sd-main { width: 100%; max-width: 1220px; margin: 0 auto; padding: 20px 24px 32px; }

/* pills, chips, cards */
.sd-pill { font-family: 'JetBrains Mono', monospace; font-size: 11.5px; padding: 5px 11px; border-radius: 999px;
           border: 1px solid var(--line2); background: var(--panel); color: var(--text); white-space: nowrap; }
.sd-rounds { display: flex; align-items: center; gap: 4px; padding: 3px 4px 3px 11px; border-radius: 999px;
             border: 1px solid var(--line); background: #111823; }
.sd-rounds .lbl { font-family: 'JetBrains Mono', monospace; font-size: 11px; color: var(--dim); margin-right: 4px; }
.sd-rounds .q-btn { min-height: 24px !important; min-width: 26px !important; padding: 0 !important; border-radius: 999px !important;
                    font-family: 'JetBrains Mono', monospace; font-size: 11.5px; font-weight: 600;
                    color: var(--dim) !important; background: transparent !important; border: 1px solid transparent; }
.sd-rounds .q-btn.done { color: #E6EDF6 !important; border-color: #2C3A4F; }
.sd-rounds .q-btn.done:hover { border-color: #38BDF8; }
.sd-rounds .q-btn.cur { color: var(--amber) !important; border-color: rgba(245,165,36,.7); background: rgba(245,165,36,.12) !important; }
.sd-rounds .q-btn.view { color: #38BDF8 !important; border-color: #38BDF8; background: rgba(56,189,248,.12) !important; }
.sd-rounds .q-btn.locked { opacity: .35; cursor: not-allowed; }
.sd-pill.amber { color: var(--amber); border-color: rgba(245,165,36,.5); background: rgba(245,165,36,.09); }
.sd-chip { font-family: 'JetBrains Mono', monospace; font-size: 10.5px; padding: 2px 7px; border-radius: 6px;
           background: #1A2433; color: var(--dim); white-space: nowrap; }
.sd-card { background: var(--panel); border: 1px solid var(--line); border-radius: 14px; }
.sd-card-title { font-size: 12.5px; color: var(--dim); margin-bottom: 10px; }
.sd-kicker { font-family: 'JetBrains Mono', monospace; font-size: 11px; letter-spacing: .12em; color: var(--amber); }

/* buttons */
.sd-btn { border-radius: 10px !important; font-weight: 600 !important; font-size: 13.5px !important;
          min-height: 42px; letter-spacing: 0 !important; text-transform: none !important; }
.sd-btn .q-focus-helper { display: none; }
.sd-btn.primary { background: var(--amber) !important; color: #170F02 !important; }
.sd-btn.primary:hover { background: #FFB83D !important; }
.sd-btn.ghost { background: var(--panel) !important; color: var(--text) !important; border: 1px solid var(--line2); }
.sd-btn.ghost:hover { border-color: #3B4C66; background: var(--panel2) !important; }
.sd-btn.small { min-height: 32px; font-size: 12.5px !important; padding: 0 14px !important; }
.sd-btn.disabled, .sd-btn[disabled] { opacity: .4 !important; }

/* level cards */
.sd-level { padding: 14px 15px 13px; cursor: pointer; transition: border-color .15s, transform .15s, background .15s; }
.sd-level:hover { border-color: rgba(245,165,36,.65); background: #131C29; transform: translateY(-2px); }
.sd-level-name { font-family: 'Space Grotesk', sans-serif; font-weight: 600; font-size: 17px; color: var(--text); margin: 4px 0 4px; }
.sd-level-lesson { font-size: 12.5px; line-height: 1.45; color: var(--dim); }
.sd-level.lab { background: linear-gradient(135deg, rgba(245,165,36,.13), rgba(245,165,36,.03)); border-color: rgba(245,165,36,.4); }

/* status card */
.sd-status { border-radius: 14px; padding: 15px 17px; border: 1px solid var(--line); background: var(--panel); }
.sd-status.good { background: rgba(52,211,153,.08); border-color: rgba(52,211,153,.5); }
.sd-status.bad  { background: rgba(248,113,113,.08); border-color: rgba(248,113,113,.5); }
.sd-status.warn { background: rgba(245,165,36,.09); border-color: rgba(245,165,36,.55); }
.sd-status-title { font-family: 'Space Grotesk', sans-serif; font-weight: 700; font-size: 18px; margin-bottom: 6px; }
.sd-body { font-size: 13px; line-height: 1.5; color: #D3DBE6; }
.sd-body b { color: var(--text); }

/* rows and bars */
.sd-row { display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 4px 0; font-size: 12.5px; }
.sd-row .v { font-family: 'JetBrains Mono', monospace; font-size: 11.5px; text-align: right; }
.sd-bar { height: 7px; border-radius: 99px; background: #1C2635; overflow: hidden; margin: 5px 0 10px; }
.sd-bar > div { height: 100%; border-radius: 99px; transition: width .4s; }

/* segmented toggle */
.sd-seg { display: flex; gap: 4px; padding: 4px; border-radius: 11px; background: #0C121B; border: 1px solid var(--line); }
.sd-seg .q-btn { flex: 1; white-space: nowrap; padding: 0 16px; border-radius: 8px !important; min-height: 34px; font-size: 13px; font-weight: 600; text-transform: none;
                 color: var(--dim) !important; background: transparent !important; }
.sd-seg .q-btn.on { background: var(--panel2) !important; color: var(--text) !important; box-shadow: inset 0 0 0 1px var(--line2); }

/* Timed mode: the hidden word */
.sd-word { display: flex; gap: 8px; justify-content: center; }
.sd-word span { width: 40px; height: 48px; display: inline-flex; align-items: center; justify-content: center;
                border-radius: 10px; border: 1px solid var(--line2); background: #0C121B;
                font-family: 'Space Grotesk', sans-serif; font-weight: 700; font-size: 24px; color: var(--faint); }
.sd-word span.ok  { color: #34D399; border-color: rgba(52,211,153,.6); background: rgba(52,211,153,.08); }
.sd-word span.bad { color: #F87171; border-color: rgba(248,113,113,.6); background: rgba(248,113,113,.08);
                    animation: sd-glitch .5s steps(2) 2; }
.sd-word span.cur { color: var(--amber); border-color: rgba(245,165,36,.8); box-shadow: 0 0 12px rgba(245,165,36,.25); }
@keyframes sd-glitch { 0% { transform: translateX(-2px); } 50% { transform: translateX(2px); } 100% { transform: none; } }
.sd-timer { position: relative; width: 92px; height: 92px; flex-shrink: 0; }
.sd-timer svg { position: absolute; inset: 0; }
.sd-timer .n { position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center;
               justify-content: center; font-family: 'Space Grotesk', sans-serif; font-weight: 700;
               font-size: 40px; line-height: 1; }
.sd-timer .n small { font-family: 'JetBrains Mono', monospace; font-size: 10px; font-weight: 500;
                     letter-spacing: .08em; color: var(--dim); margin-top: 3px; }
.sd-timer.danger { filter: drop-shadow(0 0 10px rgba(248,113,113,.65)); }

/* board legend */
.sd-legend { display: flex; flex-wrap: wrap; gap: 6px 16px; font-family: 'JetBrains Mono', monospace; font-size: 11px; color: var(--dim); }
.sd-legend span { display: inline-flex; align-items: center; gap: 7px; }
.sd-sw { width: 12px; height: 12px; border-radius: 3px; display: inline-block; }
.sd-dot { width: 11px; height: 11px; border-radius: 99px; display: inline-block; }
"""


def c(color: str, text: str) -> str:
    """Coloured text snippet for ui.html."""
    return f'<span style="color:{color}">{text}</span>'


def btn(text: str, on_click, kind: str = "ghost", extra: str = "") -> ui.button:
    return ui.button(text, on_click=on_click, color=None).props("flat no-caps").classes(f"sd-btn {kind} {extra}")


HOOK_PS = [0.001, 0.002, 0.003, 0.004, 0.006, 0.008, 0.010]


def hook_lab_data() -> dict:
    """Logical error rate vs physical error rate, circuit-level noise, N-order vs Z-order (Monte Carlo)."""
    curves = []
    for d in (3, 5):
        for s in ("N", "Z"):
            curves.append({"distance": d, "schedule": s,
                           "rate": [adv.logical_error_rate(d, s, p, shots=20000) for p in HOOK_PS]})
    return {"ps": HOOK_PS, "curves": curves, "shots": 20000,
            "eff": {f"{d}{s}": adv.effective_distance(d, s) for d in (3, 5) for s in "NZ"}}


_hook_cache: dict = {}


def hook_lab_cached() -> dict:
    if "data" not in _hook_cache:
        _hook_cache["data"] = hook_lab_data()
    return _hook_cache["data"]


def transfer_lab_data() -> dict:
    """Attack-transfer heatmap (RL Noise vs every decoder) and the correlated decoder before/after the bug fix."""
    m = transfer.transfer_matrix(5, "N")
    fix = {}
    for dec in ("correlated_v1", "correlated", "mwpm"):
        fix[dec] = {f"{s}{p}": adv.logical_error_rate(5, s, p, shots=20000, decoder=dec)
                    for s in ("Z", "N") for p in (0.004, 0.008)}
    bug = [(("cnot", 3, 16, 2), "Y"), (("cnot", 3, 20, 2), "Z")]
    return {"N": m, "fix": fix,
            "bug_beats": {dec: adv.judge(5, "Z", dec, bug)["noise_wins"] for dec in ("correlated_v1", "correlated")}}


_transfer_cache: dict = {}
_transfer_lock = threading.Lock()


def transfer_lab_cached() -> dict:
    with _transfer_lock:
        if "data" not in _transfer_cache:
            _transfer_cache["data"] = transfer_lab_data()
    return _transfer_cache["data"]


def _warm_lab_cache() -> None:
    """Compute the Threshold Lab charts and the Adversary circuits once in the background."""
    for d in (3, 5):
        for s in ("N", "Z"):
            adv.model(d, s)
            adv.effective_distance(d, s)
    for preset in (LAB_BITFLIP, LAB_MIXED):
        game.threshold(**preset)
    hook_lab_cached()
    transfer_lab_cached()


app.on_startup(lambda: threading.Thread(target=_warm_lab_cache, daemon=True).start())


def _mini(code, lit, marks=None, truth=None, caption: str = "") -> str:
    """A small, non-clickable board picture for the tutorial."""
    w, h = board.size(code)
    inner = board.render(code, set(lit), marks or {}, truth)
    cap = (f'<div class="sd-mono sd-dim" style="font-size:11px;text-align:center;margin-top:4px">{caption}</div>'
           if caption else "")
    return (f'<div><svg viewBox="0 0 {w} {h}" width="210" height="210" xmlns="http://www.w3.org/2000/svg" '
            f'style="background:#0C121B;border-radius:12px">{inner}</svg>{cap}</div>')


def tutorial_pages() -> list[tuple[str, str, str, str]]:
    """(kicker, title, text, picture) for each page of the 60-second tutorial."""
    import numpy as np

    code = build(3)
    n = code.num_data
    zero = np.zeros(n, dtype=np.uint8)

    def xs(*qs):
        v = zero.copy()
        v[list(qs)] = 1
        return v

    def lit_x(*qs):
        return code.lit_checks(xs(*qs), zero)

    def truth(**labels):
        t = ["I"] * n
        for q, lab in labels.items():
            t[int(q[1:])] = lab
        return t

    centre = 4
    edge = next(q for q in range(n) if len(lit_x(q)) == 1)
    pair = next((a, b) for a in range(n) for b in range(a + 1, n)
                if 0 < len(lit_x(a, b)) < len(lit_x(a)) + len(lit_x(b)))
    y_lit = code.lit_checks(xs(centre), xs(centre))
    swatch_a = f'<b style="color:{board.Z_ON}">amber</b>'
    swatch_b = f'<b style="color:{board.X_ON}">blue</b>'
    return [
        ("1 / 6 · THE BOARD", "Hidden qubits, glowing checks",
         "The circles are <b>qubits</b>. Noise secretly flips some of them. You can't look at a qubit (that "
         f"would destroy the quantum data), but the coloured tiles are <b>checks</b> that you can read.<br><br>"
         f"Here noise flipped the middle qubit (red ring), so the two {swatch_a} checks touching it light up. "
         "<b>In the game the red ring stays hidden</b> until you submit.",
         _mini(code, lit_x(centre), truth=truth(**{f"q{centre}": "X"}), caption="one flip → two alarms")),
        ("2 / 6 · RULE ONE", "An error lights the checks around it",
         "A flipped qubit lights every check of the matching colour that touches it. In the middle that's "
         "<b>two</b> checks.<br><br>On the <b>edge</b> a qubit may touch only <b>one</b>. So a single lit check "
         "on its own usually means: an error between that check and the edge of the board.",
         _mini(code, lit_x(edge), truth=truth(**{f"q{edge}": "X"}), caption="edge flip → one alarm")),
        ("3 / 6 · RULE TWO", "Two errors can hide each other",
         "Two flips on the same check <b>cancel out</b>: that check stays dark. So the lit checks show where "
         "chains of errors <b>end</b>, not every qubit that broke.<br><br>That's why you can never be 100% sure. "
         "You're a detective with partial clues.",
         _mini(code, lit_x(*pair), truth=truth(**{f"q{pair[0]}": "X", f"q{pair[1]}": "X"}),
               caption="two flips → the shared check stays dark")),
        ("4 / 6 · THE STRATEGY", "Guess the story with the fewest errors",
         "Many stories explain the same alarms. Errors are rare, so the story with the <b>fewest flips</b> is "
         "by far the most likely (at 12% noise, 1 flip is about 50× more likely than 3).<br><br>"
         "<b>Click</b> a qubit to mark a fix. When your marks explain every alarm, the checks go dark. Then "
         "<b>Submit</b> (Space).<br><br>A fix on a different qubit can still win: what matters is that the "
         "data doesn't flip, not that you hit the exact qubit.",
         _mini(code, lit_x(centre), caption="the alarms")
         + _mini(code, [], marks={centre: "X"}, caption="your mark → all dark")),
        ("5 / 6 · COLOURS", "Amber sees X, blue sees Z, both means Y",
         f"{swatch_a} checks catch <b>bit-flips (X)</b>. {swatch_b} checks catch <b>phase-flips (Z)</b>.<br><br>"
         "A <b>Y</b> error is both at once, so it lights <b>both colours</b> around one qubit. Click a qubit "
         "repeatedly to cycle X → Z → Y. Spotting Y errors earns <b>+25</b> each, and the basic decoder can't "
         "connect the two colours, so it's how you beat it.",
         _mini(code, y_lit, truth=truth(**{f"q{centre}": "Y"}), caption="a Y error lights both colours")),
        ("6 / 6 · SCORING", "Fast, in a row, without help",
         '<div class="sd-row"><span>Qubit saved</span><span class="v">+100</span></div>'
         '<div class="sd-row"><span>You saved it and the decoder didn\'t</span><span class="v">+50</span></div>'
         '<div class="sd-row"><span>Each Y error you mark as Y</span><span class="v">+25</span></div>'
         '<div class="sd-row"><span>Save in under 8 s / 15 s</span><span class="v">+30 / +15</span></div>'
         '<div class="sd-row"><span>Streak: each save in a row</span><span class="v">+10 (up to +40)</span></div>'
         '<div class="sd-row"><span>Lost, but you picked the most likely story</span><span class="v">+25</span></div>'
         '<div class="sd-row"><span>Each hint</span><span class="v">−25</span></div>'
         '<div class="sd-row"><span>Timed mode: each second left · time\'s up · whole word</span>'
         '<span class="v">+10 · −25 · +100</span></div>'
         '<br><span class="sd-dim">Keys: <b>Space</b> submit · <b>C</b> clear · <b>H</b> hint · <b>Esc</b> levels. '
         "Start with Level 1, and try <b>Close Call</b> once you know the rules.</span>",
         ""),
    ]


class GameView:
    """One player's game (each browser tab gets its own)."""

    def __init__(self) -> None:
        self.opponent = "basic"  # or "smart"
        self.level: dict | None = None
        self.round_no = self.score = self.player_saves = self.decoder_saves = self.beat = 0
        self.y_caught_total = self.y_seen_total = 0
        self.last_gain = 0
        self.rnd = None                      # the current game.Round
        self.code = None                     # its SurfaceCode
        self.observed: set[int] = set()      # lit checks as measured
        self.marks: dict[int, str] = {}      # player's corrections
        self.round_active = self.busy = self.level_finished = False
        self.revealed = False
        self.lab_mixed = False
        self.measure_ms = 0.0
        self.history: list[dict] = []        # finished rounds of this level, for review
        self.viewing: int | None = None      # round number being reviewed (None = the current round)
        self.saved_active = False
        # timer, streaks, hints
        self.streak = self.best_streak = 0
        self.round_t0: float | None = None
        self.paused_at: float | None = None
        self.round_secs: float | None = None
        self.hints_used = 0
        self.hint_rings: dict[int, str] = {}
        self.hint_lines: list[str] = []
        self.hint_data: dict | None = None
        self.good_calls = 0
        # your record against the decoder, across every level played in this tab
        self.record = {"rounds": 0, "you": 0, "dec": 0, "beat": 0, "lost_to": 0, "good_calls": 0, "best_streak": 0}
        self.tut_page = 0
        # Timed mode: a countdown per round and a hidden word, one letter per round
        self.timed = self.timed_level = False
        self.timed_out = False
        self.letters: list[bool] = []          # per finished round: letter protected?
        self.auto_token = 0                    # cancels a pending auto-advance
        self.time_left: float | None = None
        self.cleared_seen = False

        ui.add_head_html(FONTS)
        ui.add_css(PAGE_CSS)
        ui.colors(primary=AMBER, secondary="#161F2C")
        ui.keyboard(on_key=self.on_key)
        self.build_topbar()
        with ui.element("div").classes("sd-main"):
            self.menu = ui.column().classes("w-full gap-6")
            self.game_screen = ui.column().classes("w-full gap-5")
            self.lab = ui.column().classes("w-full gap-5")
            self.adv_screen = ui.column().classes("w-full gap-5")
        self.build_menu()
        self.build_game_screen()
        self.build_lab()
        self.adversary = AdversaryView(self, self.adv_screen)
        self.build_tutorial()
        ui.timer(0.1, self.tick)
        self.show("menu")
        self.open_tutorial()  # first visit: a 60-second tour before the first level

    # =====================================================================
    # Screens
    # =====================================================================
    def show(self, name: str) -> None:
        self.menu.set_visibility(name == "menu")
        self.game_screen.set_visibility(name == "game")
        self.lab.set_visibility(name == "lab")
        self.adv_screen.set_visibility(name == "adv")
        self.back_btn.set_visibility(name != "menu")
        self.round_nav.set_visibility(name in ("game", "adv"))
        if name == "adv":
            self.adversary.refresh_topbar()
        if name == "menu":
            self.round_active = False
            self.refresh_record()
            self.set_topbar("Surface-code decoding game", self.rival_pill())
        elif name == "lab":
            self.set_topbar("Threshold Lab · d = 3, 5, 7 · thousands of simulated rounds",
                            '<span class="sd-pill">MWPM · PyMatching</span>')

    # ------------------------------------------------------------- top bar
    def build_topbar(self) -> None:
        with ui.element("div").classes("sd-top"):
            with ui.row().classes("items-center gap-4 no-wrap"):
                ui.html(LOGO, sanitize=False).classes("flex")
                ui.label("SYNDROME DEFENDER").classes("sd-brand")
                ui.element("div").classes("sd-sep")
                self.top_sub = ui.label().classes("sd-sub")
            with ui.row().classes("items-center gap-2 no-wrap"):
                self.top_pills = ui.html("", sanitize=False).classes("flex gap-2")
                self.round_nav = ui.element("div").classes("sd-rounds")
                self.back_btn = btn("✕ Exit to menu", self.request_exit, "ghost", "small")

    def request_exit(self) -> None:
        """Back to the main menu; asks first if that would throw away a level or match in progress."""
        in_level = self.game_screen.visible and self.level and self.round_no > 0 and not self.level_finished
        if not in_level:  # menu, lab, or the Adversary match (which waits for you when you come back)
            self.show("menu")
            return
        what = f"Level {self.level['id']}: round {self.round_no} of {ROUNDS_PER_LEVEL}, {self.score} pts"
        with ui.dialog() as dlg, ui.card().classes("sd-card p-6 gap-3").style("min-width:420px;background:#111823"):
            ui.label("Leave the game?").classes("sd-display text-[19px] font-semibold")
            ui.html(f'<div class="sd-dim" style="font-size:13.5px">Your progress will be lost ({what}).</div>',
                    sanitize=False)
            with ui.row().classes("w-full gap-3 no-wrap mt-2"):
                btn("Keep playing", dlg.close, "ghost", "small grow")
                btn("Exit to menu", lambda: (dlg.close(), self.show("menu")), "primary", "small grow")
        dlg.open()

    def set_topbar(self, sub: str, pills: str) -> None:
        self.top_sub.text = sub
        self.top_pills.content = pills

    def rival_pill(self) -> str:
        name = "SMART MWPM (Y-AWARE)" if self.opponent == "smart" else "BASIC MWPM"
        return f'<span class="sd-pill amber">RIVAL: {name}</span>'

    # ------------------------------------------------------------- menu
    def build_menu(self) -> None:
        with self.menu:
            with ui.column().classes("gap-2"):
                ui.html('<div class="sd-kicker">QUANTUM ERROR CORRECTION · ROTATED SURFACE CODE</div>', sanitize=False)
                ui.html('<div class="sd-display" style="font-size:36px;font-weight:700;line-height:1.08;'
                        'color:#E6EDF6">Read the syndrome. <span style="color:#F5A524">Beat the decoder.</span></div>',
                        sanitize=False)
                ui.label("Noise flips hidden qubits. You only see which checks light up. Find the errors before a "
                         "real Minimum-Weight Perfect Matching decoder does.").classes("sd-dim text-[14px] max-w-[700px]")

            with ui.row().classes("w-full gap-6 items-start flex-col lg:flex-row lg:flex-nowrap"):
                with ui.element("div").classes("w-full grid grid-cols-1 md:grid-cols-2 gap-4"):
                    for lv in game.LEVELS:
                        self.level_card(lv)
                    with ui.element("div").classes("sd-card sd-level lab").on("click", lambda: self.open_lab(False)):
                        ui.html('<div class="flex items-center justify-between"><span class="sd-kicker">LAB</span>'
                                '<span class="sd-chip" style="color:#F5A524">d = 3 · 5 · 7</span></div>'
                                '<div class="sd-level-name">Threshold Lab</div>'
                                '<div class="sd-level-lesson">Does a bigger code always protect better? '
                                'Thousands of simulated rounds answer it, and basic vs smart decoder.</div>',
                                sanitize=False)
                    with ui.element("div").classes("sd-card sd-level lab md:col-span-2") \
                            .on("click", lambda: self.show("adv")):
                        ui.html('<div class="flex items-center justify-between"><span class="sd-kicker">'
                                'NEW MODE · ADVERSARY</span><span class="flex gap-1"><span class="sd-chip" '
                                'style="color:#F5A524">circuit-level noise</span><span class="sd-chip" '
                                'style="color:#F5A524">hook errors</span><span class="sd-chip" style="color:#F5A524">'
                                '3 decoders</span></span></div>'
                                '<div class="sd-level-name" style="font-size:20px">Play as the noise</div>'
                                '<div class="sd-level-lesson">Here you attack: '
                                'drop faults into the syndrome circuit and flip the logical qubit as cheaply as '
                                'possible, against an Architect who picks the CNOT order and the decoder.</div>',
                                sanitize=False)

                with ui.column().classes("w-full lg:w-[340px] lg:shrink-0 gap-3"):
                    with ui.column().classes("sd-card p-4 gap-3 w-full"):
                        ui.label("Mode").classes("sd-card-title")
                        with ui.element("div").classes("sd-seg w-full"):
                            self.seg_relaxed = ui.button("Relaxed", on_click=lambda: self.set_mode(False),
                                                         color=None).props("flat no-caps")
                            self.seg_timed = ui.button("Timed: decode the word", on_click=lambda: self.set_mode(True),
                                                       color=None).props("flat no-caps")
                        self.mode_desc = ui.html("", sanitize=False).classes("sd-body sd-dim")
                        self.refresh_mode()
                    with ui.column().classes("sd-card p-4 gap-3 w-full"):
                        ui.label("Opponent").classes("sd-card-title")
                        with ui.element("div").classes("sd-seg w-full"):
                            self.seg_basic = ui.button("Basic MWPM", on_click=lambda: self.set_rival("basic"), color=None) \
                                .props("flat no-caps")
                            self.seg_smart = ui.button("Smart (Y-aware)", on_click=lambda: self.set_rival("smart"), color=None) \
                                .props("flat no-caps")
                        self.rival_desc = ui.html("", sanitize=False).classes("sd-body sd-dim")
                        self.refresh_rival()
                    with ui.column().classes("sd-card p-4 gap-2 w-full"):
                        ui.label("How a round works").classes("sd-card-title")
                        ui.html(self.steps_html(), sanitize=False)
                        btn("Open the 60-second tutorial", self.open_tutorial, "ghost", "small w-full")
                    with ui.column().classes("sd-card p-4 gap-1 w-full"):
                        ui.label("Your record vs the decoder").classes("sd-card-title")
                        self.record_html = ui.html("", sanitize=False).classes("w-full")
                    with ui.column().classes("sd-card p-4 gap-1 w-full"):
                        ui.label("Under the hood").classes("sd-card-title")
                        ui.html('<div class="sd-row"><span>Syndrome</span><span class="v" style="color:#F5A524">'
                                'Qiskit · Aer circuit</span></div>'
                                '<div class="sd-row"><span>Decoder</span><span class="v" style="color:#38BDF8">'
                                'MWPM · PyMatching</span></div>'
                                '<div class="sd-row"><span>Code</span><span class="v">rotated surface, d = 3 / 5'
                                '</span></div>', sanitize=False)

    def level_card(self, lv: dict) -> None:
        chips = [f"d = {lv['distance']}", NOISE_SHORT[lv["mode"]], f"p = {lv['p']:.0%}"]
        if lv["measurement_error"]:
            chips.append(f"faulty sensors {lv['measurement_error']:.0%}")
        chip_html = "".join(f'<span class="sd-chip">{t}</span>' for t in chips)
        with ui.element("div").classes("sd-card sd-level").on("click", lambda lv=lv: self.start_level(lv)):
            ui.html(f'<div class="flex items-center justify-between gap-2"><span class="sd-kicker">'
                    f'LEVEL {lv["id"]:02d}</span><span class="flex gap-1 flex-wrap justify-end">{chip_html}</span></div>'
                    f'<div class="sd-level-name">{lv["name"]}</div>'
                    f'<div class="sd-level-lesson">{lv["lesson"]}</div>', sanitize=False)

    @staticmethod
    def steps_html() -> str:
        steps = [
            ("Read", "Lit checks show where error chains <i>end</i>, never the exact qubits."),
            ("Mark", "Click qubits to place corrections. Checks go dark once explained."),
            ("Submit", "The decoder solves the same round. The game reveals the real errors."),
        ]
        rows = "".join(
            f'<div style="display:flex;gap:12px;padding:6px 0"><span class="sd-mono" style="color:#F5A524;'
            f'font-size:13px;min-width:22px">{i:02d}</span><div class="sd-body"><b>{t}.</b> {d}</div></div>'
            for i, (t, d) in enumerate(steps, 1))
        return rows

    def set_mode(self, timed: bool) -> None:
        self.timed = timed
        self.refresh_mode()

    def refresh_mode(self) -> None:
        t = self.timed
        self.seg_relaxed.classes(add="" if t else "on", remove="on" if t else "")
        self.seg_timed.classes(add="on" if t else "", remove="" if t else "on")
        self.mode_desc.content = (
            "Each level hides a 5-letter word, one letter per round. Beat the countdown "
            "(<b>4–5 s</b> on easy levels, <b>7 s</b> on hard ones) and save the qubit to reveal the letter; lose it and the letter is "
            f"{c(BAD, 'corrupted')}. Rounds move on by themselves." if t else
            "No clock pressure: take your time, learn the rules, use hints.")

    def set_rival(self, opponent: str) -> None:
        self.opponent = opponent
        self.refresh_rival()
        if self.menu.visible:
            self.set_topbar(self.top_sub.text, self.rival_pill())

    def refresh_rival(self) -> None:
        smart = self.opponent == "smart"
        self.seg_basic.classes(add="on" if not smart else "", remove="on" if smart else "")
        self.seg_smart.classes(add="on" if smart else "", remove="on" if not smart else "")
        self.rival_desc.content = (
            "Links amber and blue alarms: when one qubit explains both, it guesses a <b>Y</b> error. "
            "About 25% fewer failures on X/Y/Z noise." if smart else
            "Solves the amber and blue puzzles separately, so it never connects them into a <b>Y</b>. "
            "Beatable in Full Storm.")

    @property
    def rival(self) -> str:
        return "Smart decoder" if self.opponent == "smart" else "Basic decoder"

    # ------------------------------------------------------------- game
    def build_game_screen(self) -> None:
        with self.game_screen:
            with ui.row().classes("w-full gap-5 items-stretch flex-col lg:flex-row lg:flex-nowrap"):
                # board card
                with ui.column().classes("sd-card w-full p-4 gap-3 min-w-0"):
                    with ui.row().classes("w-full items-center justify-between gap-3"):
                        self.board_title = ui.html("", sanitize=False)
                        with ui.row().classes("items-center gap-3 no-wrap"):
                            self.board_meta = ui.label().classes("sd-mono sd-faint text-[12.5px]")
                            self.clock = ui.html("", sanitize=False).classes("sd-mono text-[13px]")
                    with ui.row().classes("w-full gap-6 items-center justify-center no-wrap") as self.word_box:
                        self.countdown = ui.html("", sanitize=False)
                        self.word_html = ui.html("", sanitize=False)
                    self.board_box = ui.column().classes("sd-board w-full items-center justify-center grow")
                    self.live = ui.html("", sanitize=False).classes("sd-mono text-[12px] w-full text-center")
                    self.legend = ui.html(self.legend_html(), sanitize=False).classes("w-full")
                # side column
                with ui.column().classes("w-full lg:w-[370px] lg:shrink-0 gap-3"):
                    with ui.element("div").classes("sd-status w-full") as self.status_box:
                        self.side_title = ui.html("", sanitize=False).classes("sd-status-title")
                        self.side_body = ui.html("", sanitize=False).classes("sd-body")
                    with ui.column().classes("sd-card p-4 gap-2 w-full"):
                        with ui.row().classes("w-full items-center justify-between no-wrap"):
                            ui.label("Stuck?").classes("sd-card-title").style("margin:0")
                            with ui.row().classes("gap-2 no-wrap"):
                                btn("Rules", self.open_tutorial, "ghost", "small")
                                self.hint_btn = btn(f"Hint (−{game.HINT_COST})", self.use_hint, "ghost", "small")
                        self.hint_text = ui.html("", sanitize=False).classes("sd-body w-full")
                    with ui.column().classes("sd-card p-4 gap-0 w-full"):
                        self.score_html = ui.html("", sanitize=False).classes("w-full")
                    with ui.column().classes("sd-card p-4 gap-0 w-full"):
                        ui.label("This level").classes("sd-card-title")
                        self.setup_html = ui.html("", sanitize=False).classes("w-full")
                    with ui.row().classes("w-full gap-3 no-wrap mt-auto"):
                        self.clear_btn = btn("Clear marks", self.clear_marks, "ghost", "w-[40%]")
                        self.submit_btn = btn("Submit correction", self.submit, "primary", "grow")
                        self.next_btn = btn("Next round →", self.on_next, "primary", "grow")
                        self.return_btn = btn("← Back to the current round", self.return_to_current, "primary",
                                              "grow")
                        self.return_btn.set_visibility(False)
        self.img = None
        self.img_distance = 0

    @staticmethod
    def legend_html(liars: bool = False) -> str:
        return ('<div class="sd-legend" style="justify-content:center">'
                f'<span><i class="sd-sw" style="background:{board.Z_LIT[0]};border:1px solid {board.Z_ON}"></i>'
                'Z-check (sees X)</span>'
                f'<span><i class="sd-sw" style="background:{board.X_LIT[0]};border:1px solid {board.X_ON}"></i>'
                'X-check (sees Z)</span>'
                f'<span><i class="sd-dot" style="background:{board.MARK["X"]}"></i>your mark</span>'
                f'<span><i class="sd-dot" style="border:2px dashed {board.TRUE_ERROR}"></i>real error</span>'
                f'<span><i class="sd-dot" style="background:{board.DECODER}"></i>decoder fix</span>'
                + (f'<span><i class="sd-sw" style="border:2px dashed {board.LIAR}"></i>sensor lied</span>'
                   if liars else "")
                + '</div>')

    def set_side(self, title: str, body: str, tone: str = "neutral") -> None:
        color = {"good": GOOD, "bad": BAD, "warn": WARN}.get(tone, "#E6EDF6")
        self.status_box.classes(replace=f"sd-status w-full {tone}")
        self.side_title.content = f'<span style="color:{color}">{title}</span>'
        self.side_body.content = body

    def update_hud(self) -> None:
        if not self.level:
            return
        lv = self.level
        self.set_topbar(
            f"Level {lv['id']} · {lv['name']} · d = {lv['distance']} · {NOISE_SHORT[lv['mode']]}",
            self.rival_pill()
            + (f'<span class="sd-pill amber">TIMED · {lv["time_limit"]} s</span>' if self.timed_level else "")
            + f'<span class="sd-pill">Score {self.score}</span>'
            + (f'<span class="sd-pill amber">Streak ×{self.streak}</span>' if self.streak >= 2 else ""))
        self.draw_round_nav()

        def bar(label, n, color):
            return (f'<div class="sd-row"><span>{label}</span><span class="v">{n} / {ROUNDS_PER_LEVEL} saved</span></div>'
                    f'<div class="sd-bar"><div style="width:{100 * n / ROUNDS_PER_LEVEL:.0f}%;background:{color}">'
                    '</div></div>')

        gain = (f'<span class="sd-mono" style="color:{GOOD if self.last_gain > 0 else BAD if self.last_gain < 0 else DIM}">'
                f'{self.last_gain:+d}</span>'
                if self.revealed else '<span class="sd-mono sd-faint">–</span>')
        self.score_html.content = (
            '<div class="flex items-baseline justify-between"><span class="sd-card-title" style="margin:0">Scoreboard'
            f'</span><span class="sd-display" style="font-size:22px;font-weight:700">{self.score}'
            '<span class="sd-dim" style="font-size:13px;font-weight:500"> pts</span></span></div>'
            + bar("You", self.player_saves, AMBER) + bar(self.rival, self.decoder_saves, CYAN)
            + f'<div class="sd-row" style="padding-top:0"><span class="sd-dim">This round</span>{gain}</div>'
            + f'<div class="sd-row"><span class="sd-dim">Streak</span><span class="v">'
              f'{c(AMBER, f"×{self.streak}") if self.streak else "–"} · best ×{self.best_streak}</span></div>'
            + (f'<div class="sd-row"><span class="sd-dim">Overall</span><span class="v">you beat it in '
               f'{c(GOOD, str(self.record["beat"]))} of {self.record["rounds"]} rounds</span></div>'
               if self.record["rounds"] else ""))

    def draw_round_nav(self) -> None:
        """Round chips: finished rounds can be reviewed, future rounds stay locked until this one is done."""
        self.round_nav.clear()
        with self.round_nav:
            ui.label("ROUND").classes("lbl")
            for k in range(1, ROUNDS_PER_LEVEL + 1):
                done = k <= len(self.history)
                cur = k == self.round_no
                b = ui.button(str(k), on_click=lambda k=k: self.view_round(k), color=None).props("flat no-caps")
                if self.viewing == k:
                    b.classes("view")
                elif cur:
                    b.classes("cur")
                elif done:
                    b.classes("done")
                else:
                    b.classes("locked")
                b.tooltip("current round" if cur else f"review round {k}" if done
                          else "finish the current round first")

    def view_round(self, k: int) -> None:
        if self.busy or not self.level:
            return
        if k == self.round_no:
            self.return_to_current()
            return
        if k > len(self.history):
            ui.notify("Finish the current round first.", timeout=2500)
            return
        if self.viewing is None:
            self.saved_active = self.round_active
            if self.round_active and self.paused_at is None:
                self.paused_at = time.perf_counter()  # the clock waits while you look back
        self.viewing = k
        self.round_active = False
        self.hint_btn.disable()
        self.render_snapshot(self.history[k - 1], review=True)
        self.submit_btn.set_visibility(False)
        self.next_btn.set_visibility(False)
        self.clear_btn.set_visibility(False)
        self.return_btn.text = f"← Back to round {self.round_no}"
        self.return_btn.set_visibility(True)
        self.draw_round_nav()

    def return_to_current(self) -> None:
        if self.viewing is None:
            return
        self.viewing = None
        self.return_btn.set_visibility(False)
        self.clear_btn.set_visibility(True)
        if self.level_finished:
            self.render_snapshot(self.history[-1])
            self.finish_level()
        elif self.revealed:
            self.render_snapshot(self.history[-1])
            self.set_buttons(False)
        else:
            self.round_active = self.saved_active
            if self.paused_at is not None and not self.tut_dlg.value:
                if self.round_t0 is not None:
                    self.round_t0 += time.perf_counter() - self.paused_at
                self.paused_at = None
            self.draw_board()
            self.set_side("Your move", self.how_to_play())
            self.set_buttons(True)
        self.draw_round_nav()

    def render_snapshot(self, snap: dict, review: bool = False) -> None:
        self.img.content = board.render(snap["code"], snap["lit"], snap["marks"], snap["truth"], snap["dec"],
                                        liars=snap.get("liars"))
        tag = (f'<span class="sd-pill" style="margin-left:10px;color:#38BDF8;border-color:#38BDF8">reviewing</span>'
               if review else "")
        self.board_title.content = (f'<span class="sd-display" style="font-size:16px;font-weight:600">'
                                    f'Syndrome · round {snap["n"]}</span>{tag}')
        self.live.content = '<span class="sd-dim">revealed: real errors and the decoder\'s fix</span>'
        body = snap["body"]
        if review:
            body = (c("#38BDF8", f"Reviewing round {snap['n']} ({snap['gained']:+d} pts). Finished rounds can't be "
                                 "replayed.") + "<br><br>" + body)
        self.set_side(snap["title"], body, snap["tone"])

    def update_setup(self) -> None:
        lv = self.level
        rows = [
            ("Board", f"d = {lv['distance']} · {lv['distance'] ** 2} data qubits", "#E6EDF6"),
            ("Noise", f"{NOISE_NAME[lv['mode']]} · p = {lv['p']:.0%}", AMBER),
        ]
        if lv["measurement_error"]:
            rows.append(("Faulty sensors", f"{lv['measurement_error']:.0%} of readouts", WARN))
        rows.append(("Rival", "MWPM · PyMatching" + (" · Y-aware" if self.opponent == "smart" else ""), CYAN))
        self.setup_html.content = "".join(
            f'<div class="sd-row"><span>{k}</span><span class="v" style="color:{col}">{v}</span></div>'
            for k, v, col in rows)

    def set_buttons(self, playing: bool) -> None:
        self.submit_btn.set_visibility(playing)
        self.next_btn.set_visibility(not playing)
        self.clear_btn.set_enabled(playing)
        self.hint_btn.set_enabled(playing and self.round_active and self.hints_used < 3)

    async def start_level(self, lv: dict) -> None:
        self.level = lv
        self.round_no = self.score = self.player_saves = self.decoder_saves = self.beat = 0
        self.y_caught_total = self.y_seen_total = 0
        self.last_gain = 0
        self.streak = self.best_streak = self.good_calls = 0
        self.level_finished = False
        self._word_paid = False
        self.history, self.viewing = [], None
        self.timed_level, self.letters = self.timed, []
        self.legend.content = self.legend_html(bool(lv["measurement_error"]))
        self.word_box.set_visibility(self.timed_level)
        self.return_btn.set_visibility(False)
        self.clear_btn.set_visibility(True)
        self.update_setup()
        self.show("game")
        await self.next_round()

    async def next_round(self) -> None:
        if self.round_no >= ROUNDS_PER_LEVEL:
            self.finish_level()
            return
        self.round_no += 1
        self.auto_token += 1
        self.timed_out = False
        self.busy, self.round_active, self.revealed = True, False, False
        self.draw_word()
        self.countdown.content = self.timer_html(self.level["time_limit"], self.level["time_limit"]) \
            if self.timed_level else ""
        self.update_hud()
        self.set_buttons(True)
        self.submit_btn.disable()
        self.board_meta.text = "measuring…"
        self.set_side("Measuring…", "Running the syndrome-extraction circuit on the Qiskit Aer simulator.")
        lv = self.level
        try:
            t0 = time.perf_counter()
            self.rnd = await run.io_bound(game.new_round, lv["distance"], lv["p"], lv["mode"], lv["measurement_error"],
                                          close_call=bool(lv.get("close_call")))
            self.measure_ms = (time.perf_counter() - t0) * 1000
        except Exception as e:  # noqa: BLE001 - show any problem to the player instead of crashing
            self.busy = False
            self.set_side("Something went wrong", str(e), "bad")
            self.level_finished = True
            self.next_btn.text = "Back to levels"
            self.set_buttons(False)
            return
        self.code = self.rnd.code
        self.observed = {i for i, v in enumerate(self.rnd.observed_syndrome) if v}
        self.marks = {}
        self.hints_used, self.hint_rings, self.hint_lines, self.hint_data = 0, {}, [], None
        self.hint_text.content = '<span class="sd-dim">Each hint costs points. Try first!</span>'
        self.busy, self.round_active = False, True
        self.submit_btn.enable()
        self.hint_btn.enable()
        self.board_meta.text = f"Qiskit Aer measured it in {self.measure_ms:.0f} ms"
        self.round_t0, self.round_secs = time.perf_counter(), None
        self.paused_at = time.perf_counter() if self.tut_dlg.value else None
        self.draw_board()
        self.set_side("Your move", self.how_to_play())

    # ------------------------------------------------------------- board
    def shown_lit(self) -> set[int]:
        """Lit checks = measured syndrome XOR the parity of the player's marks on each check."""
        lit = set()
        for chk in self.code.checks:
            flip = False
            for q in chk.qubits:
                m = self.marks.get(q, "")
                has_x, has_z = m in ("X", "Y"), m in ("Z", "Y")
                if (chk.kind == "Z" and has_x) or (chk.kind == "X" and has_z):
                    flip = not flip
            if (chk.id in self.observed) != flip:
                lit.add(chk.id)
        return lit

    def draw_board(self, truth=None, decoder=None, lit=None, liars=None) -> None:
        lit = self.shown_lit() if lit is None else lit
        svg = board.render(self.code, lit, self.marks, truth, decoder, liars=liars,
                           hints=self.hint_rings if self.round_active else None)
        if self.img is None or self.img_distance != self.code.distance:
            self.board_box.clear()
            with self.board_box:
                self.img = ui.interactive_image(size=board.size(self.code), content=svg, sanitize=False,
                                                on_mouse=self.on_board_mouse, events=["mousedown"]) \
                    .classes("w-full").style(f"max-width:{max(470, 100 * self.code.distance + 120)}px")
                self.img.on("contextmenu.prevent", lambda: None)
            self.img_distance = self.code.distance
        else:
            self.img.content = svg
        kinds = {chk.id: chk.kind for chk in self.code.checks}
        n_z = sum(kinds[i] == "Z" for i in lit)
        n_x = len(lit) - n_z
        self.board_title.content = (
            f'<span class="sd-display" style="font-size:16px;font-weight:600">Syndrome · round {self.round_no}</span>'
            f'<span class="sd-mono sd-dim" style="font-size:13px;margin-left:12px">'
            f'{c(board.Z_ON, f"{n_z} amber")} · {c(board.X_ON, f"{n_x} blue")} lit</span>')
        if self.round_active:
            n = len(lit)
            k = len(self.marks)
            self.live.content = (c(GOOD, "● all checks dark · press Space to submit") if n == 0 else
                                 f'<span class="sd-dim">{c(WARN, str(n))} check{"" if n == 1 else "s"} still lit · '
                                 f'{k} correction{"" if k == 1 else "s"} marked</span>')

    def on_board_mouse(self, e) -> None:
        if not self.round_active or self.busy:
            return
        q = board.qubit_at(self.code, e.image_x, e.image_y)
        if q is None:
            return
        if e.button == 2:  # right click clears
            self.marks.pop(q, None)
        else:
            m = self.marks.get(q, "")
            mode = self.level["mode"]
            if mode == "bitflip":
                nxt = "" if m else "X"
            elif mode == "phaseflip":
                nxt = "" if m else "Z"
            else:
                nxt = {"": "X", "X": "Z", "Z": "Y"}.get(m, "")
            if nxt:
                self.marks[q] = nxt
            else:
                self.marks.pop(q, None)
        self.draw_board()

    def clear_marks(self) -> None:
        if self.round_active and not self.busy:
            self.marks = {}
            self.draw_board()

    def how_to_play(self) -> str:
        mode = self.level["mode"]
        click = {
            "bitflip": f"<b>Click</b> a qubit to mark an {c(board.MARK['X'], 'X')} fix, click again to remove.",
            "phaseflip": f"<b>Click</b> a qubit to mark a {c(board.MARK['Z'], 'Z')} fix, click again to remove.",
        }.get(mode, f"<b>Click</b> a qubit to cycle {c(board.MARK['X'], 'X')} → {c(board.MARK['Z'], 'Z')} → "
                    f"{c(board.MARK['Y'], 'Y')} → none.")
        y_hint = (f"<br><br>{c(GOOD, '<b>Y Hunter:</b>')} a qubit between an amber AND a blue alarm is probably a "
                  "<b>Y</b>. Mark it Y for <b>+25</b>. The basic decoder can't connect the two colours."
                  if mode == "depolarizing" else "")
        only = {"bitflip": ("X", "blue"), "phaseflip": ("Z", "amber")}.get(mode)
        sensors = (f"<br><br>{c(WARN, '<b>Careful: some sensors lie.</b>')} A lit check may be a false alarm, and a "
                   "dark one may hide an error."
                   + (f" Clue: this level has only {only[0]} errors, so a lit <b>{only[1]}</b> check is always a lie."
                      if only else "")
                   if self.level["measurement_error"] else "")
        close = (f"<br><br>{c(AMBER, '<b>Close call:</b>')} two different stories explain these alarms, and they "
                 "flip the data opposite ways. One needs <b>one more flip</b> than the other. Find both, count, and "
                 "pick the shorter story." if self.level.get("close_call") else "")
        return ("Noise hit some hidden qubits. Glowing checks mark <i>where error chains end</i>.<br><br>"
                f"{click} <b>Right-click</b> clears one. Checks go dark once your marks explain them, then "
                "press <b>Submit</b> (or Space)." + y_hint + sensors + close
                + (f"<br><br>{c(AMBER, '<b>Timed:</b>')} {self.level['time_limit']} s per round. Save the qubit to "
                   "reveal this round's letter. Each whole second left is +10; running out costs −25."
                   if self.timed_level else
                   f"<br><br>{c(DIM, 'Fast saves score extra: under 8 s +30, under 15 s +15. Saves in a row build a streak.')}"))

    # ------------------------------------------------------------- submit & reveal
    async def submit(self) -> None:
        if not self.round_active or self.busy:
            return
        self.round_secs = self.elapsed()
        kinds = game.fixable_kinds(self.level["mode"])  # did the marks explain every alarm that could be real?
        self.cleared_seen = not any(self.code.checks[i].kind in kinds for i in self.shown_lit())
        self.time_left = max(0.0, self.level["time_limit"] - self.round_secs) if self.timed_level else None
        self.busy, self.round_active = True, False
        self.submit_btn.disable()
        self.clear_btn.disable()
        self.hint_btn.disable()
        x_flips = [q for q, m in self.marks.items() if m in ("X", "Y")]
        z_flips = [q for q, m in self.marks.items() if m in ("Z", "Y")]
        res = await run.io_bound(game.submit, self.rnd.id, x_flips, z_flips, self.opponent)
        self.busy, self.revealed = False, True
        self.show_result(res)

    def show_result(self, res: dict) -> None:
        dec = res["decoder"]
        dx, dz = set(dec["x_flips"]), set(dec["z_flips"])
        dec_letters = {q: ("Y" if q in dx and q in dz else "X" if q in dx else "Z") for q in dx | dz}
        true_lit = set(res["true_syndrome"])
        liars = ({i: "fake" for i in self.observed - true_lit} | {i: "missed" for i in true_lit - self.observed}
                 if self.level["measurement_error"] else {})
        self.draw_board(truth=res["true_error"]["labels"], decoder=dec_letters, lit=true_lit, liars=liars)
        self.live.content = '<span class="sd-dim">revealed: real errors and the decoder\'s fix</span>'

        saved = res["player"]["success"]
        # Fooled by a sensor: your marks explained everything you could see, and nothing you could see would
        # have done better (you matched the decoder's story, or the decoder was fooled too). Not your mistake.
        sensor_unlucky = (not saved and bool(liars) and self.cleared_seen
                          and (res["good_call"] or not dec["success"]))
        right_call = res["good_call"] or sensor_unlucky
        beat = res["verdict"] == "player_beat_decoder"
        if saved:
            self.player_saves += 1
            self.streak += 1
            self.best_streak = max(self.best_streak, self.streak)
        else:
            self.streak = 0
        if dec["success"]:
            self.decoder_saves += 1
        if beat:
            self.beat += 1
        self.good_calls += res["good_call"]
        if self.timed_level:
            pts = game.round_points(saved, beat, res["y_caught"], None, self.streak if saved else 0,
                                    self.hints_used, right_call, time_left=self.time_left,
                                    timed_out=self.timed_out)
            self.letters.append(saved)
            self.draw_word()
        else:
            pts = game.round_points(saved, beat, res["y_caught"], self.round_secs, self.streak if saved else 0,
                                    self.hints_used, right_call)
        gained = pts["total"]
        y_bonus = 25 * res["y_caught"]
        self.y_caught_total += res["y_caught"]
        rec = self.record
        rec["rounds"] += 1
        rec["you"] += saved
        rec["dec"] += dec["success"]
        rec["beat"] += beat
        rec["lost_to"] += res["verdict"] == "decoder_won"
        rec["good_calls"] += res["good_call"]
        rec["best_streak"] = max(rec["best_streak"], self.best_streak)
        self.y_seen_total += res["y_total"]
        self.score = max(0, self.score + gained)
        self.last_gain = gained

        rival = self.rival.lower()
        title, tone = {
            "player_beat_decoder": (f"You beat the {rival}!", "good"),
            "both_saved": ("Qubit saved", "good"),
            "decoder_won": (f"The {rival} won this one", "bad"),
        }.get(res["verdict"], ("Logical qubit lost", "bad"))
        if not saved and res["good_call"]:
            title, tone = "Right call, unlucky noise", "warn"
        if sensor_unlucky:
            title, tone = "Fooled by a lying sensor", "warn"
        if self.timed_out and not saved:
            title, tone = "Time's up!", "bad"

        fooled = (f"{c(BAD, 'fooled')}: every alarm it saw was explained, but a lying sensor hid the truth, so a "
                  "real error is still there.")
        you = (fooled.replace("it saw", "you saw") if liars and self.cleared_seen
               and res["player"]["outcome"] == "checks_still_lit" else self.explain(res["player"]))
        them = fooled if liars and dec["outcome"] == "checks_still_lit" else self.explain(dec)
        body = f"<b>You:</b> {you}<br><br><b>{self.rival}:</b> {them}"
        if self.timed_level:
            letter = self.level["word"][self.round_no - 1]
            body = ((f"{c(GOOD, f'<b>Letter {letter} protected.</b>')}" if saved else
                     f"{c(BAD, '<b>Letter corrupted.</b>')}"
                     + (" The clock ran out, so your marks were submitted as they were." if self.timed_out else ""))
                    + "<br><br>" + body)
        if res["y_total"]:
            n = res["y_total"]
            errs = "1 Y error" if n == 1 else f"{n} Y errors"
            if res["y_caught"] == n:
                body += f"<br><br>{c(GOOD, '<b>Y Hunter!</b>')} You spotted {errs} (bit-flip AND phase-flip on one qubit): <b>+{y_bonus}</b>."
            elif res["y_caught"]:
                body += f"<br><br>{c(GOOD, '<b>Y Hunter:</b>')} you caught {res['y_caught']} of {errs}: <b>+{y_bonus}</b>."
            else:
                body += (f"<br><br>{c(GOOD, '<b>Missed Y:</b>')} this round had {errs}. A qubit lighting amber and blue "
                         "together is a Y. Click it 3 times to mark Y (+25 each).")
            body += f" The {rival} fixed {res['y_caught_by_decoder']} of them as Y."
        truth_x, truth_z = set(res["true_error"]["x"]), set(res["true_error"]["z"])
        if dec["success"] and (dx != truth_x or dz != truth_z):
            body += (f"<br><br>{c(CYAN, '<b>Notice:</b>')} the decoder's fix isn't the same as the real error, but it "
                     "still works. The difference is a stabilizer (a check pattern), and that doesn't change the "
                     "stored data.")
        if liars:
            n_fake = sum(v == "fake" for v in liars.values())
            n_miss = len(liars) - n_fake
            what = " and ".join(x for x in (
                f"{n_fake} fake alarm{'' if n_fake == 1 else 's'} (lit, but no error there)" if n_fake else "",
                f"{n_miss} missed alarm{'' if n_miss == 1 else 's'} (an error was there, but it read dark)"
                if n_miss else "") if x)
            head = f"{len(liars)} sensor{'' if len(liars) == 1 else 's'} lied this round"
            body += (f"<br><br>{c(board.LIAR, f'<b>{head}</b>')}"
                     f" (dashed purple outline): {what}. The board now shows the <b>real</b> alarms."
                     + (" You couldn't have seen this from one reading: +25 for the right call. Real quantum computers "
                        "measure many times so a liar shows up as a one-off flicker." if sensor_unlucky else ""))
        elif self.level["measurement_error"]:
            body += f"<br><br>{c(GOOD, '<b>All sensors told the truth this round.</b>')}"
        st = res.get("stories")
        if st:
            short, long_ = st
            truth = "the shorter story" if short["is_true"] else "the longer story (the less likely one)"
            chose = ("You picked the shorter story." if res["good_call"] else
                     "You picked the longer story." if res["player"]["outcome"] != "checks_still_lit" else
                     "Your marks didn't explain every alarm.")
            body += (f"<br><br>{c(AMBER, '<b>The two stories:</b>')} {short['flips']} flip"
                     f"{'' if short['flips'] == 1 else 's'} vs {long_['flips']} flips. This time the truth was "
                     f"<b>{truth}</b>. {chose} The shorter story is right about 80% of the time at this noise level.")
        elif not saved and res["good_call"] and not sensor_unlucky:
            body += (f"<br><br>{c(WARN, '<b>Not your fault:</b>')} your fix was the most likely story (the same "
                     "one the decoder chose). The noise happened to take a less likely path. +25 for the right call.")
        body += "<br><br>" + self.points_html(pts)

        self.set_side(title, body, tone)
        self.history.append({"n": self.round_no, "code": self.code, "lit": set(res["true_syndrome"]),
                             "marks": dict(self.marks), "truth": res["true_error"]["labels"], "dec": dec_letters,
                             "title": title, "body": body, "tone": tone, "gained": gained, "liars": liars})
        self.update_hud()
        self.next_btn.text = "Finish level →" if self.round_no >= ROUNDS_PER_LEVEL else "Next round →"
        self.set_buttons(False)
        if self.timed_level:  # keep the pace: move on by itself after a short look at the answer
            tok = self.auto_token
            self.live.content += '<span class="sd-faint"> · next in 3 s (Space = now)</span>'
            ui.timer(3.0, lambda: self.auto_next(tok), once=True)

    async def auto_next(self, tok: int) -> None:
        if (tok == self.auto_token and self.revealed and not self.round_active and not self.busy
                and self.viewing is None and not self.level_finished and self.game_screen.visible
                and not self.tut_dlg.value):
            await self.on_next()

    @staticmethod
    def timer_html(left: float, limit: float, final: bool = False) -> str:
        """Big count-down: whole seconds left (4, 3, 2, 1) inside a ring that drains as time runs out."""
        frac = max(0.0, min(1.0, left / limit))
        col = GOOD if frac > 0.5 else AMBER if left > 1 else BAD
        circ = 2 * math.pi * 40
        if final:
            num, sub = (f"{left:.1f}", "S LEFT") if left > 0 else ("0", "TIME'S UP")
        else:
            num, sub = str(max(0, math.ceil(left - 1e-9))), "SECONDS"
        danger = " danger" if (0 < left <= 1 and not final) or (final and left <= 0) else ""
        size = "30px" if final and left > 0 else "40px"
        return (f'<div class="sd-timer{danger}"><svg viewBox="0 0 92 92" width="92" height="92">'
                f'<circle cx="46" cy="46" r="40" fill="#0C121B" stroke="#1C2635" stroke-width="7"/>'
                f'<circle cx="46" cy="46" r="40" fill="none" stroke="{col}" stroke-width="7" stroke-linecap="round" '
                f'stroke-dasharray="{circ:.1f}" stroke-dashoffset="{circ * (1 - frac):.1f}" '
                f'transform="rotate(-90 46 46)"/></svg>'
                f'<div class="n" style="color:{col};font-size:{size}">{num}<small>{sub}</small></div></div>')

    def draw_word(self) -> None:
        if not self.timed_level or not self.level:
            self.word_html.content = ""
            return
        word = self.level["word"]
        cells = []
        for i, ch in enumerate(word):
            if i < len(self.letters):
                cells.append(f'<span class="ok">{ch}</span>' if self.letters[i] else '<span class="bad">#</span>')
            elif i == self.round_no - 1 and not self.level_finished:
                cells.append('<span class="cur">?</span>')
            else:
                cells.append("<span>_</span>")
        self.word_html.content = f'<div class="sd-word">{"".join(cells)}</div>'

    @staticmethod
    def points_html(pts: dict) -> str:
        if not pts["parts"]:
            return f'<span class="sd-dim">No points this round.</span>'
        items = " · ".join(f'{name} {c(GOOD if v > 0 else BAD, f"{v:+d}")}' for name, v in pts["parts"])
        return f'<span class="sd-mono" style="font-size:12px">{items}</span>'

    @staticmethod
    def explain(j: dict) -> str:
        if j["outcome"] == "saved":
            n = len(set(j["x_flips"]) | set(j["z_flips"]))  # a Y mark is one correction, not two
            return f"{c(GOOD, 'saved')} with {n} correction{'' if n == 1 else 's'}."
        if j["outcome"] == "checks_still_lit":
            return f"{c(BAD, 'checks still lit')}: the correction doesn't explain the syndrome, so errors remain."
        return (f"{c(BAD, 'logical error!')} Every check went dark, but error + correction formed a chain across the "
                "whole board. The data flipped silently.")

    async def on_next(self) -> None:
        if self.level_finished:
            self.show("menu")
        elif self.round_no >= ROUNDS_PER_LEVEL:
            self.finish_level()
        else:
            await self.next_round()

    def finish_level(self) -> None:
        self.level_finished, self.round_active = True, False
        rival = self.rival.lower()
        if self.player_saves > self.decoder_saves:
            verdict, tone = f"You out-decoded the {rival}!", "good"
        elif self.player_saves == self.decoder_saves:
            verdict, tone = f"A tie with the {rival}.", "warn"
        else:
            verdict, tone = f"The {rival} wins this level.", "bad"
        stats = (f"Rounds where you beat it: <b>{self.beat}</b>"
                 + f"<br>Best streak: <b>×{self.best_streak}</b>"
                 + f"<br>Right calls (same story as the decoder): <b>{self.good_calls}/{ROUNDS_PER_LEVEL}</b>"
                 + (f"<br>Y errors caught: <b>{self.y_caught_total}/{self.y_seen_total}</b>" if self.y_seen_total else ""))
        word_line = ""
        if self.timed_level:
            got = sum(self.letters)
            shown = " ".join(ch if ok else "#" for ch, ok in zip(self.level["word"], self.letters))
            if got == len(self.level["word"]) and not getattr(self, "_word_paid", False):
                self.score += game.WORD_BONUS
                self._word_paid = True
            word_line = (f'<div class="sd-display" style="font-size:26px;font-weight:700;letter-spacing:.12em;'
                         f'color:{GOOD if got == 5 else AMBER if got >= 3 else BAD}">{shown}</div>'
                         + (f"{c(GOOD, f'<b>Word decoded!</b> +{game.WORD_BONUS}')}<br><br>" if got == 5 else
                            f"<b>{got} of 5 letters protected.</b> The word was <b>{self.level['word']}</b>.<br><br>"))
            if got == 5:
                verdict, tone = f"You decoded {self.level['word']}!", "good"
            self.draw_word()
            self.update_hud()
        self.set_side(f"Level {self.level['id']} complete", word_line + f"<b>{verdict}</b><br><br>{self.level['lesson']}<br><br>"
                      f'<span class="sd-dim">{stats}</span>', tone)
        self.next_btn.text = "Back to levels"
        self.set_buttons(False)

    # ------------------------------------------------------------- timer
    def elapsed(self) -> float:
        if self.round_t0 is None:
            return 0.0
        now = self.paused_at if self.paused_at is not None else time.perf_counter()
        return max(0.0, now - self.round_t0)

    async def tick(self) -> None:
        if not self.game_screen.visible or self.level is None:
            return
        self._clock_html, self._timer_html = self.clock.content, self.countdown.content
        try:
            await self._tick()
        finally:  # only touch the page when something visibly changed (this runs 10× a second)
            if self._clock_html != self.clock.content:
                self.clock.content = self._clock_html
            if self._timer_html != self.countdown.content:
                self.countdown.content = self._timer_html

    async def _tick(self) -> None:
        if self.viewing is not None:
            self._clock_html = '<span class="sd-dim">⏱ paused while reviewing</span>'
        elif self.round_active and self.timed_level:
            limit = self.level["time_limit"]
            left = max(0.0, limit - self.elapsed())
            self._clock_html = ('<span class="sd-faint">clock paused</span>' if self.paused_at is not None
                                  else "")
            self._timer_html = self.timer_html(left, limit)
            if left <= 0 and not self.busy and self.paused_at is None:
                self.timed_out = True
                self.countdown.content = self._timer_html
                await self.submit()
                self._timer_html = self.countdown.content
        elif self.round_active:
            t = self.elapsed()
            fast, ok = game.SPEED_BONUS[0][0], game.SPEED_BONUS[1][0]
            col = GOOD if t <= fast else AMBER if t <= ok else DIM
            tip = ("speed bonus +30" if t <= fast else "speed bonus +15" if t <= ok else "no speed bonus")
            paused = " · paused" if self.paused_at is not None else ""
            self._clock_html = f'{c(col, f"⏱ {t:4.1f} s")} <span class="sd-faint">{tip}{paused}</span>'
        elif self.revealed and self.timed_level and self.time_left is not None:
            self._clock_html = ""
            self._timer_html = self.timer_html(self.time_left, self.level["time_limit"], final=True)
        elif self.revealed and self.round_secs is not None:
            self._clock_html = f'<span class="sd-dim">⏱ {self.round_secs:.1f} s</span>'
        else:
            self._clock_html = ""

    # ------------------------------------------------------------- hints
    def use_hint(self) -> None:
        if not self.round_active or self.busy or self.hints_used >= 3:
            return
        if self.hint_data is None:
            self.hint_data = game.hint(self.rnd.id)
        h = self.hint_data
        self.hints_used += 1
        n = self.hints_used
        if n == 1:
            k = h["fewest_fixes"]
            kinds = game.fixable_kinds(self.level["mode"])
            fake = sum(self.code.checks[i].kind not in kinds for i in self.observed)
            other = "blue" if "Z" in kinds else "amber"
            if h["lit"] == 0 and fake:
                line = (f"The only lit checks are {other}, and this level's noise can't light {other} checks: "
                        "they're lying sensors. The best move is no correction at all.")
            elif h["lit"] == 0:
                line = "No checks are lit. Whatever happened is invisible, so the best move is no correction at all."
            else:
                line = (f"The fewest-errors story needs <b>{k}</b> correction{'' if k == 1 else 's'} "
                        f"for the {h['lit']} lit check{'' if h['lit'] == 1 else 's'}.")
            if fake and h["lit"]:
                line += f" (Ignore the lit {other} check{'' if fake == 1 else 's'}: it can only be a lying sensor.)"
            st = self.rnd.params.get("stories")
            if st:
                line += f" The two stories need <b>{st[0]['flips']}</b> and <b>{st[1]['flips']}</b> flips."
        elif n == 2:
            for q in h["near_alarms"]:
                self.hint_rings[q] = AMBER
            line = "The errors sit on (or chain through) the qubits ringed in amber: the ones touching a lit check."
        else:
            f = h["one_fix"]
            if f is None:
                line = "Nothing to fix: submit with no marks."
            else:
                self.hint_rings = {f["qubit"]: GOOD}
                col, row = self.code.data_xy[f["qubit"]]
                line = (f"The most likely fix includes <b>{f['letter']}</b> on the qubit ringed in green "
                        f"(row {row + 1}, column {col + 1}).")
        self.hint_lines.append(f'{c(AMBER, f"<b>Hint {n}.</b>")} {line}')
        self.hint_text.content = "<br>".join(self.hint_lines) + (
            f'<br><span class="sd-faint">−{game.HINT_COST} per hint, taken from this round\'s points</span>')
        self.hint_btn.text = f"Hint {n + 1} (−{game.HINT_COST})" if n < 3 else "No more hints"
        self.hint_btn.set_enabled(n < 3)
        self.draw_board()

    # ------------------------------------------------------------- record
    def refresh_record(self) -> None:
        r = self.record
        if not r["rounds"]:
            self.record_html.content = ('<span class="sd-dim" style="font-size:12.5px">Play any level to start your '
                                        "record. Every round counts.</span>")
            return
        n = r["rounds"]

        def row(k, v, col="#E6EDF6"):
            return f'<div class="sd-row"><span>{k}</span><span class="v" style="color:{col}">{v}</span></div>'

        self.record_html.content = (
            row("Rounds played", n)
            + row("You saved the qubit", f"{r['you']} ({r['you'] / n:.0%})", AMBER)
            + row("The decoder saved it", f"{r['dec']} ({r['dec'] / n:.0%})", CYAN)
            + row("You beat the decoder", r["beat"], GOOD)
            + row("The decoder beat you", r["lost_to"], BAD)
            + row("Right calls (same story as MWPM)", f"{r['good_calls']} of {n}")
            + row("Best streak", f"×{r['best_streak']}"))

    # ------------------------------------------------------------- tutorial
    def build_tutorial(self) -> None:
        self.tut_pages = tutorial_pages()
        with ui.dialog() as self.tut_dlg, ui.card().classes("sd-card p-6 gap-4") \
                .style("width:min(780px,95vw);max-width:820px;background:#111823"):
            self.tut_body = ui.html("", sanitize=False).classes("w-full")
            with ui.row().classes("w-full items-center justify-between no-wrap"):
                self.tut_dots = ui.html("", sanitize=False)
                with ui.row().classes("gap-2 no-wrap"):
                    self.tut_back = btn("← Back", lambda: self.tut_step(-1), "ghost", "small")
                    btn("Skip", self.close_tutorial, "ghost", "small")
                    self.tut_next = btn("Next →", lambda: self.tut_step(1), "primary", "small")
        self.tut_dlg.on_value_change(lambda e: self._tutorial_toggled(e.value))

    def _tutorial_toggled(self, is_open: bool) -> None:
        """Pause the round timer while the rules are open."""
        if is_open and self.round_active and self.paused_at is None:
            self.paused_at = time.perf_counter()
        elif not is_open and self.paused_at is not None and self.viewing is None:
            if self.round_t0 is not None:
                self.round_t0 += time.perf_counter() - self.paused_at
            self.paused_at = None

    def open_tutorial(self) -> None:
        self.tut_page = 0
        self.render_tutorial()
        self.tut_dlg.open()

    def close_tutorial(self) -> None:
        self.tut_dlg.close()

    def tut_step(self, delta: int) -> None:
        nxt = self.tut_page + delta
        if nxt >= len(self.tut_pages):
            self.close_tutorial()
        elif nxt >= 0:
            self.tut_page = nxt
            self.render_tutorial()

    def render_tutorial(self) -> None:
        kicker, title, text, art = self.tut_pages[self.tut_page]
        last = self.tut_page == len(self.tut_pages) - 1
        self.tut_body.content = (
            f'<div class="sd-kicker">{kicker}</div>'
            f'<div class="sd-display" style="font-size:22px;font-weight:700;margin:4px 0 14px;color:#E6EDF6">{title}</div>'
            f'<div style="display:flex;gap:22px;align-items:center;flex-wrap:wrap">'
            + (f'<div style="display:flex;gap:10px;flex-shrink:0">{art}</div>' if art else "")
            + f'<div class="sd-body" style="flex:1;min-width:260px;font-size:14px;line-height:1.6">{text}</div></div>')
        self.tut_dots.content = "".join(
            f'<span style="display:inline-block;width:8px;height:8px;border-radius:99px;margin-right:6px;'
            f'background:{AMBER if i == self.tut_page else "#2C3A4F"}"></span>' for i in range(len(self.tut_pages)))
        self.tut_back.set_enabled(self.tut_page > 0)
        self.tut_next.text = "Let's play" if last else "Next →"

    # ------------------------------------------------------------- keyboard
    async def on_key(self, e) -> None:
        if not e.action.keydown or e.action.repeat:
            return
        if self.tut_dlg.value:
            if e.key.arrow_right or e.key.enter or e.key.space:
                self.tut_step(1)
            elif e.key.arrow_left:
                self.tut_step(-1)
            elif e.key.escape:
                self.close_tutorial()
            return
        if e.key.name in ("h", "H") and self.game_screen.visible:
            self.use_hint()
            return
        if e.key.escape:
            if self.adv_screen.visible and self.adversary.viewing is not None:
                self.adversary.return_to_current()
            elif self.viewing is not None:
                self.return_to_current()
            else:
                self.request_exit()
            return
        if self.game_screen.visible and self.viewing is not None:
            if e.key.enter or e.key.space:
                self.return_to_current()
            return
        if self.adv_screen.visible:
            if e.key.backspace:
                self.adversary.undo()
            elif e.key.enter:
                if self.adversary.result is None:
                    await self.adversary.submit()
                else:
                    self.adversary.next_round()
        elif e.key.enter or e.key.space:
            if self.round_active:
                await self.submit()
            elif self.next_btn.visible and self.game_screen.visible and not self.busy:
                await self.on_next()
        elif e.key.backspace or e.key.name in ("c", "C"):
            self.clear_marks()

    # =====================================================================
    # Threshold Lab
    # =====================================================================
    def build_lab(self) -> None:
        with self.lab:
            with ui.column().classes("gap-2"):
                ui.html('<div class="sd-kicker">THRESHOLD LAB</div>', sanitize=False)
                self.lab_subtitle = ui.label().classes("sd-display text-[24px] font-bold leading-tight") \
                    .style("color:#E6EDF6")
            with ui.row().classes("w-full gap-5 items-stretch flex-col lg:flex-row lg:flex-nowrap"):
                with ui.column().classes("sd-card w-full p-4 gap-2 min-w-0"):
                    with ui.row().classes("w-full items-center justify-between gap-3"):
                        self.lab_card_title = ui.label("Logical error rate vs physical error rate")                             .classes("sd-display text-[16px] font-semibold")
                        with ui.element("div").classes("sd-seg"):
                            self.lab_seg_a = ui.button("Bit-flip", on_click=lambda: self.open_lab(False), color=None) \
                                .props("flat no-caps").classes("px-4")
                            self.lab_seg_b = ui.button("Basic vs Smart", on_click=lambda: self.open_lab(True), color=None) \
                                .props("flat no-caps").classes("px-4")
                            self.lab_seg_c = ui.button("Hook: N vs Z", on_click=self.open_hook_lab, color=None) \
                                .props("flat no-caps").classes("px-4")
                            self.lab_seg_d = ui.button("Decoder attacks", on_click=self.open_transfer_lab,
                                                       color=None).props("flat no-caps").classes("px-4")
                    self.chart_box = ui.element("div").classes("w-full")
                    self.set_chart(self.empty_chart())
                with ui.column().classes("sd-card w-full lg:w-[370px] lg:shrink-0 p-4"):
                    ui.label("What it shows").classes("sd-card-title")
                    self.lab_info = ui.html("", sanitize=False).classes("sd-body")

    @staticmethod
    def empty_chart() -> dict:
        pct = "v => Math.round(v * 100) + '%'"
        mono = "'JetBrains Mono', Consolas, monospace"
        axis = {"axisLabel": {"color": DIM, ":formatter": pct, "fontFamily": mono},
                "axisLine": {"lineStyle": {"color": "#2C3A4F"}},
                "splitLine": {"lineStyle": {"color": "#1A2433"}},
                "nameTextStyle": {"color": "#C9D3E0", "fontSize": 13}}
        return {
            "backgroundColor": "transparent",
            "animation": False,
            "textStyle": {"fontFamily": "'Inter', 'Segoe UI', sans-serif"},
            "grid": {"left": 70, "right": 40, "top": 56, "bottom": 70},
            "tooltip": {"trigger": "axis", ":valueFormatter": "v => (v * 100).toFixed(1) + '%'",
                        "backgroundColor": "#111823", "borderColor": "#2C3A4F", "textStyle": {"color": "#E6EDF6"}},
            "legend": {"top": 0, "textStyle": {"color": "#C9D3E0", "fontFamily": mono}, "icon": "roundRect"},
            "xAxis": {"type": "value", "min": 0, "max": 0.17, "name": "physical error rate p (chance each qubit flips)",
                      "nameLocation": "middle", "nameGap": 40, **axis},
            "yAxis": {"type": "value", "min": 0, "max": 0.35, "name": "logical error rate (data lost)",
                      "nameLocation": "middle", "nameGap": 50, **axis},
            "series": [],
        }

    async def open_lab(self, mixed: bool) -> None:
        self.lab_mixed = mixed
        self.show("lab")
        self.lab_seg_a.classes(add="" if mixed else "on", remove="on" if mixed else "")
        self.lab_seg_b.classes(add="on" if mixed else "", remove="" if mixed else "on")
        self.lab_seg_c.classes(remove="on")
        self.lab_seg_d.classes(remove="on")
        self.lab_card_title.text = "Logical error rate vs physical error rate"
        self.lab_subtitle.text = ("Mixed X/Y/Z noise: does linking amber and blue alarms beat the basic decoder?"
                                  if mixed else "Does a bigger surface code always protect better?")
        self.lab_info.content = '<span class="sd-dim">Simulating thousands of rounds for each code size…</span>'
        preset = LAB_MIXED if mixed else LAB_BITFLIP
        r = await run.io_bound(game.threshold, **preset)
        if self.lab_mixed != mixed:
            return  # the player switched views while this was computing
        self.draw_chart(r, mixed)

    def set_chart(self, opts: dict) -> None:
        """A fresh chart each time, so no line style leaks from the previous chart."""
        self.chart_box.clear()
        with self.chart_box:
            self.chart = ui.echart(opts).classes("w-full h-[450px]")

    async def open_hook_lab(self) -> None:
        self.lab_mixed = "hook"
        self.show("lab")
        self.lab_seg_a.classes(remove="on")
        self.lab_seg_b.classes(remove="on")
        self.lab_seg_c.classes(add="on")
        self.lab_seg_d.classes(remove="on")
        self.lab_card_title.text = "Logical error rate vs physical error rate"
        self.lab_subtitle.text = "Circuit-level noise: does the CNOT order matter?"
        self.lab_info.content = '<span class="sd-dim">Sampling thousands of noisy circuits…</span>'
        r = await run.io_bound(hook_lab_cached)
        if self.lab_mixed != "hook":
            return
        opts = self.empty_chart()
        opts["xAxis"].update({"max": 0.0105, "name": "physical error rate per location (p)",
                              "axisLabel": {"color": DIM, ":formatter": "v => (v * 100).toFixed(1) + '%'",
                                            "fontFamily": "'JetBrains Mono', monospace"}})
        opts["yAxis"].update({"type": "log", "min": 0.0001, "max": 0.1, "name": "logical error rate (log scale)",
                              "axisLabel": {"color": DIM, "fontFamily": "'JetBrains Mono', monospace",
                                            ":formatter": "v => +(v * 100).toPrecision(1) + '%'"}})
        opts["tooltip"][":valueFormatter"] = "v => (v * 100).toFixed(2) + '%'"
        series = []
        for cv in r["curves"]:
            d, s = cv["distance"], cv["schedule"]
            series.append({
                "name": f"d = {d} · {s}-order", "type": "line",
                "data": [[p, max(v, 1e-4)] for p, v in zip(r["ps"], cv["rate"])], "symbolSize": 7,
                "itemStyle": {"color": DIST_COLOR[3] if d == 3 else DIST_COLOR[7]},
                "lineStyle": {"width": 3.5 if s == "Z" else 2, "type": "solid" if s == "Z" else "dashed"},
            })
        opts["series"] = series
        self.set_chart(opts)
        e = r["eff"]
        i = r["ps"].index(0.004)
        n5 = next(cv for cv in r["curves"] if cv["distance"] == 5 and cv["schedule"] == "N")["rate"][i]
        z5 = next(cv for cv in r["curves"] if cv["distance"] == 5 and cv["schedule"] == "Z")["rate"][i]
        ratio = n5 / z5 if z5 else float("inf")
        self.lab_info.content = (
            f'<div class="sd-display" style="font-size:28px;font-weight:700;color:{AMBER}">{ratio:.0f}× more</div>'
            f'<div class="sd-dim" style="margin-bottom:14px">logical failures with N-order, d = 5, p = 0.4%</div>'
            "<b>Dashed</b> = N-order (hooks run along the logical column). <b>Solid</b> = Z-order.<br><br>"
            f"Effective distance (fewest faults for a silent logical flip): d = 5 drops from "
            f"<b>{e['5Z']}</b> to <b>{e['5N']}</b> with N-order, d = 3 from <b>{e['3Z']}</b> to <b>{e['3N']}</b>.<br><br>"
            "One fault on a check's helper qubit, between its CNOTs, is copied onto two data qubits. "
            "If those two sit in the same column, a single fault does the work of two. Same qubits, same "
            "decoder: only the gate order changed.<br><br>"
            f'<span class="sd-mono sd-faint" style="font-size:12px">{r["shots"]:,} sampled circuits per point · '
            "d rounds of syndrome measurement · MWPM on the circuit's error model</span>")

    async def open_transfer_lab(self) -> None:
        self.lab_mixed = "transfer"
        self.show("lab")
        for b in (self.lab_seg_a, self.lab_seg_b, self.lab_seg_c):
            b.classes(remove="on")
        self.lab_seg_d.classes(add="on")
        self.lab_card_title.text = "Attack transfer between decoders · d = 5 · N-order"
        self.lab_subtitle.text = "Decoder attacks: does an attack learned on one decoder beat the others?"
        self.lab_info.content = ('<span class="sd-dim">Training RL Noise against every decoder and replaying each '
                                 'attack on the others (about a minute the first time)…</span>')
        r = await run.io_bound(transfer_lab_cached)
        if self.lab_mixed != "transfer":
            return
        m = r["N"]
        names = ["MWPM", "Union-Find", "Correlated", "Correlated v1"]
        mono = "'JetBrains Mono', Consolas, monospace"
        data = [[j, i, None if v is None else round(100 * v)] for i, row in enumerate(m["matrix"])
                for j, v in enumerate(row)]
        opts = {
            "backgroundColor": "transparent", "animation": False,
            "grid": {"left": 150, "right": 30, "top": 30, "bottom": 96},
            "tooltip": {"backgroundColor": "#111823", "borderColor": "#2C3A4F", "textStyle": {"color": "#E6EDF6"},
                        ":formatter": "p => p.value[2] + '% of attacks learned vs ' + "
                                      f"{names}[p.value[1]] + ' also beat ' + {names}[p.value[0]]"},
            "xAxis": {"type": "category", "data": names, "name": "attack replayed against →",
                      "nameLocation": "middle", "nameGap": 34, "position": "bottom",
                      "nameTextStyle": {"color": "#C9D3E0", "fontSize": 13},
                      "axisLabel": {"color": "#C9D3E0", "fontFamily": mono}, "splitArea": {"show": False},
                      "axisLine": {"lineStyle": {"color": "#2C3A4F"}}},
            "yAxis": {"type": "category", "data": names, "inverse": True, "name": "learned against ↓",
                      "nameLocation": "start", "nameGap": 8, "nameTextStyle": {"color": "#C9D3E0", "fontSize": 13},
                      "axisLabel": {"color": "#C9D3E0", "fontFamily": mono},
                      "axisLine": {"lineStyle": {"color": "#2C3A4F"}}},
            "visualMap": {"min": 0, "max": 100, "show": True, "orient": "horizontal", "left": "center",
                          "bottom": 0, "itemWidth": 12, "itemHeight": 220, "text": ["100%", "0%"],
                          "textStyle": {"color": DIM, "fontFamily": mono},
                          "inRange": {"color": ["#0F1A26", "#3A2A10", "#8A5A12", "#F5A524"]}},
            "series": [{"type": "heatmap", "data": data,
                        "label": {"show": True, "color": "#E6EDF6", "fontFamily": mono, "fontSize": 14,
                                  "fontWeight": 600, ":formatter": "p => p.value[2] + '%'"},
                        "itemStyle": {"borderColor": "#0A0F17", "borderWidth": 3, "borderRadius": 6}}],
        }
        self.set_chart(opts)
        cnt = dict(zip(m["decoders"], m["counts"]))
        prv = dict(zip(m["decoders"], m["private"]))
        f = r["fix"]

        def pct(v):
            return f"{100 * v:.2f}%"

        self.lab_info.content = (
            '<div class="sd-kicker" style="margin-bottom:6px">READ IT BY ROW</div>'
            f"RL Noise trained {m['episodes']:,} attacks against each decoder (d = 5, N-order) and kept every "
            "distinct win. Each row shows how many of those attacks also beat the other decoders.<br><br>"
            f"<b>Union-Find</b>: {prv['uf']} of its {cnt['uf']} attacks beat it alone. Its weaknesses are its own, "
            "a <i>decoding</i> problem.<br>"
            f"<b>Correlated</b>: {m['matrix'][2][0] * 100:.0f}% of its attacks also beat MWPM. What's left is "
            "the shared N-order hook, a <i>circuit</i> problem.<br><br>"
            '<div class="sd-kicker" style="margin:4px 0 6px">RL FOUND A BUG, WE FIXED IT</div>'
            "RL Noise found that the first correlated decoder (<b>v1</b>) trusted its X-matching blindly: a Y "
            "fault plus a Z fault fooled it on <i>every</i> CNOT order, Z-order included. The fix: a Y-linked edge "
            "only gets cheaper if it touches a lit alarm, and only half price. Re-running RL Noise "
            "(6 runs × 8,000 attacks) on Z-order finds nothing now.<br><br>"
            f'<div class="sd-row"><span>The bug attack beats</span><span class="v">v1 '
            f'{"✓" if r["bug_beats"]["correlated_v1"] else "✗"} · fixed '
            f'{"✓" if r["bug_beats"]["correlated"] else "✗"}</span></div>'
            f'<div class="sd-row"><span>Logical errors, Z, p = 0.4%</span><span class="v">'
            f'v1 {pct(f["correlated_v1"]["Z0.004"])} → <span style="color:{GOOD}">'
            f'{pct(f["correlated"]["Z0.004"])}</span></span></div>'
            f'<div class="sd-row"><span>Logical errors, Z, p = 0.8%</span><span class="v">'
            f'v1 {pct(f["correlated_v1"]["Z0.008"])} → <span style="color:{GOOD}">'
            f'{pct(f["correlated"]["Z0.008"])}</span></span></div>'
            f'<div class="sd-row"><span>MWPM, same points</span><span class="v">{pct(f["mwpm"]["Z0.004"])} · '
            f'{pct(f["mwpm"]["Z0.008"])}</span></div>'
            '<div class="sd-dim" style="font-size:12.5px;margin-top:6px">The fix closed the hole <i>and</i> made '
            "the decoder more accurate on ordinary random noise.</div>")

    def draw_chart(self, r: dict, mixed: bool) -> None:
        ps = r["physical_error_rate"]
        opts = self.empty_chart()
        series = [{  # unprotected qubit: fails with probability p
            "name": "no code", "type": "line", "data": [[0, 0], [0.17, 0.17]], "symbol": "none",
            "lineStyle": {"color": "#5B6779", "type": "dotted", "width": 1.5}, "itemStyle": {"color": "#5B6779"},
        }]
        for curve in r["curves"]:
            d, smart = curve["distance"], curve["decoder"] == "smart"
            name = f"d = {d}" + ((" smart" if smart else " basic") if mixed else "")
            dashed = mixed and not smart
            series.append({
                "name": name, "type": "line", "data": [[p, v] for p, v in zip(ps, curve["logical_error_rate"])],
                "symbolSize": 7, "itemStyle": {"color": DIST_COLOR.get(d, "#ccc")},
                "lineStyle": {"width": 2 if dashed else 3.5, "type": "dashed" if dashed else "solid",
                              "opacity": 0.65 if dashed else 1},
            })
        info = ""
        if not mixed:
            a, b = r["curves"][0]["logical_error_rate"], r["curves"][-1]["logical_error_rate"]
            for k in range(len(ps) - 1):
                d0, d1 = b[k] - a[k], b[k + 1] - a[k + 1]
                if d0 < 0 <= d1:
                    pc = ps[k] + (ps[k + 1] - ps[k]) * d0 / (d0 - d1)
                    series[1]["markLine"] = {
                        "symbol": "none", "lineStyle": {"color": AMBER, "width": 1.5, "type": "solid"},
                        "label": {"formatter": f"threshold ≈ {pc:.1%}", "color": AMBER, "fontSize": 13,
                                  "fontFamily": "'JetBrains Mono', monospace"},
                        "data": [{"xAxis": pc}],
                    }
                    info = (f'<div class="sd-display" style="font-size:28px;font-weight:700;color:{AMBER}">'
                            f'p ≈ {pc:.1%}</div><div class="sd-dim" style="margin-bottom:14px">where the curves cross: '
                            "the <b>threshold</b></div>")
                    break
            info += ("<b>Left of the threshold</b>, bigger codes (d = 7) lose data far less often than small ones: "
                     "adding qubits helps.<br><br><b>Right of it</b>, bigger codes are <i>worse</i>: more qubits means "
                     "more places for errors to pile up.<br><br>That's why real quantum computers must push hardware "
                     "error rates below threshold <i>before</i> scaling up.<br><br>"
                     f'<span class="sd-mono sd-faint" style="font-size:12px">{r["shots"]:,} simulated rounds per point · '
                     "bit-flip noise · MWPM (PyMatching)</span>")
        else:
            d_max = max(cv["distance"] for cv in r["curves"])
            basic = next(cv for cv in r["curves"] if cv["distance"] == d_max and cv["decoder"] == "basic")
            smart = next(cv for cv in r["curves"] if cv["distance"] == d_max and cv["decoder"] == "smart")
            k = min(range(len(ps)), key=lambda i: abs(ps[i] - 0.10))
            b, s = basic["logical_error_rate"][k], smart["logical_error_rate"][k]
            gain = 1 - s / b if b else 0
            info = (f'<div class="sd-display" style="font-size:28px;font-weight:700;color:{GOOD}">{gain:.0%} fewer'
                    f'</div><div class="sd-dim" style="margin-bottom:14px">failures for the smart decoder at '
                    f"p = {ps[k]:.0%}, d = {d_max}</div>"
                    "<b>Solid lines</b> = smart (Y-aware) decoder. <b>Dashed lines</b> = basic decoder, on the same "
                    "random errors.<br><br>"
                    f"On the {d_max}×{d_max} code the basic decoder loses the data in {c(BAD, f'{b:.1%}')} of rounds, "
                    f"the smart one in {c(GOOD, f'{s:.1%}')}.<br><br>"
                    "The smart decoder links amber and blue alarms: when one qubit explains both, it's probably a Y "
                    "error. The bigger the board, the more ambiguous patterns that clue resolves.<br><br>"
                    "This is the weakness you can exploit in <b>Full Storm</b> against the basic decoder.<br><br>"
                    f'<span class="sd-mono sd-faint" style="font-size:12px">{r["shots"]:,} simulated rounds per point · '
                    "X/Y/Z noise · PyMatching</span>")
        opts["series"] = series
        self.set_chart(opts)
        self.lab_info.content = info


@ui.page("/")
def index() -> None:
    GameView()


# a quick way to see the shapes for any distance without playing (handy when restyling)
@ui.page("/board/{distance}")
def board_preview(distance: int) -> None:
    ui.add_css(PAGE_CSS)
    code = build(distance)
    ui.interactive_image(size=board.size(code), sanitize=False,
                         content=board.render(code, {0, 1}, {0: "X", 1: "Z", 2: "Y"})).classes("w-[600px]")
