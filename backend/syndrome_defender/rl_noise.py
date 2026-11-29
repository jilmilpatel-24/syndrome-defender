"""RL Noise: a reinforcement-learning attacker that learns to break the Architect's circuit by playing.

Unlike the shortest-path AI Noise (adversary.ai_attack), the RL agent knows nothing about detector graphs
or matching. It only sees the alarms its faults have set off so far, picks the next fault, and is told at the
end whether the decoder was fooled. The decoder is a black box, so the same agent can attack MWPM,
Union-Find or correlated MWPM and discover each one's own weak spots.

  state   s : the Z- and X-detector alarms lit by the faults placed so far, plus the true logical flip
  action  a : one more single fault (location + Pauli) that still fits in the budget, never the same twice
  episode   : place faults until the decoder is fooled or the budget is spent
  reward    : 1 - 0.5 * cost / budget if the decoder was fooled (cheaper wins score more), else 0

Policy: linear softmax  pi(a | s) = softmax(theta_a + W_a . s)  trained with REINFORCE (policy gradient)
with a running-mean baseline, an entropy bonus and Adam. theta learns WHICH first fault is promising (the
hooks); W learns, given the alarms the first fault lit, which fault to add next. Pure numpy, a few seconds.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from . import adversary as adv


def _decoder_fooled(distance, schedule, decoder, zd, xd, obs) -> bool:
    pred, _ = adv.decode(distance, schedule, decoder, zd, xd)
    return pred != obs


@dataclass
class Episode:
    actions: list
    states: list
    masks: list      # the policy's probabilities at each step (0 = action not allowed)
    reward: float
    win: bool
    cost: float


@dataclass
class TrainLog:
    episodes: list = field(default_factory=list)   # episode count at each log point
    win_rate: list = field(default_factory=list)   # fraction of sampled attacks that fooled the decoder
    greedy_cost: list = field(default_factory=list)  # bits of the agent's greedy attack (None if it fails)
    best: dict | None = None                       # cheapest winning attack seen during training


class NoiseAgent:
    def __init__(self, distance: int, schedule: str, decoder: str, seed: int = 0, lr: float = 0.2,
                 entropy: float = 0.01) -> None:
        self.d, self.schedule, self.decoder = distance, schedule, decoder
        mdl = adv.model(distance, schedule)
        self.faults = mdl.faults
        e = mdl.effects
        self.zdet, self.xdet = e.zdet.astype(np.uint8), e.xdet.astype(np.uint8)
        self.obs = e.obs.astype(np.uint8)
        self.cost = np.array([adv.fault_cost(k) for k, _ in self.faults])
        self.budget = adv.budget(distance)
        self.n_act = len(self.faults)
        self.n_state = self.zdet.shape[1] + self.xdet.shape[1] + 1
        self.theta = np.zeros(self.n_act)
        self.W = np.zeros((self.n_act, self.n_state))
        self.lr, self.ent = lr, entropy
        self.rng = np.random.default_rng(seed)
        self.baseline = 0.0
        # Adam state
        self._m = [np.zeros_like(self.theta), np.zeros_like(self.W)]
        self._v = [np.zeros_like(self.theta), np.zeros_like(self.W)]
        self._t = 0

    def retarget(self, schedule: str) -> None:
        """Keep what the agent has learned, but attack a re-wired circuit (same fault list, new effects).
        Used by the arms race: the Architect changes the circuit, the Noise adapts."""
        mdl = adv.model(self.d, schedule)
        assert mdl.faults == self.faults
        e = mdl.effects
        self.schedule = schedule
        self.zdet, self.xdet = e.zdet.astype(np.uint8), e.xdet.astype(np.uint8)
        self.obs = e.obs.astype(np.uint8)
        self.baseline = 0.0

    # ------------------------------------------------------------------ policy
    def _probs(self, s: np.ndarray, mask: np.ndarray) -> np.ndarray:
        """s is the list of lit state bits (sparse: only a handful of alarms are ever lit)."""
        z = self.theta + self.W[:, s].sum(axis=1) if len(s) else self.theta.copy()
        z = np.where(mask, z, -np.inf)
        z -= z.max()
        p = np.exp(z)
        return p / p.sum()

    def episode(self, greedy: bool = False) -> Episode:
        zd = np.zeros(self.zdet.shape[1], dtype=np.uint8)
        xd = np.zeros(self.xdet.shape[1], dtype=np.uint8)
        obs = 0
        spent = 0.0
        used = np.zeros(self.n_act, dtype=bool)
        actions, states, masks = [], [], []
        while True:
            mask = (~used) & (self.cost <= self.budget - spent + 1e-9)
            if not mask.any():
                return Episode(actions, states, masks, 0.0, False, spent)
            s = np.flatnonzero(np.concatenate([zd, xd, [obs]]))
            p = self._probs(s, mask)
            a = int(np.argmax(p)) if greedy else int(self.rng.choice(self.n_act, p=p))
            actions.append(a)
            states.append(s)
            masks.append(p)
            used[a] = True
            spent += self.cost[a]
            zd ^= self.zdet[a]
            xd ^= self.xdet[a]
            obs ^= int(self.obs[a])
            if _decoder_fooled(self.d, self.schedule, self.decoder, zd, xd, obs):
                return Episode(actions, states, masks, 1.0 - 0.5 * spent / self.budget, True, spent)

    # ------------------------------------------------------------------ learning
    def _adam(self, grads) -> None:
        self._t += 1
        b1, b2 = 0.9, 0.999
        for i, (param, g) in enumerate(zip((self.theta, self.W), grads)):
            self._m[i] = b1 * self._m[i] + (1 - b1) * g
            self._v[i] = b2 * self._v[i] + (1 - b2) * g * g
            mh = self._m[i] / (1 - b1 ** self._t)
            vh = self._v[i] / (1 - b2 ** self._t)
            param += self.lr * mh / (np.sqrt(vh) + 1e-8)  # gradient ASCENT on expected reward

    def update(self, batch: list[Episode]) -> None:
        g_theta = np.zeros_like(self.theta)
        g_W = np.zeros_like(self.W)
        for ep in batch:
            adv_ = ep.reward - self.baseline
            for a, s, p in zip(ep.actions, ep.states, ep.masks):  # masks holds the step's probabilities
                mask = p > 0
                g = -p
                g[a] += 1.0                                   # d log pi(a|s) / d logits
                logp = np.log(p[mask])
                g_ent = np.zeros_like(p)
                g_ent[mask] = -p[mask] * (logp + (-(p[mask] * logp).sum()))  # d entropy / d logits
                gl = adv_ * g + self.ent * g_ent
                g_theta += gl
                if len(s):
                    g_W[:, s] += gl[:, None]
        n = len(batch)
        self.baseline = 0.9 * self.baseline + 0.1 * float(np.mean([ep.reward for ep in batch]))
        self._adam((g_theta / n, g_W / n))

    def attack(self, ep: Episode) -> list:
        return [self.faults[a] for a in ep.actions]

    def train(self, episodes: int = 6000, batch: int = 64, log_every: int = 256, progress=None,
              log: TrainLog | None = None, collect: set | None = None) -> TrainLog:
        """Play `episodes` more attacks, learning after every batch. Pass the previous log to continue it."""
        log = log if log is not None else TrainLog()
        wins, seen = 0, 0
        done = log.episodes[-1] if log.episodes else 0
        episodes += done
        while done < episodes:
            eps = [self.episode() for _ in range(batch)]
            done += batch
            for ep in eps:
                wins += ep.win
                seen += 1
                if ep.win and collect is not None:  # every distinct winning attack (as a set of fault rows)
                    collect.add(tuple(sorted(ep.actions)))
                if ep.win and (log.best is None or ep.cost < log.best["cost"] - 1e-9):
                    log.best = {"faults": self.attack(ep), "cost": float(ep.cost), "n_faults": len(ep.actions),
                                "found_at": done}
            self.update(eps)
            if done % log_every < batch or done >= episodes:
                g = self.episode(greedy=True)
                log.episodes.append(done)
                log.win_rate.append(wins / max(seen, 1))
                log.greedy_cost.append(round(float(g.cost), 2) if g.win else None)
                wins, seen = 0, 0
                if progress is not None:
                    progress(done, episodes, log)
        return log

    def greedy_attack(self) -> dict | None:
        g = self.episode(greedy=True)
        if not g.win:
            return None
        return {"faults": self.attack(g), "cost": float(g.cost), "n_faults": len(g.actions)}


def train_rl_noise(distance: int, schedule: str, decoder: str, episodes: int = 6000, seed: int = 0,
                   progress=None) -> dict:
    """Train a fresh agent; return its learning curve and the attack it ended up with."""
    agent = NoiseAgent(distance, schedule, decoder, seed=seed)
    log = agent.train(episodes, progress=progress)
    final = agent.greedy_attack()
    best = final if (final and (log.best is None or final["cost"] <= log.best["cost"])) else log.best
    return {
        "episodes": log.episodes,
        "win_rate": log.win_rate,
        "greedy_cost": log.greedy_cost,
        "attack": best,                  # cheapest winning attack (greedy policy, else best sampled one)
        "greedy_wins": final is not None,
        "budget": agent.budget,
        "random_win_rate": None,
    }


def random_win_rate(distance: int, schedule: str, decoder: str, episodes: int = 2000, seed: int = 0) -> float:
    """The same environment with a uniformly random attacker (untrained agent), for comparison."""
    agent = NoiseAgent(distance, schedule, decoder, seed=seed)
    return float(np.mean([agent.episode().win for _ in range(episodes)]))
