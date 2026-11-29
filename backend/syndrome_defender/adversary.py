"""Adversary mode: the player is the NOISE, attacking a circuit the ARCHITECT built.

Architect picks: code distance (3 or 5), CNOT order ("N" exposes hooks, "Z" is safe), and a decoder:
    "mwpm"        Minimum-Weight Perfect Matching (PyMatching) on the circuit's own error model
    "uf"          Union-Find (Delfosse & Nickerson): grow clusters around alarms, then peel a fix
    "correlated"  MWPM that first solves the X-check graph and then makes the matching Y-type faults cheap
Noise drops faults (circuit_noise locations). Each fault costs -log2 p bits ("improbability").
Noise wins a round if the decoder ends up flipping the logical qubit, within the budget.

The decoders all work on the DETECTOR GRAPH built from every single fault the circuit can suffer:
a fault that flips two detectors is an edge, one that flips one detector is an edge to the boundary.
"""

from __future__ import annotations

import heapq
import json
import math
import os
import random
import threading
import time
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np
import pymatching

from . import circuit_noise as cn

DECODERS = ("mwpm", "uf", "correlated")
DECODER_NAMES = {"mwpm": "MWPM · PyMatching", "uf": "Union-Find", "correlated": "Correlated MWPM",
                 "correlated_v1": "Correlated MWPM v1 (before the fix)"}
# "correlated_v1" is the original correlated decoder, kept (not offered in the game) to show the bug RL Noise found:
# it made EVERY Z-edge linked to the X-matching's edges nearly free. An attack whose X-halves mislead the X-matching
# then got a free path to the boundary. The fix (two rounds, each checked by re-running RL Noise):
#   1. a linked Z-edge only gets cheaper if it touches a lit Z-alarm (its Z-half agrees with what was measured);
#   2. it gets HALF price, not nearly free: the X-matching is evidence for a Y fault, not proof.
# The fixed decoder is also more accurate on random noise (d = 5, Z-order, 20,000 shots: p = 0.4%: 0.12% -> 0.07%,
# p = 0.8%: 0.94% -> 0.51% logical errors; plain MWPM: 0.10%, 0.74%).
_CHEAP = 0.05  # correlated_v1: weight of a Z-graph edge whose X-half the X-matching already found
_TRUST = 0.5   # correlated (fixed): such an edge costs HALF its usual weight, and only if it touches a lit alarm


def budget(distance: int) -> float:
    """Just under what a well-built code needs: ceil(d/2) faults of ~10 bits each."""
    return 10.0 * (math.ceil(distance / 2) - 0.5)


def fault_cost(key: tuple) -> float:
    return cn.FAULT_COST[key[0]]


def _weight(p: float) -> float:
    return math.log((1 - p) / p)


# --------------------------------------------------------------------------
# Every single fault, and the detector graphs built from them
# --------------------------------------------------------------------------
@dataclass
class Model:
    mem: cn.Memory
    faults: list                 # (key, pauli) per single fault
    index: dict                  # (key, pauli) -> row
    effects: cn.Effects          # rows = single faults
    zkey: list                   # per fault: tuple of Z-detector ids it flips (or None if > 2)
    xkey: list
    z_edges: dict                # edge key -> {"p", "obs", "fault"} (most likely fault on that edge)
    x_edges: dict
    links: dict = field(default_factory=dict)   # X-edge key -> set of Z-edge keys (Y-type faults)
    n_hyper: int = 0             # faults flipping > 2 Z-detectors (left out of the graph)
    z_all: dict = field(default_factory=dict)   # (edge key, obs) -> entry: BOTH variants when two faults
                                                # light the same alarms but differ on the logical qubit


def _edges(keys, probs, obs, rows):
    edges: dict = {}
    for r, k in enumerate(keys):
        if k is None or len(k) == 0:
            continue
        p, o = probs[r], int(obs[r])
        e = edges.get(k)
        if e is None:
            edges[k] = {"p": p, "obs": o, "fault": rows[r]}
        elif e["obs"] == o:
            e["p"] = e["p"] * (1 - p) + p * (1 - e["p"])  # two independent ways to flip the same edge
        elif p > e["p"]:
            edges[k] = {"p": p, "obs": o, "fault": rows[r]}
    return edges


@lru_cache(maxsize=None)
def model(distance: int, schedule: str) -> Model:
    mem = cn.memory(distance, schedule)
    faults = [(k, p) for k in mem.all_locations() for p in (("X",) if k[0] == "meas" else cn.PAULIS)]
    eff = cn.propagate(mem, [[f] for f in faults])
    probs = [cn.FAULT_P[k[0]] for k, _ in faults]

    def keys(det):
        out = []
        for row in det:
            nz = tuple(int(i) for i in np.flatnonzero(row))
            out.append(nz if len(nz) <= 2 else None)
        return out

    zkey, xkey = keys(eff.zdet), keys(eff.xdet)
    n_hyper = sum(k is None for k in zkey)
    z_edges = _edges(zkey, probs, eff.obs, faults)
    z_all = {}
    for o in (0, 1):
        sel = [k if (k is not None and int(eff.obs[r]) == o) else None for r, k in enumerate(zkey)]
        for k, e in _edges(sel, probs, eff.obs, faults).items():
            z_all[(k, o)] = e
    x_edges = _edges(xkey, probs, np.zeros(len(faults), dtype=np.uint8), faults)
    links: dict = {}
    for r in range(len(faults)):
        if zkey[r] and xkey[r]:
            links.setdefault(xkey[r], set()).add(zkey[r])
    return Model(mem, faults, {f: i for i, f in enumerate(faults)}, eff, zkey, xkey, z_edges, x_edges,
                 links, n_hyper, z_all)


def _matching(edges: dict, n_nodes: int, cheap: set = frozenset(), scale: float | None = None) -> pymatching.Matching:
    """scale=None: edges in `cheap` get the fixed weight _CHEAP (v1); else their weight is multiplied by scale."""
    m = pymatching.Matching()
    for k, e in edges.items():
        w = _weight(e["p"])
        if k in cheap:
            w = _CHEAP if scale is None else w * scale
        ids = {0} if e["obs"] else set()
        if len(k) == 2:
            m.add_edge(k[0], k[1], fault_ids=ids, weight=w, error_probability=e["p"], merge_strategy="smallest-weight")
        else:
            m.add_boundary_edge(k[0], fault_ids=ids, weight=w, error_probability=e["p"],
                                merge_strategy="smallest-weight")
    m.ensure_num_fault_ids(1)
    return m


@lru_cache(maxsize=None)
def _z_matching(distance: int, schedule: str) -> pymatching.Matching:
    mdl = model(distance, schedule)
    return _matching(mdl.z_edges, len(mdl.mem.z_det))


@lru_cache(maxsize=None)
def _x_matching(distance: int, schedule: str) -> pymatching.Matching:
    mdl = model(distance, schedule)
    return _matching(mdl.x_edges, len(mdl.mem.x_det))


def _edges_used(m: pymatching.Matching, syn: np.ndarray) -> list[tuple]:
    out = []
    for a, b in m.decode_to_edges_array(syn):
        a, b = int(a), int(b)
        out.append((a,) if b < 0 else (b,) if a < 0 else tuple(sorted((a, b))))
    return out


# --------------------------------------------------------------------------
# Union-Find decoder
# --------------------------------------------------------------------------
@lru_cache(maxsize=None)
def _uf_graph(distance: int, schedule: str):
    """Adjacency for Union-Find: node B = boundary. Each edge keeps its observable flag."""
    mdl = model(distance, schedule)
    B = len(mdl.mem.z_det)
    edge_list = []  # (u, v, key, obs)
    for k, e in mdl.z_edges.items():
        u, v = (k[0], k[1]) if len(k) == 2 else (k[0], B)
        edge_list.append((u, v, k, e["obs"]))
    adj: dict[int, list[int]] = {}
    for i, (u, v, _, _) in enumerate(edge_list):
        adj.setdefault(u, []).append(i)
        adj.setdefault(v, []).append(i)
    return B, edge_list, adj


def union_find_decode(distance: int, schedule: str, syn: np.ndarray) -> tuple[int, list[tuple]]:
    """Returns (predicted observable flip, edges used). Unweighted growth in half-edge steps."""
    B, edges, adj = _uf_graph(distance, schedule)
    parent = list(range(B + 1))
    parity = [0] * (B + 1)        # number of alarms in the cluster, mod 2 (kept at the root)
    touches_b = [False] * (B + 1)
    touches_b[B] = True
    defects = [int(i) for i in np.flatnonzero(syn)]
    for dnode in defects:
        parity[dnode] = 1
    growth = [0] * len(edges)     # 0, 1 (half grown) or 2 (fully grown)
    members: dict[int, set] = {i: {i} for i in range(B + 1)}

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def odd(root):
        return parity[root] == 1 and not touches_b[root]

    active = {find(dn) for dn in defects}
    for _ in range(4 * (B + 1)):
        active = {r for r in {find(a) for a in active} if odd(r)}
        if not active:
            break
        fused = []
        for root in list(active):
            for node in list(members[root]):
                for ei in adj.get(node, ()):
                    if growth[ei] < 2:
                        growth[ei] += 1
                        if growth[ei] == 2:
                            fused.append(ei)
        for ei in fused:
            u, v = find(edges[ei][0]), find(edges[ei][1])
            if u == v:
                continue
            if len(members[u]) < len(members[v]):
                u, v = v, u
            parent[v] = u
            members[u] |= members.pop(v)
            parity[u] ^= parity[v]
            touches_b[u] = touches_b[u] or touches_b[v]
            active.add(u)

    # peeling: spanning forest of the fully grown edges, rooted at the boundary when possible
    grown = [i for i, g in enumerate(growth) if g == 2]
    gadj: dict[int, list[int]] = {}
    for i in grown:
        u, v = edges[i][0], edges[i][1]
        gadj.setdefault(u, []).append(i)
        gadj.setdefault(v, []).append(i)
    is_def = [0] * (B + 1)
    for dn in defects:
        is_def[dn] = 1
    seen = [False] * (B + 1)
    used, obs = [], 0
    roots = [B] + defects
    for root in roots:
        if seen[root]:
            continue
        seen[root] = True
        order, tree_parent = [root], {root: None}
        k = 0
        while k < len(order):
            node = order[k]
            k += 1
            for ei in gadj.get(node, ()):
                u, v = edges[ei][0], edges[ei][1]
                other = v if u == node else u
                if not seen[other]:
                    seen[other] = True
                    tree_parent[other] = ei
                    order.append(other)
        for node in reversed(order[1:]):  # leaves first
            if is_def[node] and node != B:
                ei = tree_parent[node]
                u, v = edges[ei][0], edges[ei][1]
                other = v if u == node else u
                is_def[node] = 0
                if other != B:
                    is_def[other] ^= 1
                used.append(edges[ei][2])
                obs ^= edges[ei][3]
    return obs, used


# --------------------------------------------------------------------------
# Judging an attack
# --------------------------------------------------------------------------
def decode(distance: int, schedule: str, decoder: str, zdet: np.ndarray, xdet: np.ndarray) -> tuple[int, list[tuple]]:
    """Predicted logical flip and the Z-graph edges the decoder used as its fix."""
    if decoder == "uf":
        return union_find_decode(distance, schedule, zdet)
    mdl = model(distance, schedule)
    if decoder in ("correlated", "correlated_v1") and xdet.any():
        xm = _x_matching(distance, schedule)
        lit = set(np.flatnonzero(zdet).tolist())
        cheap = set()
        for k in _edges_used(xm, xdet):
            for z in mdl.links.get(k, ()):
                if decoder == "correlated_v1" or lit.intersection(z):
                    cheap.add(z)
        if cheap:
            m = _matching(mdl.z_edges, len(mdl.mem.z_det), cheap,
                          None if decoder == "correlated_v1" else _TRUST)
            return int(m.decode(zdet)[0]), _edges_used(m, zdet)
    m = _z_matching(distance, schedule)
    return int(m.decode(zdet)[0]), _edges_used(m, zdet)


def effect_of(distance: int, schedule: str, faults: list[tuple[tuple, str]]):
    """Combined Z-detectors, X-detectors and logical flip of a set of faults (XOR of single effects)."""
    mdl = model(distance, schedule)
    e = mdl.effects
    zd = np.zeros(e.zdet.shape[1], dtype=np.uint8)
    xd = np.zeros(e.xdet.shape[1], dtype=np.uint8)
    obs = 0
    for f in faults:
        r = mdl.index[f]
        zd ^= e.zdet[r]
        xd ^= e.xdet[r]
        obs ^= int(e.obs[r])
    return zd, xd, obs


def judge(distance: int, schedule: str, decoder: str, faults: list[tuple[tuple, str]]) -> dict:
    """Did the attack flip the logical qubit past the decoder?"""
    mdl = model(distance, schedule)
    t0 = time.perf_counter()
    zd, xd, obs = effect_of(distance, schedule, faults)
    pred, used = decode(distance, schedule, decoder, zd, xd)
    ms = (time.perf_counter() - t0) * 1000
    # the decoder's fix, drawn as the data qubits its chosen faults would have hit (final X frame)
    fix = np.zeros(mdl.mem.n_data, dtype=np.uint8)
    for k in used:
        e = mdl.z_edges.get(k)
        if e is not None:
            fix ^= mdl.effects.final[mdl.index[e["fault"]]]
    err = cn.propagate(mdl.mem, [faults]).final[0]
    cost = sum(fault_cost(k) for k, _ in faults)
    return {
        "noise_wins": bool(pred != obs),
        "logical_flipped_by_errors": bool(obs),
        "decoder_flipped": bool(pred),
        "z_alarms": int(zd.sum()),
        "x_alarms": int(xd.sum()),
        "cost": cost,
        "n_faults": len(faults),
        "decoder_ms": ms,
        "fix_qubits": [int(q) for q in np.flatnonzero(fix)],
        "residual_qubits": [int(q) for q in np.flatnonzero(fix ^ err)],
        "hooks": sum(len(mdl.mem.hook_footprint(k, p)) >= 2 for k, p in faults),
    }


# --------------------------------------------------------------------------
# Effective distance and the AI Noise (shortest-path attacker)
# --------------------------------------------------------------------------
def _logical_path(distance: int, schedule: str, weight_fn, rng: random.Random | None = None) -> list[tuple]:
    """Returns a list of (edge key, observable) steps."""
    """Cheapest set of graph edges that flips the logical qubit without setting off any alarm:
    a path from the boundary back to the boundary with odd observable parity (Dijkstra)."""
    mdl = model(distance, schedule)
    B = len(mdl.mem.z_det)
    adj: dict[int, list] = {}
    for (k, o), e in mdl.z_all.items():
        u, v = (k[0], k[1]) if len(k) == 2 else (k[0], B)
        w = weight_fn(e)
        if rng is not None:
            w *= 1 + 0.15 * rng.random()
        adj.setdefault(u, []).append((v, w, o, (k, o)))
        adj.setdefault(v, []).append((u, w, o, (k, o)))
    start = (B, 0)
    dist = {start: 0.0}
    prev: dict = {}
    pq = [(0.0, B, 0)]
    while pq:
        dd, u, par = heapq.heappop(pq)
        if (u, par) == (B, 1):
            break
        if dd > dist.get((u, par), math.inf):
            continue
        for v, w, o, k in adj.get(u, ()):
            st = (v, par ^ o)
            nd = dd + w
            if nd < dist.get(st, math.inf):
                dist[st] = nd
                prev[st] = ((u, par), k)
                heapq.heappush(pq, (nd, v, par ^ o))
    if (B, 1) not in prev:
        return []
    path, st = [], (B, 1)
    while st != start:
        st, k = prev[st]
        path.append(k)
    return path[::-1]


@lru_cache(maxsize=None)
def effective_distance(distance: int, schedule: str) -> int:
    """Fewest faults that flip the logical qubit with no alarm at all (graph-like faults)."""
    return len(_logical_path(distance, schedule, lambda e: 1.0))


def ai_attack(distance: int, schedule: str, decoder: str, tries: int = 30, seed: int = 0) -> dict | None:
    """Search for the cheapest attack that beats the decoder: take cheap undetectable logical chains,
    and try placing only part of each chain (the decoder then 'completes' it the wrong way)."""
    mdl = model(distance, schedule)
    rng = random.Random(seed)
    best = None
    for i in range(tries):
        path = _logical_path(distance, schedule, lambda e: -math.log2(e["p"]), rng if i else None)
        faults = [mdl.z_all[k]["fault"] for k in path]
        n = len(faults)
        for j in range(1, n):
            for part in (faults[:j], faults[j:]):
                cost = sum(fault_cost(k) for k, _ in part)
                if best is not None and cost >= best["cost"]:
                    continue
                res = judge(distance, schedule, decoder, part)
                if res["noise_wins"]:
                    best = {"faults": part, "cost": cost, "n_faults": len(part), "chain_length": n}
    return best


# --------------------------------------------------------------------------
# Statistics: logical error rate when every fault happens at random (Monte Carlo)
# --------------------------------------------------------------------------
def logical_error_rate(distance: int, schedule: str, p: float, shots: int = 4000, seed: int = 1,
                       decoder: str = "mwpm") -> float:
    """Every single fault happens independently with probability p * (its relative weight).
    Sampled from the fault table, decoded, compared with the true logical flip."""
    mdl = model(distance, schedule)
    rel = np.array([cn.FAULT_P[k[0]] / cn.FAULT_P["data"] for k, _ in mdl.faults]) / 3  # 3 Paulis per place
    probs = np.clip(p * rel, 0, 0.5)
    rng = np.random.default_rng([seed, distance, int(p * 1e6)])
    e = mdl.effects
    zd = np.zeros((shots, e.zdet.shape[1]), dtype=np.uint8)
    xd = np.zeros((shots, e.xdet.shape[1]), dtype=np.uint8)
    obs = np.zeros(shots, dtype=np.uint8)
    counts = rng.binomial(shots, probs)  # how many shots each fault happens in
    for f in np.flatnonzero(counts):
        idx = rng.choice(shots, size=counts[f], replace=False)
        zd[idx] ^= e.zdet[f]
        xd[idx] ^= e.xdet[f]
        obs[idx] ^= e.obs[f]
    if decoder == "mwpm":
        pred = _z_matching(distance, schedule).decode_batch(zd)[:, 0]
    else:
        pred = np.array([decode(distance, schedule, decoder, zd[s], xd[s])[0] for s in range(shots)])
    return float(np.mean(pred != obs))


# --------------------------------------------------------------------------
# Leaderboard (a JSON file next to the backend)
# --------------------------------------------------------------------------
LEADERBOARD = os.environ.get("SD_LEADERBOARD", os.path.join(os.path.dirname(__file__), "..", "leaderboard.json"))
_lock = threading.Lock()


def load_leaderboard() -> list[dict]:
    try:
        with open(LEADERBOARD, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def add_to_leaderboard(name: str, distance: int, schedule: str, decoder: str, faults, cost: float) -> dict:
    entry = {"name": (name or "anonymous").strip()[:24], "distance": distance, "schedule": schedule,
             "decoder": decoder, "n_faults": len(faults), "cost": round(cost, 2), "time": int(time.time()),
             "faults": [[list(k), p] for k, p in faults]}
    with _lock:
        board = load_leaderboard()
        board.append(entry)
        with open(LEADERBOARD, "w", encoding="utf-8") as f:
            json.dump(board, f, indent=1)
    return entry


def top_attacks(distance: int, schedule: str, decoder: str, n: int = 8) -> list[dict]:
    rows = [e for e in load_leaderboard()
            if e["distance"] == distance and e["schedule"] == schedule and e["decoder"] == decoder]
    return sorted(rows, key=lambda e: (e["cost"], e["time"]))[:n]


def fewest_faults_table() -> dict:
    """Per (distance, schedule, decoder): the fewest faults any player needed. Over many players this
    is a measurement of the circuit's effective distance under that decoder."""
    out: dict = {}
    for e in load_leaderboard():
        k = (e["distance"], e["schedule"], e["decoder"])
        out[k] = min(out.get(k, 99), e["n_faults"])
    return out
