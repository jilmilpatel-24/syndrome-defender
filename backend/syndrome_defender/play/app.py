"""Syndrome Defender, the game itself, written in Python with NiceGUI (it shows up as a web page).

Screens:
    menu   -> pick a level, pick your rival decoder, or open the Threshold Lab
    game   -> 5 rounds per level: read the lit checks, mark corrections, submit, see the reveal
    lab    -> charts: the threshold (bit-flip noise) and basic vs smart decoder (X/Y/Z noise)

All the physics lives in the existing backend modules (game.py, noise.py, decoder.py, surface_code.py):
this file only draws things and reacts to clicks.
"""

from __future__ import annotations

import threading

from nicegui import app, run, ui

from .. import game
from ..surface_code import build
from . import board

ROUNDS_PER_LEVEL = 5
PHYSICAL_RATES = [0.02, 0.04, 0.06, 0.08, 0.10, 0.12, 0.14, 0.16]
LAB_BITFLIP = dict(distances=[3, 5, 7], ps=PHYSICAL_RATES, mode="bitflip", shots=20000, decoders=["basic"])
LAB_MIXED = dict(distances=[3, 5, 7], ps=PHYSICAL_RATES, mode="depolarizing", shots=3000, decoders=["basic", "smart"])

# colours for text (same palette as the board)
GOOD, BAD, WARN, CYAN, DIM = "#4ADE80", "#FF5C7A", "#FFC857", "#22D3EE", "#9AA4B8"
DIST_COLOR = {3: "#FFB23F", 5: "#4F9DFF", 7: "#4ADE80"}

PAGE_CSS = board.CSS + """
body, .q-page { background: #0E1320; }
.sd-card { background: #171E2E; border-radius: 12px; }
.sd-title { font-size: 2.6rem; font-weight: 800; letter-spacing: 0.02em; color: #E8ECF4; }
.sd-dim { color: #9AA4B8; }
.sd-text { color: #E8ECF4; font-size: 1.02rem; line-height: 1.45; }
.sd-board img, .sd-board svg { cursor: pointer; }

"""


def c(color: str, text: str) -> str:
    """Coloured text snippet for ui.html."""
    return f'<span style="color:{color}">{text}</span>'


def _warm_lab_cache() -> None:
    """Compute both Threshold Lab charts once in the background, so the lab opens instantly."""
    for preset in (LAB_BITFLIP, LAB_MIXED):
        game.threshold(**preset)


app.on_startup(lambda: threading.Thread(target=_warm_lab_cache, daemon=True).start())


class GameView:
    """One player's game (each browser tab gets its own)."""

    def __init__(self) -> None:
        self.opponent = "basic"  # or "smart"
        self.level: dict | None = None
        self.round_no = self.score = self.player_saves = self.decoder_saves = self.beat = 0
        self.y_caught_total = self.y_seen_total = 0
        self.rnd = None                      # the current game.Round
        self.code = None                     # its SurfaceCode
        self.observed: set[int] = set()      # lit checks as measured
        self.marks: dict[int, str] = {}      # player's corrections
        self.round_active = self.busy = self.level_finished = False
        self.revealed = False
        self.lab_mixed = False

        ui.add_css(PAGE_CSS)
        ui.colors(primary="#3B82F6", secondary="#2D3A57")  # button colours: blue / dark slate
        ui.keyboard(on_key=self.on_key)
        with ui.column().classes("w-full max-w-[1400px] mx-auto p-6 gap-4"):
            self.menu = ui.column().classes("w-full gap-4")
            self.game_screen = ui.column().classes("w-full gap-4")
            self.lab = ui.column().classes("w-full gap-4")
        self.build_menu()
        self.build_game_screen()
        self.build_lab()
        self.show("menu")

    # =====================================================================
    # Screens
    # =====================================================================
    def show(self, name: str) -> None:
        self.menu.set_visibility(name == "menu")
        self.game_screen.set_visibility(name == "game")
        self.lab.set_visibility(name == "lab")
        if name == "menu":
            self.round_active = False

    # ------------------------------------------------------------- menu
    def build_menu(self) -> None:
        with self.menu:
            ui.label("SYNDROME DEFENDER").classes("sd-title")
            ui.label("Protect a logical qubit with the surface code. Read the syndrome, find the errors, "
                     "and beat a real decoder.").classes("sd-dim text-lg")
            with ui.row().classes("w-full gap-6 items-stretch flex-col md:flex-row md:flex-nowrap"):
                with ui.column().classes("sd-card p-5 gap-3 w-full md:w-3/5"):
                    for lv in game.LEVELS:
                        noise = {"bitflip": "bit-flips (X)", "phaseflip": "phase-flips (Z)"}.get(lv["mode"], "X, Y and Z errors")
                        extra = f" · faulty sensors {lv['measurement_error']:.0%}" if lv["measurement_error"] else ""
                        with ui.button(on_click=lambda lv=lv: self.start_level(lv)).props("no-caps unelevated align=left") \
                                .classes("w-full").props("color=secondary").style("padding:10px 16px"):
                            ui.html(f'<b style="font-size:1.1rem">{lv["id"]}. {lv["name"]}</b>'
                                    f'&nbsp;&nbsp;<span style="color:{DIM}; font-size:0.85rem">distance {lv["distance"]} · '
                                    f'{noise} · p = {lv["p"]:.0%}{extra}</span>', sanitize=False)
                with ui.column().classes("sd-card p-5 gap-4 w-full md:w-2/5 justify-between"):
                    ui.html(
                        "<div class='sd-text'><b>How it works</b><br><br>"
                        "Each round, noise flips some hidden qubits. You only see which <b>checks</b> light up: "
                        "the <i>syndrome</i>.<br><br>"
                        "Click the qubits you think flipped, then compare your answer with a "
                        "<b>Minimum-Weight Perfect Matching</b> decoder.<br><br>"
                        "Syndromes come from a real <b>Qiskit</b> stabilizer circuit on the Aer simulator.</div>",
                        sanitize=False)
                    with ui.column().classes("w-full gap-3"):
                        self.rival_btn = ui.button(on_click=self.toggle_rival).props("no-caps unelevated") \
                            .classes("w-full").props("color=secondary").style("font-size:1.05rem")
                        self.refresh_rival()
                        ui.button("Threshold Lab", on_click=lambda: self.open_lab(False)).props("no-caps unelevated") \
                            .classes("w-full").props("color=primary").style("font-size:1.1rem")

    def toggle_rival(self) -> None:
        self.opponent = "basic" if self.opponent == "smart" else "smart"
        self.refresh_rival()

    def refresh_rival(self) -> None:
        self.rival_btn.text = "Rival: Smart decoder (Y-aware)" if self.opponent == "smart" else "Rival: Basic decoder"

    @property
    def rival(self) -> str:
        return "Smart decoder" if self.opponent == "smart" else "Basic decoder"

    # ------------------------------------------------------------- game
    def build_game_screen(self) -> None:
        with self.game_screen:
            with ui.row().classes("sd-card w-full p-4 items-center justify-between gap-4"):
                with ui.column().classes("gap-1"):
                    self.level_title = ui.label().classes("text-2xl font-bold text-white")
                    self.lesson = ui.label().classes("sd-dim")
                self.round_label = ui.label().classes("text-xl text-white")
                self.score_html = ui.html("", sanitize=False).classes("text-right")
            with ui.row().classes("w-full gap-6 items-start flex-col md:flex-row md:flex-nowrap"):
                with ui.column().classes("w-full md:w-3/5 gap-3 items-center"):
                    self.board_box = ui.column().classes("sd-board w-full items-center")
                    with ui.row().classes("w-full items-center justify-between gap-3"):
                        self.live = ui.html("", sanitize=False).classes("sd-text")
                        with ui.row().classes("gap-2 no-wrap"):
                            ui.button("Menu", on_click=lambda: self.show("menu")).props("no-caps unelevated") \
                                .props("color=secondary")
                            self.clear_btn = ui.button("Clear", on_click=self.clear_marks).props("no-caps unelevated") \
                                .props("color=secondary")
                            self.submit_btn = ui.button("Submit", on_click=self.submit).props("no-caps unelevated") \
                                .props("color=primary")
                with ui.column().classes("sd-card w-full md:w-2/5 p-5 gap-3 md:min-h-[560px]"):
                    self.side_title = ui.html("", sanitize=False).classes("text-2xl font-bold")
                    self.side_body = ui.html("", sanitize=False).classes("sd-text")
                    ui.space()
                    self.side_stats = ui.html("", sanitize=False).classes("sd-dim")
                    self.next_btn = ui.button("Next round ►", on_click=self.on_next).props("no-caps unelevated") \
                        .classes("w-full").props("color=primary").style("font-size:1.1rem")
        self.img = None
        self.img_distance = 0

    def set_side(self, title: str, body: str, stats: str = "") -> None:
        self.side_title.content = f'<span style="color:#E8ECF4">{title}</span>' if "<span" not in title else title
        self.side_body.content = body
        self.side_stats.content = stats

    def update_hud(self) -> None:
        if not self.level:
            return
        self.round_label.text = f"Round {min(self.round_no, ROUNDS_PER_LEVEL)} / {ROUNDS_PER_LEVEL}"
        self.score_html.content = (f'<div style="color:#E8ECF4;font-size:1.5rem;font-weight:700">Score {self.score}</div>'
                                   f'<div style="color:{DIM}">You {self.player_saves} · {self.rival} {self.decoder_saves}</div>')

    async def start_level(self, lv: dict) -> None:
        self.level = lv
        self.round_no = self.score = self.player_saves = self.decoder_saves = self.beat = 0
        self.y_caught_total = self.y_seen_total = 0
        self.level_finished = False
        self.level_title.text = f"Level {lv['id']}: {lv['name']}"
        self.lesson.text = lv["lesson"]
        self.show("game")
        await self.next_round()

    async def next_round(self) -> None:
        if self.round_no >= ROUNDS_PER_LEVEL:
            self.finish_level()
            return
        self.round_no += 1
        self.busy, self.round_active, self.revealed = True, False, False
        self.update_hud()
        self.next_btn.set_visibility(False)
        self.set_side("Measuring…", "Running the syndrome-extraction circuit on the Qiskit Aer simulator.")
        lv = self.level
        try:
            self.rnd = await run.io_bound(game.new_round, lv["distance"], lv["p"], lv["mode"], lv["measurement_error"])
        except Exception as e:  # noqa: BLE001 - show any problem to the player instead of crashing
            self.busy = False
            self.set_side(c(BAD, "Something went wrong"), str(e))
            self.level_finished = True
            self.next_btn.text = "Back to menu"
            self.next_btn.set_visibility(True)
            return
        self.code = self.rnd.code
        self.observed = {i for i, v in enumerate(self.rnd.observed_syndrome) if v}
        self.marks = {}
        self.busy, self.round_active = False, True
        self.submit_btn.enable()
        self.clear_btn.enable()
        self.draw_board()
        self.set_side("Your move", self.how_to_play(), self.legend())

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

    def draw_board(self, truth=None, decoder=None, lit=None) -> None:
        lit = self.shown_lit() if lit is None else lit
        svg = board.render(self.code, lit, self.marks, truth, decoder)
        if self.img is None or self.img_distance != self.code.distance:
            self.board_box.clear()
            with self.board_box:
                self.img = ui.interactive_image(size=board.size(self.code), content=svg, sanitize=False,
                                                on_mouse=self.on_board_mouse, events=["mousedown"]) \
                    .classes("w-full").style(f"max-width:{110 * self.code.distance + 120}px")
                self.img.on("contextmenu.prevent", lambda: None)
            self.img_distance = self.code.distance
        else:
            self.img.content = svg
        if self.round_active:
            n = len(lit)
            self.live.content = (c(GOOD, "All checks dark.") + " Submit when ready." if n == 0 else
                                 f'{c(WARN, str(n))} check{"" if n == 1 else "s"} still lit · '
                                 f'{len(self.marks)} correction{"" if len(self.marks) == 1 else "s"} marked')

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
            "bitflip": f"<b>Click</b> a qubit to mark an {c(board.MARK['X'], 'X')} correction (click again to remove).",
            "phaseflip": f"<b>Click</b> a qubit to mark a {c(board.MARK['Z'], 'Z')} correction (click again to remove).",
        }.get(mode, f"<b>Click</b> a qubit to cycle {c(board.MARK['X'], 'X')} → {c(board.MARK['Z'], 'Z')} → "
                    f"{c(board.MARK['Y'], 'Y')} → none.")
        y_hint = (f"<br><br>{c(GOOD, 'Y Hunter:')} a qubit that explains an amber AND a blue alarm is probably a "
                  "<b>Y</b> error. Mark it as Y for <b>+25</b>. The basic decoder can't connect the two colours."
                  if mode == "depolarizing" else "")
        sensors = (f"<br><br>{c(WARN, 'Careful: some sensors lie. A lit check may be a false alarm.')}"
                   if self.level["measurement_error"] else "")
        return ("Noise hit some hidden qubits. The glowing checks tell you <i>where error chains end</i>.<br><br>"
                f"{click} <b>Right-click</b> clears a qubit.<br><br>"
                "Checks go dark once your marks explain them. Press <b>Submit</b> (or Space) when you think "
                "you've found it." + y_hint + sensors)

    @staticmethod
    def legend() -> str:
        return (f"{c(board.Z_ON, '■ Z-check')}: lights up for X (bit-flip) errors<br>"
                f"{c(board.X_ON, '■ X-check')}: lights up for Z (phase-flip) errors<br>"
                "A Y error is both, so it lights up both kinds.")

    # ------------------------------------------------------------- submit & reveal
    async def submit(self) -> None:
        if not self.round_active or self.busy:
            return
        self.busy, self.round_active = True, False
        self.submit_btn.disable()
        self.clear_btn.disable()
        x_flips = [q for q, m in self.marks.items() if m in ("X", "Y")]
        z_flips = [q for q, m in self.marks.items() if m in ("Z", "Y")]
        res = await run.io_bound(game.submit, self.rnd.id, x_flips, z_flips, self.opponent)
        self.busy, self.revealed = False, True
        self.show_result(res)

    def show_result(self, res: dict) -> None:
        dec = res["decoder"]
        dx, dz = set(dec["x_flips"]), set(dec["z_flips"])
        dec_letters = {q: ("Y" if q in dx and q in dz else "X" if q in dx else "Z") for q in dx | dz}
        self.draw_board(truth=res["true_error"]["labels"], decoder=dec_letters, lit=set(res["true_syndrome"]))
        self.live.content = ""

        gained = 0
        if res["player"]["success"]:
            self.player_saves += 1
            gained += 100
        if dec["success"]:
            self.decoder_saves += 1
        if res["verdict"] == "player_beat_decoder":
            self.beat += 1
            gained += 50
        y_bonus = 25 * res["y_caught"]
        gained += y_bonus
        self.y_caught_total += res["y_caught"]
        self.y_seen_total += res["y_total"]
        self.score += gained

        rival = self.rival.lower()
        title = {
            "player_beat_decoder": c(GOOD, f"You beat the {rival}!"),
            "both_saved": c(GOOD, "Qubit saved!"),
            "decoder_won": c(BAD, f"The {rival} won this one"),
        }.get(res["verdict"], c(BAD, "Logical qubit lost"))

        body = f"<b>You:</b> {self.explain(res['player'])}<br><br><b>{self.rival}:</b> {self.explain(dec)}"
        if res["y_total"]:
            n = res["y_total"]
            errs = "1 Y error" if n == 1 else f"{n} Y errors"
            if res["y_caught"] == n:
                body += f"<br><br>{c(GOOD, 'Y Hunter!')} You spotted {errs} (bit-flip AND phase-flip on one qubit): <b>+{y_bonus}</b>."
            elif res["y_caught"]:
                body += f"<br><br>{c(GOOD, 'Y Hunter:')} you caught {res['y_caught']} of {errs}: <b>+{y_bonus}</b>."
            else:
                body += (f"<br><br>{c(GOOD, 'Missed Y:')} this round had {errs}. A qubit lighting amber and blue "
                         "together is a Y. Click it 3 times to mark Y (+25 each).")
            body += f" The {rival} fixed {res['y_caught_by_decoder']} of them as Y."
        truth_x, truth_z = set(res["true_error"]["x"]), set(res["true_error"]["z"])
        if dec["success"] and (dx != truth_x or dz != truth_z):
            body += (f"<br><br>{c(CYAN, 'Notice:')} the decoder's fix isn't the same as the real error, but it still "
                     "works. The difference is a stabilizer (a check pattern), and that doesn't change the stored data.")
        if self.level["measurement_error"] and self.observed != set(res["true_syndrome"]):
            body += f"<br><br>{c(WARN, 'Some sensors lied this round:')} the lit checks you saw weren't the true syndrome."

        stats = (f"{c(board.TRUE_ERROR, '○ red ring')} = where the real error was<br>"
                 f"{c(CYAN, '● cyan badge')} = decoder's correction<br><br>"
                 f"+{gained} points · You {self.player_saves} vs {self.rival} {self.decoder_saves}")
        self.set_side(title, body, stats)
        self.update_hud()
        self.next_btn.text = "Finish level ►" if self.round_no >= ROUNDS_PER_LEVEL else "Next round ►"
        self.next_btn.set_visibility(True)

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
            verdict = c(GOOD, f"You out-decoded the {rival}!")
        elif self.player_saves == self.decoder_saves:
            verdict = c(WARN, f"A tie with the {rival}.")
        else:
            verdict = c(BAD, f"The {rival} wins this level.")
        stats = (f"Score {self.score}<br>You saved {self.player_saves}/{ROUNDS_PER_LEVEL} · {self.rival} saved "
                 f"{self.decoder_saves}/{ROUNDS_PER_LEVEL}<br>Rounds where you beat it: {self.beat}")
        if self.y_seen_total:
            stats += f"<br>Y errors caught: {self.y_caught_total}/{self.y_seen_total}"
        self.set_side(f"Level {self.level['id']} complete", verdict + "<br><br>" + self.level["lesson"], stats)
        self.next_btn.text = "Back to levels"
        self.next_btn.set_visibility(True)

    # ------------------------------------------------------------- keyboard
    async def on_key(self, e) -> None:
        if not e.action.keydown or e.action.repeat:
            return
        if e.key.escape:
            self.show("menu")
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
            ui.label("THRESHOLD LAB").classes("sd-title")
            self.lab_subtitle = ui.label().classes("sd-dim text-lg")
            with ui.row().classes("w-full gap-6 items-stretch flex-col md:flex-row md:flex-nowrap"):
                with ui.column().classes("sd-card w-full md:w-3/5 p-4"):
                    self.chart = ui.echart(self.empty_chart()).classes("w-full h-[560px]")
                with ui.column().classes("w-full md:w-2/5 gap-4"):
                    with ui.column().classes("sd-card p-5 w-full grow"):
                        self.lab_info = ui.html("", sanitize=False).classes("sd-text")
                    with ui.row().classes("w-full gap-2 no-wrap"):
                        ui.button("◄ Back", on_click=lambda: self.show("menu")).props("no-caps unelevated") \
                            .classes("grow").props("color=secondary")
                        ui.button("Bit-flip", on_click=lambda: self.open_lab(False)).props("no-caps unelevated") \
                            .classes("grow").props("color=primary")
                        ui.button("Basic vs Smart", on_click=lambda: self.open_lab(True)).props("no-caps unelevated") \
                            .classes("grow").props("color=primary")

    @staticmethod
    def empty_chart() -> dict:
        pct = "v => Math.round(v * 100) + '%'"
        return {
            "backgroundColor": "transparent",
            "animation": False,
            "grid": {"left": 70, "right": 90, "top": 50, "bottom": 70},
            "tooltip": {"trigger": "axis", ":valueFormatter": "v => (v * 100).toFixed(1) + '%'"},
            "legend": {"top": 0, "textStyle": {"color": "#E8ECF4"}},
            "xAxis": {"type": "value", "min": 0, "max": 0.17, "name": "physical error rate p (chance each qubit flips)",
                      "nameLocation": "middle", "nameGap": 40, "nameTextStyle": {"color": "#E8ECF4", "fontSize": 14},
                      "axisLabel": {"color": DIM, ":formatter": pct}, "splitLine": {"lineStyle": {"color": "#222B40"}}},
            "yAxis": {"type": "value", "min": 0, "max": 0.35, "name": "logical error rate (data lost)",
                      "nameLocation": "middle", "nameGap": 50, "nameTextStyle": {"color": "#E8ECF4", "fontSize": 14},
                      "axisLabel": {"color": DIM, ":formatter": pct}, "splitLine": {"lineStyle": {"color": "#222B40"}}},
            "series": [],
        }

    async def open_lab(self, mixed: bool) -> None:
        self.lab_mixed = mixed
        self.show("lab")
        self.lab_subtitle.text = ("Mixed X/Y/Z noise: does linking amber and blue alarms beat the basic decoder?"
                                  if mixed else "Does a bigger surface code always protect better? Let's measure it.")
        self.lab_info.content = "Simulating thousands of rounds for each code size…"
        preset = LAB_MIXED if mixed else LAB_BITFLIP
        r = await run.io_bound(game.threshold, **preset)
        if self.lab_mixed != mixed:
            return  # the player switched views while this was computing
        self.draw_chart(r, mixed)

    def draw_chart(self, r: dict, mixed: bool) -> None:
        ps = r["physical_error_rate"]
        opts = self.empty_chart()
        series = [{  # unprotected qubit: fails with probability p
            "name": "no code", "type": "line", "data": [[0, 0], [0.17, 0.17]], "symbol": "none",
            "lineStyle": {"color": "#5B6478", "type": "dotted", "width": 1.5}, "itemStyle": {"color": "#5B6478"},
        }]
        for curve in r["curves"]:
            d, smart = curve["distance"], curve["decoder"] == "smart"
            name = f"d = {d}" + ((" smart" if smart else " basic") if mixed else "")
            dashed = mixed and not smart
            series.append({
                "name": name, "type": "line", "data": [[p, v] for p, v in zip(ps, curve["logical_error_rate"])],
                "symbolSize": 6, "itemStyle": {"color": DIST_COLOR.get(d, "#ccc")},
                "lineStyle": {"width": 2 if dashed else 4, "type": "dashed" if dashed else "solid",
                              "opacity": 0.7 if dashed else 1},
            })
        info = ""
        if not mixed:
            a, b = r["curves"][0]["logical_error_rate"], r["curves"][-1]["logical_error_rate"]
            for k in range(len(ps) - 1):
                d0, d1 = b[k] - a[k], b[k + 1] - a[k + 1]
                if d0 < 0 <= d1:
                    pc = ps[k] + (ps[k + 1] - ps[k]) * d0 / (d0 - d1)
                    series[1]["markLine"] = {
                        "symbol": "none", "lineStyle": {"color": WARN, "width": 2, "type": "solid"},
                        "label": {"formatter": f"threshold ≈ {pc:.1%}", "color": WARN, "fontSize": 14},
                        "data": [{"xAxis": pc}],
                    }
                    info = f"The curves cross near {c(WARN, f'p ≈ {pc:.1%}')}: the <b>threshold</b>.<br><br>"
                    break
            info += ("<b>Left of the threshold</b>, bigger codes (d = 7) lose data far less often than small ones: "
                     "adding qubits helps.<br><br><b>Right of it</b>, bigger codes are <i>worse</i>: more qubits means "
                     "more places for errors to pile up.<br><br>That's why real quantum computers must push hardware "
                     "error rates below threshold <i>before</i> scaling up.<br><br>"
                     f'<span style="color:{DIM};font-size:0.85rem">{r["shots"]:,} simulated rounds per point · '
                     "bit-flip noise · MWPM decoder (PyMatching)</span>")
        else:
            d_max = max(cv["distance"] for cv in r["curves"])
            basic = next(cv for cv in r["curves"] if cv["distance"] == d_max and cv["decoder"] == "basic")
            smart = next(cv for cv in r["curves"] if cv["distance"] == d_max and cv["decoder"] == "smart")
            k = min(range(len(ps)), key=lambda i: abs(ps[i] - 0.10))
            b, s = basic["logical_error_rate"][k], smart["logical_error_rate"][k]
            gain = 1 - s / b if b else 0
            info = ("<b>Solid lines</b> = smart (Y-aware) decoder.<br><b>Dashed lines</b> = basic decoder, on the same "
                    "random errors.<br><br>"
                    f"At p = {ps[k]:.0%} on the {d_max}×{d_max} code the basic decoder loses the data in {c(BAD, f'{b:.1%}')} "
                    f"of rounds, the smart one in {c(GOOD, f'{s:.1%}')}: <b>{gain:.0%} fewer failures</b>.<br><br>"
                    "The smart decoder links amber and blue alarms: when one qubit explains both, it's probably a Y "
                    "error. The bigger the board, the more ambiguous patterns that clue resolves.<br><br>"
                    "This is the weakness you can exploit in <b>Full Storm</b> against the basic decoder.<br><br>"
                    f'<span style="color:{DIM};font-size:0.85rem">{r["shots"]:,} simulated rounds per point · '
                    "X/Y/Z noise · PyMatching</span>")
        opts["series"] = series
        self.chart.options.clear()
        self.chart.options.update(opts)
        self.chart.update()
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
