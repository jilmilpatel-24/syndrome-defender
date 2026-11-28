"""Arms race: an AI Architect against RL Noise.

The Architect may give every X-check its own CNOT order (N or Z), not just one order for the whole circuit.
Nobody tells it that N-order hooks are dangerous. Each round:

  1. Noise move     RL Noise (rl_noise.NoiseAgent, warm-started from the last round) trains against the
                    current circuit and keeps its cheapest winning attack. If it finds none, the circuit holds.
  2. Architect move The Architect patches ONE check: it tries flipping each interior X-check (N <-> Z) and keeps
                    the flip that defeats the most attacks Noise has ever found (best response to the archive),
                    breaking ties by the higher effective distance.

This is fictitious play: each side answers everything the other has done so far. Starting from an all-N circuit
it converges to a hook-safe circuit, i.e. it rediscovers the Z-order rule from play alone. If Noise's attack
uses no hook (e.g. the Union-Find data-only attack), no CNOT order can fix it, and the race says so: the
weakness is in the decoder, not the circuit.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from . import adversary as adv
from . import circuit_noise as cn
from .rl_noise import NoiseAgent


def interior_checks(distance: int) -> list[int]:
    """X-checks with 4 data qubits: the only ones whose CNOT order matters (a weight-2 check can't hook)."""
    code = cn.memory(distance, "N").code
    return [c for c in cn.x_check_ids(code) if len(cn.corners(code, code.checks[c])) == 4]


def describe(distance: int, schedule: str) -> str:
    """'N-order', 'Z-order', or e.g. 'mixed: 3 of 8 checks N'."""
    inner = interior_checks(distance)
    orders = cn.per_check(cn.memory(distance, "N").code, schedule)
    n = sum(orders[c] == "N" for c in inner)
    if n == len(inner):
        return "N-order"
    if n == 0:
        return "Z-order"
    return f"mixed: {n} of {len(inner)} checks N"


def exposed_checks(distance: int, schedule: str) -> list[int]:
    orders = cn.per_check(cn.memory(distance, "N").code, schedule)
    return [c for c in interior_checks(distance) if orders[c] == "N"]


@dataclass
class Round:
    n: int
    schedule: str
    effective_distance: int
    exposed: int                       # interior checks still in N-order
    attack: dict | None = None         # Noise's cheapest winning attack this round
    win_rate: float = 0.0              # how often the trained Noise policy wins at the end of the round
    hooked_checks: list = field(default_factory=list)   # checks whose CNOT fault the attack used
    flip: list | None = None           # check(s) the Architect re-wired afterwards
    flip_to: list | None = None        # their new order ("N" / "Z")
    beats: int = 0                     # archived attacks the patched circuit still loses to
    note: str = ""
    source: str = "RL Noise"           # who found the attack
    used_checks: list = field(default_factory=list)     # checks whose CNOT / measurement the attack hit
    fixes: list = field(default_factory=list)           # checks whose re-wiring alone would stop the attack


class ArmsRace:
    def __init__(self, distance: int = 5, decoder: str = "mwpm", episodes: int = 3000, seed: int = 0,
                 start: str = "N") -> None:
        self.d, self.decoder, self.episodes = distance, decoder, episodes
        self.code = cn.memory(distance, "N").code
        xs = cn.x_check_ids(self.code)
        self.schedule = start * len(xs) if start in cn.SCHEDULES else start
        self.inner = interior_checks(distance)
        self.agent = NoiseAgent(distance, self.schedule, decoder, seed=seed)
        self.rng = random.Random(seed)
        self.archive: list[list] = []   # every winning attack Noise has found
        self.rounds: list[Round] = []
        self.done = False
        self.outcome = ""

    def _flip(self, schedule: str, check: int) -> str:
        xs = cn.x_check_ids(self.code)
        i = xs.index(check)
        s = list(schedule)
        s[i] = "Z" if s[i] == "N" else "N"
        return "".join(s)

    def _wins(self, schedule: str, faults) -> bool:
        return adv.judge(self.d, schedule, self.decoder, faults)["noise_wins"]

    # ------------------------------------------------------------------ the two moves
    def noise_move(self) -> Round:
        """RL Noise adapts to the current circuit."""
        sched = self.schedule
        self.agent.retarget(sched)
        attack, win_rate = self._train(self.agent, self.episodes)
        source = "RL Noise"
        if attack is None:  # the warm policy may be stuck on old habits: start a fresh agent, train longer
            self.agent = NoiseAgent(self.d, sched, self.decoder, seed=self.rng.randrange(10 ** 6))
            attack, win_rate = self._train(self.agent, 2 * self.episodes)
            source = "RL Noise (fresh restart)"
        if attack is None:  # before calling it safe, ask the exact shortest-path scout too
            a = adv.ai_attack(self.d, sched, self.decoder, 20)
            if a is not None and a["cost"] <= adv.budget(self.d) + 1e-9:
                attack, source = a, "shortest-path scout (RL missed it)"
        mem = cn.memory(self.d, sched)
        r = Round(len(self.rounds) + 1, sched, adv.effective_distance(self.d, sched),
                  len(exposed_checks(self.d, sched)), attack, win_rate)
        r.source = source
        if attack:
            exposed = set(exposed_checks(self.d, sched))  # a hook on a Z-order check runs sideways: harmless
            r.hooked_checks = sorted({k[2] for k, p in attack["faults"]
                                      if len(mem.hook_footprint(k, p)) >= 2 and k[2] in exposed})
            r.used_checks = sorted({k[2] for k, _ in attack["faults"] if k[0] in ("cnot", "meas")})
            r.fixes = [c for c in sorted(exposed) if not self._wins(self._flip(sched, c), attack["faults"])]
            self.archive.append(attack["faults"])
        else:
            self.done = True
            self.outcome = "holds"
            r.note = (f"Neither RL Noise nor the exact shortest-path scout finds an attack within the "
                      f"{adv.budget(self.d):.0f}-bit budget. The circuit holds "
                      f"(effective distance {r.effective_distance} of {self.d}).")
        self.rounds.append(r)
        return r

    @staticmethod
    def _train(agent: NoiseAgent, episodes: int):
        log = agent.train(episodes)
        final = agent.greedy_attack()
        best = log.best
        attack = final if (final and (best is None or final["cost"] <= best["cost"] + 1e-9)) else best
        return attack, (log.win_rate[-1] if log.win_rate else 0.0)

    def architect_move(self) -> Round:
        """The Architect patches one check: the flip that beats the most attacks seen so far."""
        r = self.rounds[-1]
        now = sum(self._wins(self.schedule, f) for f in self.archive)
        moves = [(c,) for c in self.inner]
        for size in (1, 2):  # patch one check; if no single patch helps, try re-wiring two together
            if size == 2:
                moves = [(a, b) for i, a in enumerate(self.inner) for b in self.inner[i + 1:]]
            best_key, best = None, []
            for move in moves:
                cand = self.schedule
                for c in move:
                    cand = self._flip(cand, c)
                lose = sum(self._wins(cand, f) for f in self.archive)
                key = (lose, -adv.effective_distance(self.d, cand))
                if best_key is None or key < best_key:
                    best_key, best = key, [(move, cand)]
                elif key == best_key:
                    best.append((move, cand))
            if best_key[0] < now:
                break
        else:  # no re-wiring of one or two checks stops anything Noise has found
            self.done = True
            faults = r.attack["faults"]
            if all(self._wins(s, faults) for s in cn.SCHEDULES):  # beats all-N AND all-Z
                self.outcome = "decoder"
                others = [adv.DECODER_NAMES[x] for x in adv.DECODERS
                          if x != self.decoder and not adv.judge(self.d, "Z", x, faults)["noise_wins"]]
                r.note = ("No CNOT order stops this attack: it beats the circuit wired all-N and all-Z alike. "
                          "The weakness is in the decoder, not the circuit"
                          + (f" ({' and '.join(others)} survive the same faults)." if others else "."))
            else:
                self.outcome = "stuck"
                r.note = ("Every re-wiring of one or two checks reopens an attack Noise already knows. "
                          "The Architect is stuck in a local optimum.")
            return r
        move, cand = self.rng.choice(best)
        orders = cn.per_check(self.code, cand)
        r.flip, r.flip_to = list(move), [orders[c] for c in move]
        r.beats = best_key[0]
        self.schedule = cand
        return r

    def human_move(self, checks: list[int]) -> dict:
        """The PLAYER is the Architect: re-wire these checks. Says whether it stopped Noise's last attack."""
        r = self.rounds[-1]
        cand = self.schedule
        for c in checks:
            cand = self._flip(cand, c)
        orders = cn.per_check(self.code, cand)
        stops_last = r.attack is None or not self._wins(cand, r.attack["faults"])
        r.flip, r.flip_to = list(checks), [orders[c] for c in checks]
        self.schedule = cand
        return {"stops_last": stops_last, "to_n": any(orders[c] == "N" for c in checks),
                "still_open": sum(self._wins(cand, f) for f in self.archive)}

    def step(self) -> Round:
        r = self.noise_move()
        if not self.done:
            self.architect_move()
        return r

    def run(self, max_rounds: int = 12, progress=None) -> list[Round]:
        while not self.done and len(self.rounds) < max_rounds:
            self.step()
            if progress is not None:
                progress(self)
        return self.rounds
