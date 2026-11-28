"""The Adversary screen: the player is the NOISE. Break the Architect's circuit as cheaply as possible.

A match is 5 rounds. Each round the Architect (the other player, or you) picks the board size, the CNOT
order and the decoder; then Noise drops faults into the syndrome-measurement circuit, within a budget of
"improbability" bits, and submits. Noise scores if the decoder ends up flipping the logical qubit.
"""

from __future__ import annotations

import math

from nicegui import run, ui

from .. import adversary as adv
from .. import circuit_noise as cn
from .. import arms_race as ar
from .. import rl_noise as rl
from . import adversary_board, board

ROUNDS = 5
RL_EPISODES, RL_CHUNK = 6000, 512
AMBER, GOOD, BAD, CYAN, DIM = "#F5A524", "#34D399", "#F87171", "#38BDF8", "#8B97A8"

TOOLS = {
    "data": ("Data Pauli (X / Y / Z)", "Error on a data qubit before the round"),
    "cnot": ("Mid-CNOT fault (may hook)", "Error on a check's helper qubit between its CNOTs"),
    "meas": ("Measurement flip", "A check reports the wrong value"),
    "idle": ("Idle decoherence", "Data error halfway through the check CNOTs"),
}

CSS = """
.sd-pal { width: 100%; display: flex; justify-content: space-between; align-items: center; padding: 8px 12px;
          border-radius: 10px; background: #161F2C; border: 1px solid var(--line); cursor: pointer;
          font-size: 13px; color: var(--text); transition: border-color .15s, background .15s; }
.sd-pal:hover { border-color: #3B4C66; }
.sd-pal.on { border-color: rgba(245,165,36,.75); background: rgba(245,165,36,.08); }
.sd-pal .cost { font-family: 'JetBrains Mono', monospace; font-size: 11.5px; color: var(--amber); }
.sd-tl { display: flex; gap: 6px; flex-wrap: wrap; }
.sd-tl .q-btn { min-height: 28px; padding: 0 10px; border-radius: 8px !important; font-family: 'JetBrains Mono', monospace;
                font-size: 11.5px; text-transform: none; background: #161F2C !important; color: var(--dim) !important;
                border: 1px solid var(--line); }
.sd-tl .q-btn.on { color: var(--amber) !important; border-color: rgba(245,165,36,.6); background: rgba(245,165,36,.08) !important; }
.sd-tl .q-btn.has { color: var(--text) !important; }
.sd-seg.small .q-btn { min-height: 28px; font-size: 12px; padding: 0 8px; }
.sd-seg .q-btn.disabled { opacity: .45 !important; }
.sd-pc { position: absolute; border-radius: 7px; display: flex; align-items: center; justify-content: center;
         font-family: 'JetBrains Mono', monospace; font-weight: 700; font-size: 18px; cursor: pointer;
         border: 1.5px solid; transition: transform .1s, box-shadow .15s; user-select: none; }
.sd-pc:hover { transform: scale(1.05); }
.sd-pc.sel { box-shadow: 0 0 0 3px #38BDF8, 0 0 18px rgba(56,189,248,.5); }
.sd-pc.busy { pointer-events: none; opacity: .7; }
"""


def _c(color: str, text: str) -> str:
    return f'<span style="color:{color}">{text}</span>'


def seg(options: list[tuple[str, str]], on_pick, small: bool = True) -> tuple[ui.element, dict]:
    """Segmented toggle. Returns (container, {value: button})."""
    buttons = {}
    with ui.element("div").classes("sd-seg w-full" + (" small" if small else "")) as box:
        for value, label in options:
            buttons[value] = ui.button(label, on_click=lambda v=value: on_pick(v), color=None).props("flat no-caps")
    return box, buttons


def mark(buttons: dict, value) -> None:
    for v, b in buttons.items():
        b.classes(add="on" if v == value else "", remove="" if v == value else "on")


class AdversaryView:
    def __init__(self, host, container) -> None:
        self.host = host  # the GameView (top bar, buttons, screen switching)
        self.d, self.schedule, self.decoder = 5, "N", "mwpm"
        self.round = 1
        self.noise_pts = self.arch_pts = 0
        self.faults: list[tuple[tuple, str]] = []
        self.t = 1
        self.view = "Z"
        self.tool, self.tool_pauli, self.tool_k = "data", "X", 2
        self.result: dict | None = None
        self.ai_used = False
        self.submitted_to_board = False
        self.history: list[dict] = []   # submitted rounds of this match, for review
        self.viewing: int | None = None  # round being reviewed (None = the live round)
        self._live: dict = {}
        self.img = None
        self.img_d = 0
        ui.add_css(CSS)
        with container:
            self.build()
        self.refresh_all()

    # ------------------------------------------------------------------ derived values
    @property
    def mem(self) -> cn.Memory:
        return cn.memory(self.d, self.schedule)

    @property
    def budget(self) -> float:
        return adv.budget(self.d)

    @property
    def spent(self) -> float:
        return sum(adv.fault_cost(k) for k, _ in self.faults)

    @property
    def locked(self) -> bool:
        return bool(self.faults) or self.result is not None or self.viewing is not None

    # ------------------------------------------------------------------ layout
    def build(self) -> None:
        with ui.row().classes("w-full gap-5 items-stretch flex-col lg:flex-row lg:flex-nowrap"):
            with ui.column().classes("sd-card w-full p-4 gap-2 min-w-0"):
                with ui.row().classes("w-full items-center justify-between gap-3"):
                    self.board_title = ui.html("", sanitize=False)
                    self.board_meta = ui.label().classes("sd-mono sd-faint text-[12.5px]")
                with ui.row().classes("w-full items-center justify-between gap-3"):
                    self.timeline = ui.element("div").classes("sd-tl")
                    with ui.element("div").classes("w-[230px]"):
                        _, self.view_btns = seg([("Z", "Z-checks"), ("X", "X-checks")], self.set_view)
                self.board_box = ui.column().classes("sd-board w-full items-center justify-start grow pt-2")
                self.hint = ui.html("", sanitize=False).classes("sd-mono text-[12.5px] w-full text-center")
                ui.html(self.legend(), sanitize=False).classes("w-full")

            with ui.column().classes("w-full lg:w-[380px] lg:shrink-0 gap-3"):
                with ui.element("div").classes("sd-status w-full") as self.status_box:
                    self.status_title = ui.html("", sanitize=False).classes("sd-status-title")
                    self.status_body = ui.html("", sanitize=False).classes("sd-body")

                with ui.column().classes("sd-card p-4 gap-1 w-full"):
                    self.budget_html = ui.html("", sanitize=False).classes("w-full")

                with ui.column().classes("sd-card p-4 gap-2 w-full"):
                    ui.label("Fault palette").classes("sd-card-title")
                    self.pal_items = {}
                    for key, (label, _) in TOOLS.items():
                        with ui.element("div").classes("sd-pal").on("click", lambda k=key: self.set_tool(k)) as item:
                            ui.html(f'<span>{label}</span><span class="cost">{cn.FAULT_COST[key]:.1f} bits</span>',
                                    sanitize=False).classes("w-full flex justify-between")
                        self.pal_items[key] = item
                    with ui.row().classes("w-full gap-3 no-wrap items-center mt-1"):
                        self.pauli_box, self.pauli_btns = seg([(p, p) for p in cn.PAULIS], self.set_pauli)
                        self.k_box, self.k_btns = seg([(k, f"CNOT {k}") for k in (1, 2, 3)], self.set_k)
                    self.tool_help = ui.label().classes("sd-dim text-[12.5px]")
                    with ui.row().classes("w-full gap-2 no-wrap"):
                        self.ai_btn = self.host_btn("Ask AI Noise", self.ask_ai, "ghost", "small grow")
                        self.rl_btn = self.host_btn("Train RL Noise", self.train_rl, "ghost", "small grow")

                with ui.column().classes("sd-card p-4 gap-2 w-full"):
                    with ui.row().classes("w-full items-center justify-between"):
                        ui.label("Opponent · Architect").classes("sd-card-title").style("margin:0")
                        self.lock_label = ui.label().classes("sd-mono text-[12px]")
                    ui.label("Board").classes("text-[12px] sd-dim")
                    _, self.d_btns = seg([(3, "d = 3"), (5, "d = 5")], self.set_d)
                    ui.label("CNOT order of the X-checks").classes("text-[12px] sd-dim")
                    _, self.order_btns = seg([("N", "N-order"), ("Z", "Z-order")], self.set_order)
                    ui.label("Decoder").classes("text-[12px] sd-dim")
                    _, self.dec_btns = seg([("mwpm", "MWPM"), ("uf", "Union-Find"), ("correlated", "Correlated")],
                                           self.set_decoder)
                    self.arch_info = ui.html("", sanitize=False).classes("w-full")
                    with ui.row().classes("w-full gap-2 no-wrap"):
                        self.patch_btn = self.host_btn("You patch it", self.open_patch_game, "ghost", "small grow")
                        self.race_btn = self.host_btn("Watch AI arms race", self.open_arms_race, "ghost",
                                                      "small grow")

                with ui.row().classes("w-full gap-3 no-wrap"):
                    self.undo_btn = self.host_btn("Undo fault", self.undo, "ghost", "w-[38%]")
                    self.submit_btn = self.host_btn("Submit attack", self.submit, "primary", "grow")
                    self.lb_btn = self.host_btn("Leaderboard", self.open_leaderboard, "ghost", "w-[38%]")
                    self.next_btn = self.host_btn("Next round →", self.next_round, "primary", "grow")
                    self.return_btn = self.host_btn("← Back to the current round", self.return_to_current,
                                                    "primary", "grow")

    def host_btn(self, text, fn, kind, extra):
        return ui.button(text, on_click=fn, color=None).props("flat no-caps").classes(f"sd-btn {kind} {extra}")

    @staticmethod
    def legend() -> str:
        return ('<div class="sd-legend" style="justify-content:center">'
                f'<span><i class="sd-sw" style="background:{board.Z_LIT[0]};border:1px solid {board.Z_ON}"></i>Z-check</span>'
                f'<span><i class="sd-sw" style="background:{board.X_LIT[0]};border:1px solid {board.X_ON}"></i>X-check</span>'
                f'<span><i class="sd-dot" style="background:{AMBER}"></i>your faults</span>'
                f'<span><i class="sd-dot" style="border:2px solid {CYAN}"></i>decoder correction</span>'
                f'<span><i class="sd-dot" style="border:2px dashed {AMBER}"></i>logical chain</span>'
                '<span><i class="sd-dot" style="background:#FFE3A3"></i>alarm</span>'
                '</div>')

    # ------------------------------------------------------------------ controls
    def set_view(self, v: str) -> None:
        self.view = v
        self.refresh_board()

    def set_t(self, t: int) -> None:
        self.t = t
        self.refresh_timeline()
        self.refresh_board()

    def set_tool(self, k: str) -> None:
        self.tool = k
        self.refresh_palette()

    def set_pauli(self, p: str) -> None:
        self.tool_pauli = p
        self.refresh_palette()

    def set_k(self, k: int) -> None:
        self.tool_k = k
        self.refresh_palette()

    def _arch_change(self) -> bool:
        if self.locked:
            ui.notify("The Architect's choices are locked once faults are placed. Undo them first.", type="warning")
            return False
        return True

    def set_d(self, d: int) -> None:
        if self._arch_change():
            self.d = d
            self.t = 1
            if self.schedule not in cn.SCHEDULES:  # a per-check circuit only fits the board it was made for
                self.schedule = "N"
            self.refresh_all()

    def set_order(self, o: str) -> None:
        if self._arch_change():
            self.schedule = o
            self.refresh_all()

    def set_decoder(self, dec: str) -> None:
        if self._arch_change():
            self.decoder = dec
            self.refresh_all()

    # ------------------------------------------------------------------ placing faults
    def on_board_mouse(self, e) -> None:
        if self.result is not None:
            return
        code, T = self.mem.code, self.mem.rounds
        if self.tool in ("data", "idle"):
            q = board.qubit_at(code, e.image_x, e.image_y)
            if q is None:
                return
            if self.tool == "idle" and self.t > T:
                ui.notify("Idle errors happen during a round. Pick a round 1–%d on the timeline." % T)
                return
            key = (self.tool, self.t, q)
            pauli = self.tool_pauli
        else:
            c = adversary_board.check_at(code, e.image_x, e.image_y)
            if c is None:
                return
            if self.t > T:
                ui.notify("Only data faults can happen just before read-out. Pick a round on the timeline.")
                return
            if self.tool == "cnot":
                n_cnots = len(self.mem.cnot_order[c])
                key = ("cnot", self.t, c, min(self.tool_k, n_cnots - 1))
                pauli = self.tool_pauli
            else:
                key, pauli = ("meas", self.t, c), "X"
        existing = [f for f in self.faults if f[0] == key]
        if existing:
            self.faults.remove(existing[0])          # clicking the same place again removes the fault
            if existing[0][1] == pauli:
                self.refresh_all()
                return
        if self.spent + adv.fault_cost(key) > self.budget + 1e-9:
            ui.notify(f"Over budget: that fault costs {adv.fault_cost(key):.1f} bits, "
                      f"you have {self.budget - self.spent:.1f} left.", type="warning")
            self.refresh_all()
            return
        self.faults.append((key, pauli))
        self.refresh_all()

    def undo(self) -> None:
        if self.result is None and self.faults:
            self.faults.pop()
            self.refresh_all()

    async def ask_ai(self) -> None:
        if self.result is not None:
            return
        self.ai_btn.disable()
        self.hint.content = _c(DIM, "AI Noise is searching for the cheapest chain to break…")
        a = await run.io_bound(adv.ai_attack, self.d, self.schedule, self.decoder, 20)
        self.ai_btn.enable()
        if a is None or a["cost"] > self.budget + 1e-9:
            cost = f" (its best costs {a['cost']:.1f} bits)" if a else ""
            ui.notify(f"AI Noise found no attack within the {self.budget:.0f}-bit budget{cost}. "
                      "This circuit holds.", type="info", timeout=6000)
            self.refresh_hint()
            return
        self.faults = list(a["faults"])
        self.ai_used = True
        self.t = min(k[1] for k, _ in self.faults)
        ui.notify(f"AI Noise placed {a['n_faults']} fault(s), {a['cost']:.1f} bits. Submit to see it work. "
                  "(AI rounds don't go on the leaderboard.)", timeout=6000)
        self.refresh_all()

    # ------------------------------------------------------------------ RL Noise
    @staticmethod
    def rl_chart(budget: float) -> dict:
        mono = "'JetBrains Mono', Consolas, monospace"
        axis = {"axisLine": {"lineStyle": {"color": "#2C3A4F"}}, "splitLine": {"lineStyle": {"color": "#1A2433"}},
                "nameTextStyle": {"color": "#C9D3E0", "fontSize": 12}}
        lab = {"color": DIM, "fontFamily": mono}
        return {
            "backgroundColor": "transparent", "animation": False,
            "grid": {"left": 60, "right": 60, "top": 44, "bottom": 50},
            "tooltip": {"trigger": "axis", "backgroundColor": "#111823", "borderColor": "#2C3A4F",
                        "textStyle": {"color": "#E6EDF6"}},
            "legend": {"top": 0, "textStyle": {"color": "#C9D3E0", "fontFamily": mono}, "icon": "roundRect"},
            "xAxis": {"type": "value", "min": 0, "max": RL_EPISODES, "name": "attacks played (episodes)",
                      "nameLocation": "middle", "nameGap": 30, "axisLabel": lab, **axis},
            "yAxis": [
                {"type": "value", "min": 0, "max": 1, "name": "attacks that fool the decoder",
                 "nameLocation": "middle", "nameGap": 44,
                 "axisLabel": {**lab, ":formatter": "v => Math.round(v * 100) + '%'"}, **axis},
                {"type": "value", "min": 0, "max": math.ceil(budget + 5), "name": "greedy attack cost (bits)",
                 "nameLocation": "middle", "nameGap": 40, "axisLabel": lab, **axis, "splitLine": {"show": False}},
            ],
            "series": [
                {"name": "win rate", "type": "line", "showSymbol": False, "smooth": True, "data": [],
                 "lineStyle": {"color": AMBER, "width": 3}, "itemStyle": {"color": AMBER},
                 "areaStyle": {"color": "rgba(245,165,36,.10)"}},
                {"name": "its greedy attack (bits)", "type": "line", "yAxisIndex": 1, "step": "end", "data": [],
                 "showSymbol": True, "symbolSize": 5,
                 "lineStyle": {"color": CYAN, "width": 2}, "itemStyle": {"color": CYAN},
                 "markLine": {"silent": True, "symbol": "none", "data": [{"yAxis": budget}],
                              "lineStyle": {"color": BAD, "type": "dashed"},
                              "label": {"color": BAD, "formatter": "budget", "fontFamily": mono,
                                        "position": "insideStartTop"}}},
            ],
        }

    async def train_rl(self) -> None:
        """Train a fresh REINFORCE agent against the Architect's current circuit, with a live learning curve."""
        if self.result is not None:
            return
        d, sched, dec = self.d, self.schedule, self.decoder
        agent = rl.NoiseAgent(d, sched, dec, seed=int(self.round * 7919 + len(self.faults)))
        log = rl.TrainLog()
        state = {"attack": None, "stop": False}

        def use() -> None:
            a = state["attack"]
            if a is None or self.result is not None:
                return
            self.faults = list(a["faults"])
            self.ai_used = True
            self.t = min(k[1] for k, _ in self.faults)
            dlg.close()
            ui.notify(f"RL Noise placed {a['n_faults']} fault(s), {a['cost']:.1f} bits. Submit to see it work. "
                      "(AI rounds don't go on the leaderboard.)", timeout=6000)
            self.refresh_all()

        def close() -> None:
            state["stop"] = True
            dlg.close()

        with ui.dialog().props("persistent") as dlg, ui.card().classes("sd-card p-6 gap-3") \
                .style("min-width:760px;max-width:820px;background:#111823"):
            ui.html('<div class="sd-kicker">RL NOISE · POLICY GRADIENT</div>', sanitize=False)
            ui.label(f"Learning to break d = {d} · {sched}-order · {adv.DECODER_NAMES[dec]}") \
                .classes("sd-display text-[19px] font-semibold")
            ui.html(
                '<div class="sd-dim" style="font-size:13px">The agent starts as random noise. It only sees the '
                'alarms its faults have lit and picks the next fault; the decoder is a black box. Reward: fooling '
                'the decoder, more for fewer bits. Policy <span class="sd-mono">softmax(θ + W·alarms)</span>, '
                'trained with REINFORCE.</div>', sanitize=False).classes("w-full")
            chart = ui.echart(self.rl_chart(agent.budget)).classes("w-full h-[330px]")
            status = ui.html("", sanitize=False).classes("w-full sd-body")
            with ui.row().classes("w-full gap-3 no-wrap"):
                stop_btn = self.host_btn("Stop", lambda: state.update(stop=True), "ghost", "small w-[30%]")
                use_btn = self.host_btn("Place its attack on the board", use, "primary", "small grow")
                self.host_btn("Close", close, "ghost", "small w-[30%]")
            use_btn.disable()

        def draw(done: int) -> None:
            chart.options["series"][0]["data"] = [list(x) for x in zip(log.episodes, log.win_rate)]
            chart.options["series"][1]["data"] = [list(x) for x in zip(log.episodes, log.greedy_cost)]
            chart.update()
            wr = log.win_rate[-1] if log.win_rate else 0
            best = log.best
            status.content = (
                f'<div class="sd-row"><span>Episodes</span><span class="v">{done} / {RL_EPISODES}</span></div>'
                f'<div class="sd-row"><span>Recent win rate</span><span class="v" style="color:{AMBER}">'
                f'{100 * wr:.0f}%</span></div>'
                f'<div class="sd-row"><span>Cheapest win so far</span><span class="v" style="color:{CYAN}">'
                + (f'{best["n_faults"]} faults · {best["cost"]:.1f} bits (episode {best["found_at"]})' if best
                   else "none yet") + '</span></div>')

        dlg.open()
        self.rl_btn.disable()
        draw(0)
        done = 0
        try:
            while done < RL_EPISODES and not state["stop"]:
                await run.io_bound(agent.train, RL_CHUNK, log=log)
                done = log.episodes[-1]
                draw(done)
            if not dlg.value:
                return
            final = agent.greedy_attack()
            best = log.best
            a = final if (final and (best is None or final["cost"] <= best["cost"] + 1e-9)) else best
            state["attack"] = a
            stop_btn.disable()
            if a is None:
                status.content += (f'<div style="margin-top:8px;color:{GOOD}">After {done} attacks RL Noise never '
                                   f'fooled the decoder within the {agent.budget:.0f}-bit budget. This circuit '
                                   'holds.</div>')
                return
            ai = await run.io_bound(adv.ai_attack, d, sched, dec, 20)
            others = [n for n in adv.DECODERS if n != dec
                      and not adv.judge(d, sched, n, a["faults"])["noise_wins"]]
            note = ""
            if ai is not None and a["cost"] < ai["cost"] - 1e-9:
                note = (f' Cheaper than the shortest-path AI Noise ({ai["cost"]:.1f} bits): the agent found a '
                        'weakness of this particular decoder.')
            if others:
                note += (" The same faults do <b>not</b> beat "
                         + " or ".join(adv.DECODER_NAMES[n] for n in others) + ".")
            status.content += (f'<div style="margin-top:8px">Learned attack: <b>{a["n_faults"]} '
                               f'fault{"s" if a["n_faults"] > 1 else ""}, {a["cost"]:.1f} bits</b>.{note}</div>')
            use_btn.set_enabled(self.result is None)
        finally:
            self.rl_btn.set_enabled(self.result is None)

    # ------------------------------------------------------------------ You are the Architect
    def _attack_text(self, attack: dict) -> str:
        d = self.d
        parts = []
        for (kind, t, *rest), pauli in attack["faults"]:
            if kind in ("data", "idle"):
                r, c = divmod(rest[0], d)
                what = "data" if kind == "data" else "idle"
                parts.append(f"{pauli} {what} error on qubit (row {r + 1}, col {c + 1}), round {t}")
            elif kind == "cnot":
                parts.append(f"{pauli} fault on check {rest[0]} after CNOT {rest[1]}, round {t}")
            else:
                parts.append(f"measurement flip on check {rest[0]}, round {t}")
        return "; ".join(parts)

    @staticmethod
    def _blame(r) -> list:
        """Checks to outline red: the hooked ones, else the ones whose timing the attack exploits."""
        return r.hooked_checks or r.fixes

    async def open_patch_game(self) -> None:
        """The player is the Architect: RL Noise attacks, the player re-wires one check per round."""
        if self.locked:
            ui.notify("Undo your faults first: this mode re-wires the Architect's circuit.", type="warning")
            return
        d, dec = self.d, self.decoder
        race = ar.ArmsRace(d, dec, episodes=2000 if dec == "correlated" else 3000, seed=self.round + 101)
        code = cn.memory(d, "N").code
        inner = race.inner
        st = {"sel": None, "busy": True, "patches": 0, "good": 0, "wasted": 0, "msg": ""}
        u, pad = 64, 26
        size = (d - 1) * u + 2 * pad

        def close() -> None:
            dlg.close()

        def adopt() -> None:
            self.schedule = race.schedule if len(set(race.schedule)) > 1 else race.schedule[0]
            dlg.close()
            ui.notify(f"Now playing against your circuit ({ar.describe(d, self.schedule)}).", timeout=5000)
            self.refresh_all()

        with ui.dialog().props("persistent") as dlg, ui.card().classes("sd-card p-6 gap-3") \
                .style("min-width:980px;max-width:1040px;background:#111823"):
            ui.html('<div class="sd-kicker">YOU ARE THE ARCHITECT</div>', sanitize=False)
            ui.label(f"Patch the circuit before RL Noise breaks it · d = {d} · {adv.DECODER_NAMES[dec]}") \
                .classes("sd-display text-[19px] font-semibold")
            ui.html(
                '<div class="sd-dim" style="font-size:13px">Every X-check starts in N-order. Each round '
                '<b style="color:#F5A524">RL Noise</b> learns an attack and shows it on the map. Then '
                '<b style="color:#38BDF8">you</b> re-wire ONE check (click it: N ↔ Z). Make the circuit safe in '
                'as few patches as you can. A patch that doesn\'t stop the attack is wasted.</div>',
                sanitize=False).classes("w-full")
            with ui.row().classes("w-full gap-6 no-wrap items-start"):
                with ui.column().classes("items-center gap-2 shrink-0"):
                    grid = ui.element("div").style(f"position:relative;width:{size}px;height:{size}px")
                    ui.html(f'<div class="sd-mono" style="font-size:11px;color:{DIM};text-align:center">'
                            f'<span style="color:{AMBER}">N</span> exposed · <span style="color:{GOOD}">Z</span> '
                            f'safe · <span style="color:{BAD}">red</span> check the attack hooked · '
                            f'<span style="color:{BAD}">●</span> qubits it hit</div>', sanitize=False)
                with ui.column().classes("grow gap-3 min-w-0"):
                    status = ui.html("", sanitize=False).classes("w-full sd-body")
                    stats = ui.html("", sanitize=False).classes("w-full")
                    patch_btn = self.host_btn("Re-wire the selected check", lambda: patch(), "primary",
                                              "small w-full")
                    feed = ui.html("", sanitize=False).classes("w-full sd-body") \
                        .style("max-height:190px;overflow:auto;font-size:12.5px")
            with ui.row().classes("w-full gap-3 no-wrap"):
                adopt_btn = self.host_btn("Play against my circuit", adopt, "primary", "small grow")
                self.host_btn("Close", close, "ghost", "small w-[30%]")
            adopt_btn.disable()

        log: list[str] = []

        def say(html: str) -> None:
            log.insert(0, f'<div style="padding:3px 0;border-bottom:1px solid #1C2635">{html}</div>')
            feed.content = "".join(log)

        def pick(c: int) -> None:
            if st["busy"] or race.done:
                return
            st["sel"] = None if st["sel"] == c else c
            draw()

        def draw() -> None:
            r = race.rounds[-1] if race.rounds else None
            orders = cn.per_check(code, race.schedule)
            mem = cn.memory(d, race.schedule)
            hit: set = set()
            if r and r.attack and not race.done:
                for k, pauli in r.attack["faults"]:
                    if k[0] in ("data", "idle"):
                        hit.add(k[2])
                    hit.update(mem.hook_footprint(k, pauli))
            svg = [f'<svg viewBox="0 0 {size} {size}" width="{size}" height="{size}" '
                   f'style="position:absolute;left:0;top:0" xmlns="http://www.w3.org/2000/svg">']
            for chk in code.checks:
                cs = cn.corners(code, chk)
                if chk.kind == "Z" and len(cs) == 4:
                    r0, c0 = divmod(cs["TL"], d)
                    svg.append(f'<rect x="{pad + c0 * u}" y="{pad + r0 * u}" width="{u}" height="{u}" '
                               f'fill="#141C28" stroke="#1E2938"/>')
            for q in range(d * d):
                rr, cc = divmod(q, d)
                on = q in hit
                svg.append(f'<circle cx="{pad + cc * u}" cy="{pad + rr * u}" r="{8 if on else 5}" '
                           f'fill="{BAD if on else "#0A0F17"}" stroke="{BAD if on else "#5B6B82"}" '
                           f'stroke-width="1.5"/>')
            svg.append("</svg>")
            grid.clear()
            with grid:
                ui.html("".join(svg), sanitize=False)
                for chk in code.checks:
                    if chk.kind != "X" or chk.id not in inner:
                        continue
                    cs = cn.corners(code, chk)
                    r0, c0 = divmod(cs["TL"], d)
                    o = orders[chk.id]
                    col = AMBER if o == "N" else GOOD
                    hooked = bool(r and not race.done and chk.id in self._blame(r))
                    border = BAD if hooked else col
                    cls = "sd-pc" + (" sel" if st["sel"] == chk.id else "") + (" busy" if st["busy"] else "")
                    ui.html(f'{o}<span style="font-size:10px;opacity:.7;margin-left:3px">{chk.id}</span>',
                            sanitize=False) \
                        .classes(cls) \
                        .style(f"left:{pad + c0 * u + 9}px;top:{pad + r0 * u + 9}px;width:{u - 18}px;"
                               f"height:{u - 18}px;color:{col};border-color:{border};"
                               f"background:{'rgba(248,113,113,.14)' if hooked else col + '22'};"
                               f"border-width:{3 if hooked else 1.5}px") \
                        .on("click", lambda c=chk.id: pick(c))
            exposed = len(ar.exposed_checks(d, race.schedule))
            eff = adv.effective_distance(d, race.schedule)
            stats.content = (
                f'<div class="sd-row"><span>Patches used</span><span class="v">{st["patches"]}</span></div>'
                f'<div class="sd-row"><span>Useful / wasted</span><span class="v"><span style="color:{GOOD}">'
                f'{st["good"]}</span> / <span style="color:{BAD}">{st["wasted"]}</span></span></div>'
                f'<div class="sd-row"><span>Checks still in N-order</span><span class="v" style="color:{AMBER}">'
                f'{exposed} of {len(inner)}</span></div>'
                f'<div class="sd-row"><span>Effective distance</span><span class="v" style="color:{CYAN}">'
                f'{eff} of {d}</span></div>')
            patch_btn.set_enabled(st["sel"] is not None and not st["busy"] and not race.done)
            patch_btn.text = (f"Re-wire check {st['sel']} → "
                              f"{'Z' if orders[st['sel']] == 'N' else 'N'} and let Noise attack"
                              if st["sel"] is not None else "Click a check to re-wire it")

        async def noise_turn() -> None:
            st["busy"] = True
            draw()
            status.content = (st["msg"] + "<br>" if st["msg"] else "") + _c(DIM, "RL Noise is studying your circuit…")
            r = await run.io_bound(race.noise_move)
            if not dlg.value:
                return
            st["busy"] = False
            st["sel"] = None
            if r.attack:
                a = r.attack
                if r.hooked_checks:
                    hook = (f"It used a <b>hook</b> on check {', '.join(map(str, r.hooked_checks))}: one CNOT "
                            "fault copied onto two qubits.")
                elif r.fixes:
                    hook = (f"No hook this time: it exploits the <b>CNOT timing</b> of check "
                            f"{' or '.join(map(str, r.fixes))} (outlined red), where an error lands between "
                            "its CNOTs.")
                else:
                    hook = "No single re-wiring stops this one: patch an exposed check and see what happens."
                say(f"<b>Round {r.n}</b>: {_c(AMBER, r.source)} broke it with {a['n_faults']} faults, "
                    f"{a['cost']:.1f} bits — {self._attack_text(a)}.")
                status.content = ((st["msg"] + "<br><br>" if st["msg"] else "")
                                  + f"<b>Noise broke your circuit</b> with {a['n_faults']} faults "
                                  f"({a['cost']:.1f} bits). {hook}<br>"
                                  + _c(DIM, "Pick the check you think is to blame and re-wire it."))
                if race.done:  # a decoder weakness no wiring can fix
                    finish()
            else:
                finish()
            draw()

        async def patch() -> None:
            c = st["sel"]
            if c is None or st["busy"] or race.done:
                return
            last = race.rounds[-1]
            res = race.human_move([c])
            st["patches"] += 1
            if not res["stops_last"] and not res["to_n"] and not last.fixes:
                st["msg"] = _c(DIM, f"Check {c} re-wired. No single check could stop that attack, so no penalty.")
            elif res["to_n"]:
                st["wasted"] += 1
                st["msg"] = _c(BAD, f"✗ Check {c} back to N-order? That re-opens its hook along the logical column.")
            elif res["stops_last"]:
                st["good"] += 1
                st["msg"] = _c(GOOD, f"✓ Re-wiring check {c} stops that attack: "
                                     + ("its hook now spreads sideways." if c in last.hooked_checks else
                                        "the error no longer lands between its CNOTs the same way."))
            else:
                st["wasted"] += 1
                st["msg"] = _c(BAD, f"✗ Check {c} wasn't the problem: that attack still works. ") + \
                    _c(DIM, "Look for the red check: its CNOT order copies one fault onto two qubits in the "
                            "same column, which is the direction of the logical qubit.")
            say(f"You re-wired check {c} → {res['to_n'] and 'N' or 'Z'}. " + st["msg"])
            await noise_turn()

        def finish() -> None:
            st["busy"] = False
            adopt_btn.set_enabled(not self.locked)
            if race.outcome == "holds":
                w = st["wasted"]
                grade = ("Perfect Architect" if w == 0 else "Solid" if w <= 2 else "Got there")
                status.content = (_c(GOOD, f"<b>Your circuit holds.</b> ") +
                                  f"Neither RL Noise nor the exact shortest-path scout can break it within the "
                                  f"{adv.budget(d):.0f}-bit budget. You used <b>{st['patches']}</b> patches "
                                  f"({st['good']} useful, {w} wasted): <b>{grade}</b>.<br><br>"
                                  + _c(CYAN, "<b>What you found:</b>") +
                                  " the danger is a hook running <i>along</i> the logical column. Turning each "
                                  "check's CNOT order so the hook runs sideways (Z-order) brings the effective "
                                  f"distance back to {adv.effective_distance(d, race.schedule)}.")
                say(_c(GOOD, f"Circuit holds after {st['patches']} patches."))
            else:
                status.content = (_c(AMBER, "<b>No wiring can stop this one.</b> ") +
                                  (race.rounds[-1].note or "") +
                                  " That's a decoder problem: try another decoder.")
            draw()

        dlg.open()
        draw()
        await noise_turn()

    # ------------------------------------------------------------------ Arms race
    def race_board(self, sched: str, hooked=(), flipped=()) -> str:
        """Small map of the X-checks: amber = N-order (hook runs along the logical column), green = Z-order."""
        code = cn.memory(self.d, "N").code
        orders = cn.per_check(code, sched)
        inner = set(ar.interior_checks(self.d))
        d, u, pad = self.d, 46, 18
        size = (d - 1) * u + 2 * pad
        out = [f'<svg viewBox="0 0 {size} {size}" width="{size}" height="{size}" xmlns="http://www.w3.org/2000/svg">']
        for chk in code.checks:
            cs = cn.corners(code, chk)
            if len(cs) < 4:
                continue
            r0, c0 = divmod(cs["TL"], d)
            x, y = pad + c0 * u, pad + r0 * u
            if chk.kind == "Z":
                out.append(f'<rect x="{x}" y="{y}" width="{u}" height="{u}" fill="#141C28" stroke="#1E2938"/>')
                continue
            o = orders[chk.id]
            col = AMBER if o == "N" else GOOD
            stroke = BAD if chk.id in hooked else CYAN if chk.id in flipped else col
            sw = 3 if (chk.id in hooked or chk.id in flipped) else 1.2
            out.append(f'<rect x="{x + 2}" y="{y + 2}" width="{u - 4}" height="{u - 4}" rx="5" fill="{col}" '
                       f'fill-opacity=".16" stroke="{stroke}" stroke-width="{sw}"/>')
            out.append(f'<text x="{x + u / 2}" y="{y + u / 2 + 6}" text-anchor="middle" fill="{col}" '
                       f'font-family="JetBrains Mono, monospace" font-size="17" font-weight="700">{o}</text>')
        for q in range(d * d):
            r, c = divmod(q, d)
            out.append(f'<circle cx="{pad + c * u}" cy="{pad + r * u}" r="4" fill="#0A0F17" stroke="#5B6B82"/>')
        out.append("</svg>")
        return "".join(out)

    @staticmethod
    def race_chart(budget: float, d: int, n_inner: int) -> dict:
        mono = "'JetBrains Mono', Consolas, monospace"
        axis = {"axisLine": {"lineStyle": {"color": "#2C3A4F"}}, "splitLine": {"lineStyle": {"color": "#1A2433"}},
                "nameTextStyle": {"color": "#C9D3E0", "fontSize": 12}}
        lab = {"color": DIM, "fontFamily": mono}
        return {
            "backgroundColor": "transparent", "animation": False,
            "grid": {"left": 52, "right": 52, "top": 44, "bottom": 46},
            "tooltip": {"trigger": "axis", "backgroundColor": "#111823", "borderColor": "#2C3A4F",
                        "textStyle": {"color": "#E6EDF6"}},
            "legend": {"top": 0, "textStyle": {"color": "#C9D3E0", "fontFamily": mono, "fontSize": 11},
                       "icon": "roundRect"},
            "xAxis": {"type": "category", "data": [], "name": "round", "nameLocation": "middle", "nameGap": 28,
                      "axisLabel": lab, **axis},
            "yAxis": [
                {"type": "value", "min": 0, "max": math.ceil(budget + 5), "name": "Noise's attack (bits)",
                 "nameLocation": "middle", "nameGap": 36, "axisLabel": lab, **axis},
                {"type": "value", "min": 0, "max": max(d, n_inner), "interval": 1, "name": "checks / distance",
                 "nameLocation": "middle", "nameGap": 30, "axisLabel": lab, **axis, "splitLine": {"show": False}},
            ],
            "series": [
                {"name": "Noise's cheapest attack", "type": "bar", "barMaxWidth": 26, "data": [],
                 "itemStyle": {"color": AMBER, "borderRadius": [4, 4, 0, 0]},
                 "markLine": {"silent": True, "symbol": "none", "data": [{"yAxis": budget}],
                              "lineStyle": {"color": BAD, "type": "dashed"},
                              "label": {"color": BAD, "formatter": "budget", "fontFamily": mono,
                                        "position": "insideStartTop"}}},
                {"name": "checks in N-order", "type": "line", "yAxisIndex": 1, "step": "end", "data": [],
                 "lineStyle": {"color": DIM, "width": 2, "type": "dashed"}, "itemStyle": {"color": DIM}},
                {"name": "effective distance", "type": "line", "yAxisIndex": 1, "data": [], "symbolSize": 7,
                 "lineStyle": {"color": CYAN, "width": 3}, "itemStyle": {"color": CYAN}},
            ],
        }

    async def open_arms_race(self) -> None:
        """AI Architect vs RL Noise: the Architect re-wires one check per round, Noise re-learns, live."""
        if self.locked:
            ui.notify("Undo your faults first: the arms race re-wires the Architect's circuit.", type="warning")
            return
        d, dec = self.d, self.decoder
        race = ar.ArmsRace(d, dec, episodes=2000 if dec == "correlated" else 3000, seed=self.round)
        state = {"stop": False}

        def close() -> None:
            state["stop"] = True
            dlg.close()

        def adopt() -> None:
            self.schedule = race.schedule if len(set(race.schedule)) > 1 else race.schedule[0]
            dlg.close()
            ui.notify(f"Now playing against the arms-race circuit ({ar.describe(d, self.schedule)}).", timeout=5000)
            self.refresh_all()

        with ui.dialog().props("persistent") as dlg, ui.card().classes("sd-card p-6 gap-3") \
                .style("min-width:1040px;max-width:1100px;background:#111823"):
            ui.html('<div class="sd-kicker">ARMS RACE · AI ARCHITECT vs RL NOISE</div>', sanitize=False)
            ui.label(f"d = {d} · {adv.DECODER_NAMES[dec]} · every X-check may pick its own CNOT order") \
                .classes("sd-display text-[19px] font-semibold")
            ui.html(
                '<div class="sd-dim" style="font-size:13px">The circuit starts all N-order. Each round '
                '<b style="color:#F5A524">RL Noise</b> re-learns an attack on the current circuit; then the '
                '<b style="color:#38BDF8">AI Architect</b> re-wires the one check (N ↔ Z) that stops the most '
                'attacks Noise has ever found. Nobody tells the Architect about hooks.</div>',
                sanitize=False).classes("w-full")
            with ui.row().classes("w-full gap-5 no-wrap items-start"):
                chart = ui.echart(self.race_chart(adv.budget(d), d, len(race.inner))) \
                    .classes("grow h-[330px] min-w-0")
                with ui.column().classes("items-center gap-1 shrink-0"):
                    board_svg = ui.html(self.race_board(race.schedule), sanitize=False)
                    ui.html(f'<div class="sd-mono" style="font-size:11px;color:{DIM}">'
                            f'<span style="color:{AMBER}">N</span> exposed · <span style="color:{GOOD}">Z</span> '
                            f'safe · <span style="color:{BAD}">red</span> hooked · '
                            f'<span style="color:{CYAN}">cyan</span> re-wired</div>', sanitize=False)
            feed = ui.html("", sanitize=False).classes("w-full sd-body").style("max-height:170px;overflow:auto")
            with ui.row().classes("w-full gap-3 no-wrap"):
                stop_btn = self.host_btn("Stop", lambda: state.update(stop=True), "ghost", "small w-[24%]")
                adopt_btn = self.host_btn("Play against this circuit", adopt, "primary", "small grow")
                self.host_btn("Close", close, "ghost", "small w-[24%]")
            adopt_btn.disable()

        lines: list[str] = []

        def draw(r) -> None:
            xs = [str(x.n) for x in race.rounds]
            chart.options["xAxis"]["data"] = xs
            chart.options["series"][0]["data"] = [round(x.attack["cost"], 1) if x.attack else 0 for x in race.rounds]
            chart.options["series"][1]["data"] = [x.exposed for x in race.rounds]
            chart.options["series"][2]["data"] = [x.effective_distance for x in race.rounds]
            chart.update()
            board_svg.content = self.race_board(race.schedule, r.hooked_checks, r.flip or ())
            if r.attack:
                a = r.attack
                hook = (f"hooking check{'s' if len(r.hooked_checks) > 1 else ''} "
                        f"{', '.join(map(str, r.hooked_checks))}" if r.hooked_checks else "no hook")
                line = (f'<b>Round {r.n}</b> · {ar.describe(d, r.schedule)} · eff. distance '
                        f'{r.effective_distance}: {_c(AMBER, r.source)} breaks it with {a["n_faults"]} faults, '
                        f'{a["cost"]:.1f} bits ({hook}).')
                if r.flip:
                    line += (" " + _c(CYAN, "Architect") + " re-wires check "
                             + ", ".join(f"{c} → {o}" for c, o in zip(r.flip, r.flip_to)) + ".")
            else:
                line = f'<b>Round {r.n}</b> · {ar.describe(d, r.schedule)} · eff. distance {r.effective_distance}.'
            if r.note:
                col = GOOD if race.outcome == "holds" else AMBER
                line += "<br>" + _c(col, r.note)
            lines.insert(0, f'<div style="padding:3px 0;border-bottom:1px solid #1C2635">{line}</div>')
            feed.content = "".join(lines)

        dlg.open()
        feed.content = _c(DIM, "Round 1: RL Noise is learning to break the all-N circuit…")
        try:
            while not race.done and not state["stop"] and len(race.rounds) < 14:
                r = await run.io_bound(race.step)
                if not dlg.value:
                    return
                draw(r)
            stop_btn.disable()
            adopt_btn.set_enabled(not self.locked)
            if race.outcome == "holds":
                ui.notify(f"Arms race over in {len(race.rounds)} rounds: the AI Architect found a hook-safe "
                          f"circuit ({ar.describe(d, race.schedule)}).", type="positive", timeout=7000)
        except Exception as exc:  # keep the dialog usable if anything goes wrong
            feed.content = _c(BAD, f"Arms race stopped: {exc}") + feed.content

    # ------------------------------------------------------------------ submit
    async def submit(self) -> None:
        if self.result is not None:
            return
        if not self.faults:
            ui.notify("Place at least one fault first.")
            return
        self.submit_btn.disable()
        res = await run.io_bound(adv.judge, self.d, self.schedule, self.decoder, list(self.faults))
        self.result = res
        if res["noise_wins"]:
            self.noise_pts += 1
        else:
            self.arch_pts += 1
        self.t = self.mem.rounds + 1
        snap = {"n": self.round, "d": self.d, "schedule": self.schedule, "decoder": self.decoder,
                "faults": list(self.faults), "result": res, "ai_used": self.ai_used, "meta": ""}
        self.history.append(snap)
        self.refresh_all()
        # independent check of the same attack with Qiskit: Pauli.evolve and an Aer replay
        ok = await run.io_bound(self._qiskit_check, list(snap["faults"]), snap["d"], snap["schedule"])
        snap["meta"] = (f"decoder replied in {res['decoder_ms']:.2f} ms · "
                        + ("Qiskit Pauli.evolve + Aer replay agree ✓" if ok else "Qiskit check MISMATCH"))
        if self.viewing is None:
            self.board_meta.text = snap["meta"]

    def _qiskit_check(self, faults, d: int, schedule: str) -> bool:
        mem = cn.memory(d, schedule)
        e = cn.propagate(mem, [faults])
        meas, final = cn.propagate_qiskit(mem, faults)
        zd, xd, obs = cn.replay_on_aer(mem, faults)
        return bool((e.meas[0] == meas).all() and (e.final[0] == final).all() and (e.zdet[0] == zd).all()
                    and e.obs[0] == obs)

    def next_round(self) -> None:
        if self.viewing is not None:
            self.return_to_current()
            return
        if self.round >= ROUNDS:  # new match
            self.round, self.noise_pts, self.arch_pts = 1, 0, 0
            self.history = []
        else:
            self.round += 1
        self.faults, self.result, self.ai_used, self.submitted_to_board = [], None, False, False
        self.t = 1
        self.refresh_all()

    # ------------------------------------------------------------------ reviewing earlier rounds
    LIVE_STATE = ("d", "schedule", "decoder", "faults", "result", "t", "ai_used", "submitted_to_board")

    def view_round(self, k: int) -> None:
        if k == self.round:
            self.return_to_current()
            return
        if k > len(self.history) or k > self.round:
            ui.notify("Finish the current round first.", timeout=2500)
            return
        if self.viewing is None:  # keep the live round exactly as it is
            self._live = {key: getattr(self, key) for key in self.LIVE_STATE}
            self._live["faults"] = list(self.faults)
            self._live["meta"] = self.board_meta.text
        snap = self.history[k - 1]
        self.viewing = k
        self.d, self.schedule, self.decoder = snap["d"], snap["schedule"], snap["decoder"]
        self.faults, self.result, self.ai_used = list(snap["faults"]), snap["result"], snap["ai_used"]
        self.submitted_to_board = True
        self.t = cn.memory(self.d, self.schedule).rounds + 1
        self.refresh_all()
        self.board_meta.text = snap["meta"]

    def return_to_current(self) -> None:
        if self.viewing is None:
            return
        self.viewing = None
        for key in self.LIVE_STATE:
            setattr(self, key, self._live[key])
        self.refresh_all()
        self.board_meta.text = self._live.get("meta", "")

    def draw_round_nav(self) -> None:
        nav = self.host.round_nav
        nav.clear()
        with nav:
            ui.label("ROUND").classes("lbl")
            for k in range(1, ROUNDS + 1):
                done = k <= len(self.history)
                b = ui.button(str(k), on_click=lambda k=k: self.view_round(k), color=None).props("flat no-caps")
                if self.viewing == k:
                    b.classes("view")
                elif k == self.round:
                    b.classes("cur")
                elif done:
                    b.classes("done")
                else:
                    b.classes("locked")
                b.tooltip("current round" if k == self.round else f"review round {k}" if done
                          else "finish the current round first")

    # ------------------------------------------------------------------ leaderboard
    def open_leaderboard(self) -> None:
        can_submit = (self.result is not None and self.result["noise_wins"] and not self.ai_used
                      and not self.submitted_to_board)
        with ui.dialog() as dlg, ui.card().classes("sd-card p-6 gap-3").style("min-width:560px;background:#111823"):
            ui.html('<div class="sd-kicker">LEADERBOARD</div>', sanitize=False)
            ui.label(f"Cheapest attacks · d = {self.d} · {ar.describe(self.d, self.schedule)} · "
                     f"{adv.DECODER_NAMES[self.decoder]}") \
                .classes("sd-display text-[19px] font-semibold")
            table = ui.html("", sanitize=False).classes("w-full")

            def fill():
                rows = adv.top_attacks(self.d, self.schedule, self.decoder)
                if not rows:
                    table.content = '<div class="sd-dim">No attacks yet. Be the first.</div>'
                else:
                    table.content = "".join(
                        f'<div class="sd-row"><span>{i}. {r["name"]}</span><span class="v">{r["n_faults"]} faults · '
                        f'<span style="color:{AMBER}">{r["cost"]:.1f} bits</span></span></div>'
                        for i, r in enumerate(rows, 1))
                    eff = adv.effective_distance(self.d, self.schedule)
                    best = min(r["n_faults"] for r in rows)
                    table.content += (f'<div class="sd-dim" style="margin-top:10px;font-size:13px">Fewest faults any '
                                      f'player needed: <b>{best}</b>. A well-built d = {self.d} code needs '
                                      f'{math.ceil(self.d / 2)}; this circuit\'s effective distance is {eff}.</div>')

            fill()
            if can_submit:
                with ui.row().classes("w-full items-center gap-2 no-wrap mt-2"):
                    name = ui.input(placeholder="your name").props("dark outlined dense").classes("grow")

                    def save():
                        adv.add_to_leaderboard(name.value, self.d, self.schedule, self.decoder, self.faults,
                                               self.result["cost"])
                        self.submitted_to_board = True
                        fill()
                        save_btn.disable()
                        ui.notify("Saved to the leaderboard.")
                    save_btn = self.host_btn("Submit my attack", save, "primary", "small")
            self.host_btn("Close", dlg.close, "ghost", "small mt-2")
        dlg.open()

    # ------------------------------------------------------------------ drawing
    def refresh_all(self) -> None:
        mark(self.d_btns, self.d)
        mark(self.order_btns, {"N-order": "N", "Z-order": "Z"}.get(ar.describe(self.d, self.schedule)))
        mark(self.dec_btns, self.decoder)
        for btns in (self.d_btns, self.order_btns, self.dec_btns):
            for b in btns.values():
                b.set_enabled(not self.locked)
        self.refresh_topbar()
        self.refresh_timeline()
        self.refresh_palette()
        self.refresh_budget()
        self.refresh_architect()
        self.refresh_status()
        self.refresh_board()
        done = self.result is not None
        review = self.viewing is not None
        self.undo_btn.set_visibility(not done and not review)
        self.submit_btn.set_visibility(not done and not review)
        self.submit_btn.set_enabled(bool(self.faults))
        self.lb_btn.set_visibility(done and not review)
        self.next_btn.set_visibility(done and not review)
        self.return_btn.set_visibility(review)
        self.return_btn.text = f"← Back to round {self.round}"
        self.next_btn.text = "New match →" if self.round >= ROUNDS else "Next round →"
        self.ai_btn.set_enabled(not done and not review)
        self.rl_btn.set_enabled(not done and not review)
        self.race_btn.set_enabled(not self.locked)
        self.patch_btn.set_enabled(not self.locked)

    def refresh_topbar(self) -> None:
        if not self.host.adv_screen.visible:
            return
        self.host.set_topbar(
            f"Adversary · rotated surface code · d = {self.d} · circuit-level noise",
            '<span class="sd-pill amber">YOU ARE: NOISE</span>'
            f'<span class="sd-pill">You (Noise) <b style="color:{AMBER}">{self.noise_pts}</b> – '
            f'<b style="color:{CYAN}">{self.arch_pts}</b> Architect</span>')
        self.draw_round_nav()

    def refresh_timeline(self) -> None:
        T = self.mem.rounds
        rounds_with = {k[1] for k, _ in self.faults}
        self.timeline.clear()
        with self.timeline:
            for t in range(1, T + 2):
                label = f"t = {t}" if t <= T else "read-out"
                b = ui.button(label, on_click=lambda t=t: self.set_t(t), color=None).props("flat no-caps")
                if t == self.t:
                    b.classes("on")
                elif t in rounds_with:
                    b.classes("has")

    def refresh_palette(self) -> None:
        for k, item in self.pal_items.items():
            item.classes(add="on" if k == self.tool else "", remove="" if k == self.tool else "on")
        mark(self.pauli_btns, self.tool_pauli)
        mark(self.k_btns, self.tool_k)
        self.pauli_box.set_visibility(self.tool in ("data", "idle", "cnot"))
        self.k_box.set_visibility(self.tool == "cnot")
        tip = {
            "data": "Click a qubit. X errors are what flip this logical qubit.",
            "cnot": "Click a check. The fault lands right after the chosen CNOT. An X fault on an X-check "
                    "(blue) after CNOT 2 is copied onto 2 data qubits.",
            "meas": "Click a check. Its reading in this round comes out wrong.",
            "idle": "Click a qubit. Half the checks see it this round, the rest next round.",
        }[self.tool]
        self.tool_help.text = tip

    def refresh_budget(self) -> None:
        b, s = self.budget, self.spent
        frac = min(1, s / b) if b else 0
        self.budget_html.content = (
            '<div class="flex items-baseline justify-between"><span>Improbability budget</span>'
            f'<span class="sd-mono" style="font-size:13px;font-weight:600">{s:.1f} / {b:.1f} bits</span></div>'
            f'<div class="sd-bar"><div style="width:{100 * frac:.0f}%;background:{AMBER}"></div></div>'
            '<div class="sd-dim" style="font-size:12.5px">Each fault costs −log₂ p. Likely faults are cheap; '
            f'cheaper attacks rank higher. {len(self.faults)} fault{"" if len(self.faults) == 1 else "s"} placed.</div>')

    def refresh_architect(self) -> None:
        eff = adv.effective_distance(self.d, self.schedule)
        exposed = eff < self.d
        need = math.ceil(self.d / 2)
        self.lock_label.text = "locked" if self.locked else "editable"
        self.lock_label.style(f"color:{DIM if self.locked else GOOD}")
        self.arch_info.content = (
            f'<div class="sd-row"><span>CNOT schedule</span><span class="v" style="color:{AMBER if exposed else GOOD}">'
            f'{ar.describe(self.d, self.schedule)} ({"exposed" if exposed else "safe"})</span></div>'
            f'<div class="sd-row"><span>Effective distance</span><span class="v" style="color:{AMBER if exposed else GOOD}">'
            f'{eff} <span class="sd-dim">of {self.d}</span></span></div>'
            f'<div class="sd-row"><span>Decoder</span><span class="v" style="color:{CYAN}">'
            f'{adv.DECODER_NAMES[self.decoder]}</span></div>'
            f'<div class="sd-dim" style="font-size:12.5px;margin-top:4px">A well-built d = {self.d} code needs '
            f'{need} faults to break; the budget ({self.budget:.0f} bits) only buys {need - 1}.</div>')

    def refresh_status(self) -> None:
        res = self.result
        need = math.ceil(self.d / 2)
        if res is None:
            self.status_box.classes(replace="sd-status w-full")
            self.status_title.content = '<span style="color:#E6EDF6">Break the logical qubit</span>'
            self.status_body.content = (
                f"Drop faults into the circuit so the decoder <b>flips the logical qubit</b> (a full column of X). "
                f"A well-built d = {self.d} code should need ≥ <b>{need}</b> faults, which is over your budget. "
                "Find a cheaper way.<br><br>"
                f"{_c(DIM, 'Pick a fault type, pick a round on the timeline, click the board. Submit when ready.')}")
            return
        hooks = res["hooks"]
        n = res["n_faults"]
        if res["noise_wins"]:
            self.status_box.classes(replace="sd-status w-full warn")
            self.status_title.content = _c(AMBER, "Logical X̄ achieved — Noise wins")
            parts = []
            n_data = sum(k[0] in ("data", "idle") for k, _ in self.faults)
            if n_data:
                parts.append(f"{n_data} data fault{'s' if n_data > 1 else ''}")
            if hooks:
                parts.append(f"{hooks} CNOT fault{'s' if hooks > 1 else ''} that hooked into two qubits")
            others = n - n_data - hooks
            if others:
                parts.append(f"{others} other fault{'s' if others > 1 else ''}")
            how = " plus ".join(parts)
            lead = (f"d = {self.d} should need ≥ {need} faults. You did it with <b>{n}</b>: {how}."
                    if n < need else f"You used {n} faults ({how}).")
            self.status_body.content = (
                f"{lead} {adv.DECODER_NAMES[self.decoder]} matched the alarms the short way, and its fix plus "
                "your errors completed a chain across the board. No alarm is left, yet the data is flipped.")
            if hooks and ar.exposed_checks(self.d, self.schedule):
                self.status_body.content += ("<br><br>" + _c(CYAN, "<b>Architect's lesson:</b>") +
                                             " with N-order the hook copies the error <i>along</i> the logical "
                                             "column. Switch to Z-order and the same fault spreads sideways, "
                                             "where it can't help.")
        else:
            self.status_box.classes(replace="sd-status w-full good")
            self.status_title.content = _c(GOOD, "The code held — Architect wins")
            why = ("The decoder found the errors and undid them." if res["logical_flipped_by_errors"] == res["decoder_flipped"]
                   and not res["logical_flipped_by_errors"] else
                   "Your faults never added up to a logical flip that the decoder would miss.")
            if res["logical_flipped_by_errors"] and res["decoder_flipped"]:
                why = "Your errors did flip the logical qubit, but the decoder spotted it and flipped it back."
            tip = ""
            if ar.exposed_checks(self.d, self.schedule) and not hooks:
                tip = (" Tip: this circuit uses N-order. Try the mid-CNOT fault on a blue X-check, after CNOT 2.")
            elif not ar.exposed_checks(self.d, self.schedule):
                tip = (f" With Z-order, hooks spread sideways: you need {need} real faults, and the budget only "
                       f"buys {need - 1}.")
            self.status_body.content = why + tip
        if self.viewing is not None:
            self.status_body.content = (_c(CYAN, f"Reviewing round {self.viewing}: d = {self.d}, "
                                                 f"{ar.describe(self.d, self.schedule)}, "
                                                 f"{adv.DECODER_NAMES[self.decoder]}. Finished rounds can't be "
                                                 "replayed.") + "<br><br>" + self.status_body.content)
            return
        if self.round >= ROUNDS:
            winner = ("Noise" if self.noise_pts > self.arch_pts else "Architect" if self.arch_pts > self.noise_pts
                      else "Nobody")
            self.status_body.content += (f"<br><br><b>Match over:</b> Noise {self.noise_pts} – {self.arch_pts} "
                                         f"Architect. {winner} wins.")

    def refresh_hint(self) -> None:
        if self.result is not None:
            self.hint.content = _c(DIM, "after Submit: decoder's correction in cyan, the chain it completed dashed")
            return
        T = self.mem.rounds
        when = f"round t = {self.t}" if self.t <= T else "just before read-out"
        self.hint.content = _c(DIM, f"placing: {TOOLS[self.tool][0].lower()} · {when}")

    def refresh_board(self) -> None:
        mem = self.mem
        T = mem.rounds
        t = min(self.t, T + 1)
        zd, xd, _ = adv.effect_of(self.d, self.schedule, self.faults)
        if self.view == "Z":
            lit = {c for i, (tt, c) in enumerate(mem.z_det) if tt == t and zd[i]}
        else:
            lit = {c for i, (tt, c) in enumerate(mem.x_det) if tt == t and xd[i]}
        eff = cn.propagate(mem, [self.faults]) if self.faults else None
        frame = set()
        if eff is not None:
            frame = {int(q) for q in range(mem.n_data) if eff.frames[t][0][q]}
        here = [f for f in self.faults if f[0][1] == t]
        fix = set(self.result["fix_qubits"]) if self.result else set()
        resid = set(self.result["residual_qubits"]) if self.result and self.result["noise_wins"] else set()
        if t <= T:
            what = f"Syndrome round t = {t} · {self.view}-checks"
        else:
            what = f"Read-out · {self.view}-checks rebuilt from the data" if self.view == "Z" else "Read-out"
        self.board_title.content = f'<span class="sd-display" style="font-size:16px;font-weight:600">{what}</span>'
        if self.result is None:
            n_al = len(lit)
            self.board_meta.text = f"{n_al} alarm{'' if n_al == 1 else 's'} this round · {len(self.faults)} faults"
        svg = adversary_board.render(mem, self.view, lit, frame, here, fix, resid)
        if self.img is None or self.img_d != self.d:
            self.board_box.clear()
            with self.board_box:
                self.img = ui.interactive_image(size=board.size(mem.code), content=svg, sanitize=False,
                                                on_mouse=self.on_board_mouse, events=["mousedown"]) \
                    .classes("w-full").style(f"max-width:{max(470, 100 * self.d + 120)}px")
                self.img.on("contextmenu.prevent", lambda: None)
            self.img_d = self.d
        else:
            self.img.content = svg
        mark(self.view_btns, self.view)
        self.refresh_hint()
