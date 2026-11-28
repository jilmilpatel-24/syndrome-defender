"""Circuit-level surface-code memory experiment (used by the Adversary mode).

The experiment ("Z-basis memory"):
    * prepare every data qubit in |0>                 -> logical |0>
    * repeat `rounds` times: measure every check with its own ancilla
          Z-checks: 4 layers of CNOT data -> ancilla, measure
          X-checks: H, 4 layers of CNOT ancilla -> data, H, measure
    * measure every data qubit in Z                   -> logical Z (a full row)

The Noise player may drop faults at these LOCATIONS:
    ("data",  t, q)        Pauli on data qubit q just before round t (t = rounds + 1: just before read-out)
    ("idle",  t, q)        Pauli on data qubit q halfway through round t's Z-check CNOTs
    ("cnot",  t, c, k)     Pauli on check c's ancilla right after its k-th CNOT  (the source of HOOK errors)
    ("meas",  t, c)        check c's measurement in round t reads the wrong value

Hook errors: an X fault on an X-check ancilla halfway through its CNOTs is copied onto every data qubit
its remaining CNOTs touch. The CNOT ORDER (chosen by the Architect) decides the shape of that copy:
    "Z" order  TL, TR, BL, BR   -> after 2 CNOTs the copy lands on BL+BR: a horizontal pair (harmless)
    "N" order  TL, BL, TR, BR   -> after 2 CNOTs the copy lands on TR+BR: a VERTICAL pair, parallel to the
                                   logical X (a full column) -> one fault does the work of two
Z-check ancillas can only hook Z errors, which this Z-basis memory cannot see, so their order is fixed.

DETECTORS (what the decoder sees) are changes in a check's value:
    Z-check c, round t:      m(t) xor m(t-1)       (m(0) = 0: |0...0> already satisfies every Z-check)
    Z-check c, read-out:     parity of the final data bits on c, xor m(rounds)
    X-check c, round t >= 2: m(t) xor m(t-1)       (the first X-check result is random, so no detector)
OBSERVABLE: parity of the final data bits on row 0 (logical Z). If it flips, the logical qubit was lost.

Faults are Pauli errors pushed through a Clifford circuit, so their effects simply XOR together.
`propagate` does that fast with numpy; `propagate_qiskit` does the same with Qiskit's Pauli.evolve,
and `replay_on_aer` inserts the faults as gates and runs the real circuit on the Aer stabilizer simulator.
Tests check all three agree.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from .surface_code import SurfaceCode, build

SCHEDULES = ("N", "Z")  # one order for every X-check; a string like "NZZN..." gives each X-check its own
ORDERS = {"Z": ("TL", "TR", "BL", "BR"), "N": ("TL", "BL", "TR", "BR")}
Z_CHECK_ORDER = ORDERS["N"]

# Fault kinds: probability per fault and its cost in bits (-log2 p). Likely faults are cheap.
FAULT_P = {"data": 2 ** -10, "cnot": 2 ** -10.6, "meas": 2 ** -10, "idle": 2 ** -11.7}
FAULT_COST = {k: -math.log2(p) for k, p in FAULT_P.items()}
PAULIS = ("X", "Y", "Z")
_XZ = {"X": (1, 0), "Y": (1, 1), "Z": (0, 1)}


def corners(code: SurfaceCode, chk) -> dict[str, int]:
    """Data qubits at the corners of a check: {"TL": q, "TR": q, "BL": q, "BR": q} (edge checks have 2)."""
    d = code.distance
    i, j = int(round(chk.y + 0.5)), int(round(chk.x + 0.5))
    cand = {"TL": (i - 1, j - 1), "TR": (i - 1, j), "BL": (i, j - 1), "BR": (i, j)}
    return {k: r * d + c for k, (r, c) in cand.items() if 0 <= r < d and 0 <= c < d}


@dataclass(frozen=True, eq=False)  # hashed by identity (instances are cached)
class Memory:
    distance: int
    rounds: int
    schedule: str
    code: SurfaceCode
    ops: tuple            # the circuit, as simple instructions (see _build_ops)
    cnot_order: dict      # check id -> tuple of data qubits in CNOT order
    meas_keys: tuple      # ("Z"|"X", t, check id) per measurement, in order
    z_det: tuple          # (t, check id) per Z-type detector (t = rounds + 1: read-out)
    x_det: tuple          # (t, check id) per X-type detector

    @property
    def n_data(self) -> int:
        return self.code.num_data

    @property
    def n_qubits(self) -> int:
        return self.code.num_data + len(self.code.checks)

    def ancilla(self, check_id: int) -> int:
        return self.code.num_data + check_id

    def fault_qubit(self, key: tuple) -> int:
        return key[2] if key[0] in ("data", "idle") else self.ancilla(key[2])

    def all_locations(self) -> list[tuple]:
        """Every place a fault can go."""
        out = []
        n = self.n_data
        for t in range(1, self.rounds + 2):
            out += [("data", t, q) for q in range(n)]
        for t in range(1, self.rounds + 1):
            out += [("idle", t, q) for q in range(n)]
            for chk in self.code.checks:
                out += [("cnot", t, chk.id, k) for k in range(1, len(self.cnot_order[chk.id]))]
                out.append(("meas", t, chk.id))
        return out

    def hook_footprint(self, key: tuple, pauli: str) -> list[int]:
        """Data qubits a mid-CNOT ancilla fault gets copied onto (X faults spread from X-checks,
        Z faults from Z-checks)."""
        if key[0] != "cnot":
            return []
        chk = self.code.checks[key[2]]
        x, z = _XZ[pauli]
        spreads = (chk.kind == "X" and x) or (chk.kind == "Z" and z)
        return list(self.cnot_order[chk.id][key[3]:]) if spreads else []


def x_check_ids(code: SurfaceCode) -> list[int]:
    """X-check ids, in the order a per-check schedule string lists them."""
    return [c.id for c in code.checks if c.kind == "X"]


def per_check(code: SurfaceCode, schedule: str) -> dict[int, str]:
    """X-check id -> "N" or "Z" for a global ("N"/"Z") or per-check ("NZZN...") schedule."""
    xs = x_check_ids(code)
    if schedule in SCHEDULES:
        return {c: schedule for c in xs}
    if len(schedule) != len(xs) or set(schedule) - set(SCHEDULES):
        raise ValueError(f"schedule must be 'N', 'Z' or one of N/Z per X-check ({len(xs)} letters)")
    return dict(zip(xs, schedule))


def _build_ops(code: SurfaceCode, rounds: int, schedule: str):
    n = code.num_data
    anc = {c.id: n + c.id for c in code.checks}
    zs = [c for c in code.checks if c.kind == "Z"]
    xs = [c for c in code.checks if c.kind == "X"]
    xorder = per_check(code, schedule)
    order = {}
    for c in code.checks:
        cs = corners(code, c)
        slots = Z_CHECK_ORDER if c.kind == "Z" else ORDERS[xorder[c.id]]
        order[c.id] = tuple(cs[s] for s in slots if s in cs)

    ops: list[tuple] = []
    meas_keys: list[tuple] = []

    def cnot_layers(checks, ancilla_controls: bool, t: int, idle_after: int | None):
        done = {c.id: 0 for c in checks}
        slots = None
        for layer in range(4):
            for c in checks:
                cs = corners(code, c)
                slots = Z_CHECK_ORDER if c.kind == "Z" else ORDERS[xorder[c.id]]
                s = slots[layer]
                if s not in cs:
                    continue
                q = cs[s]
                ops.append(("cx", anc[c.id], q) if ancilla_controls else ("cx", q, anc[c.id]))
                done[c.id] += 1
                if done[c.id] < len(order[c.id]):
                    ops.append(("loc", ("cnot", t, c.id, done[c.id])))
            if idle_after is not None and layer == idle_after:
                ops.extend(("loc", ("idle", t, q)) for q in range(n))

    for t in range(1, rounds + 1):
        ops.extend(("loc", ("data", t, q)) for q in range(n))
        ops.append(("snap", t))
        cnot_layers(zs, False, t, idle_after=1)
        for c in zs:
            ops.append(("loc", ("meas", t, c.id)))
            ops.append(("m", anc[c.id]))
            meas_keys.append(("Z", t, c.id))
            ops.append(("r", anc[c.id]))
        ops.extend(("h", anc[c.id]) for c in xs)
        cnot_layers(xs, True, t, idle_after=None)
        ops.extend(("h", anc[c.id]) for c in xs)
        for c in xs:
            ops.append(("loc", ("meas", t, c.id)))
            ops.append(("m", anc[c.id]))
            meas_keys.append(("X", t, c.id))
            ops.append(("r", anc[c.id]))
    ops.extend(("loc", ("data", rounds + 1, q)) for q in range(n))
    ops.append(("snap", rounds + 1))
    ops.append(("md",))
    return tuple(ops), order, tuple(meas_keys)


@lru_cache(maxsize=None)
def memory(distance: int, schedule: str = "N", rounds: int | None = None) -> Memory:
    code = build(distance)
    if len(set(per_check(code, schedule).values())) == 1 and schedule not in SCHEDULES:
        return memory(distance, schedule[0], rounds)  # "NNNN..." is just "N"
    rounds = rounds or distance
    ops, order, meas_keys = _build_ops(code, rounds, schedule)
    z_ids = [c.id for c in code.checks if c.kind == "Z"]
    x_ids = [c.id for c in code.checks if c.kind == "X"]
    z_det = tuple((t, c) for t in range(1, rounds + 2) for c in z_ids)
    x_det = tuple((t, c) for t in range(2, rounds + 1) for c in x_ids)
    return Memory(distance, rounds, schedule, code, ops, order, meas_keys, z_det, x_det)


# --------------------------------------------------------------------------
# Fast propagation (numpy, many faults at once)
# --------------------------------------------------------------------------
@dataclass
class Effects:
    """What each row (a fault, or a group of faults) does to the experiment."""
    meas: np.ndarray      # rows x measurements: flipped results
    final: np.ndarray     # rows x data qubits: flipped final read-out bits
    zdet: np.ndarray      # rows x Z-detectors
    xdet: np.ndarray      # rows x X-detectors
    obs: np.ndarray       # rows: logical observable flipped?
    frames: dict          # t -> (rows x data) X part of the error on the data just before round t


def propagate(mem: Memory, rows: list[list[tuple[tuple, str]]]) -> Effects:
    """rows[i] = list of (location, Pauli) faults that happen together. Returns their combined effect."""
    F, nq, n = len(rows), mem.n_qubits, mem.n_data
    X = np.zeros((F, nq), dtype=np.uint8)
    Z = np.zeros((F, nq), dtype=np.uint8)
    inject: dict[tuple, list] = {}
    for r, faults in enumerate(rows):
        for key, pauli in faults:
            inject.setdefault(key, []).append((r, mem.fault_qubit(key), *_XZ[pauli]))
    meas = np.zeros((F, len(mem.meas_keys)), dtype=np.uint8)
    final = np.zeros((F, n), dtype=np.uint8)
    frames = {}
    mi = 0
    for op in mem.ops:
        kind = op[0]
        if kind == "loc":
            for r, q, x, z in inject.get(op[1], ()):
                X[r, q] ^= x
                Z[r, q] ^= z
        elif kind == "cx":
            c, t = op[1], op[2]
            X[:, t] ^= X[:, c]
            Z[:, c] ^= Z[:, t]
        elif kind == "h":
            q = op[1]
            X[:, q], Z[:, q] = Z[:, q].copy(), X[:, q].copy()
        elif kind == "m":
            meas[:, mi] = X[:, op[1]]
            mi += 1
        elif kind == "r":
            X[:, op[1]] = 0
            Z[:, op[1]] = 0
        elif kind == "snap":
            frames[op[1]] = X[:, :n].copy()
        elif kind == "md":
            final[:] = X[:, :n]
    zdet, xdet, obs = detectors(mem, meas, final)
    return Effects(meas, final, zdet, xdet, obs, frames)


@lru_cache(maxsize=None)
def _det_index(mem: Memory):
    pos = {k: i for i, k in enumerate(mem.meas_keys)}
    return pos


def detectors(mem: Memory, meas: np.ndarray, final: np.ndarray):
    """Turn flipped measurements into flipped detectors and the flipped observable."""
    pos = _det_index(mem)
    code, T = mem.code, mem.rounds
    zdet = np.zeros((meas.shape[0], len(mem.z_det)), dtype=np.uint8)
    for i, (t, c) in enumerate(mem.z_det):
        if t <= T:
            v = meas[:, pos[("Z", t, c)]].copy()
            if t > 1:
                v ^= meas[:, pos[("Z", t - 1, c)]]
        else:  # read-out: rebuild the check from the data bits
            v = final[:, list(code.checks[c].qubits)].sum(axis=1).astype(np.uint8) % 2
            v ^= meas[:, pos[("Z", T, c)]]
        zdet[:, i] = v
    xdet = np.zeros((meas.shape[0], len(mem.x_det)), dtype=np.uint8)
    for i, (t, c) in enumerate(mem.x_det):
        xdet[:, i] = meas[:, pos[("X", t, c)]] ^ meas[:, pos[("X", t - 1, c)]]
    row0 = [q for q in range(code.distance)]  # logical Z = row 0
    obs = final[:, row0].sum(axis=1).astype(np.uint8) % 2
    return zdet, xdet, obs


# --------------------------------------------------------------------------
# The same thing with Qiskit
# --------------------------------------------------------------------------
def build_qiskit_circuit(mem: Memory, faults: list[tuple[tuple, str]] = ()):
    """The memory experiment as a Qiskit circuit, with the given faults inserted as Pauli gates."""
    from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister

    n, nq = mem.n_data, mem.n_qubits
    qr = QuantumRegister(nq, "q")
    cm = ClassicalRegister(len(mem.meas_keys), "checks")
    cd = ClassicalRegister(n, "data")
    qc = QuantumCircuit(qr, cm, cd)
    inject: dict[tuple, list] = {}
    for key, pauli in faults:
        inject.setdefault(key, []).append((mem.fault_qubit(key), pauli))
    mi = 0
    for op in mem.ops:
        kind = op[0]
        if kind == "loc":
            for q, pauli in inject.get(op[1], ()):
                getattr(qc, pauli.lower())(q)
        elif kind == "cx":
            qc.cx(op[1], op[2])
        elif kind == "h":
            qc.h(op[1])
        elif kind == "m":
            qc.measure(op[1], cm[mi])
            mi += 1
        elif kind == "r":
            qc.reset(op[1])
        elif kind == "md":
            qc.measure(list(range(n)), cd)
    return qc


def propagate_qiskit(mem: Memory, faults: list[tuple[tuple, str]]) -> tuple[np.ndarray, np.ndarray]:
    """Push the faults through the circuit with qiskit.quantum_info.Pauli.evolve.
    Returns (flipped measurements, flipped final data bits)."""
    from qiskit.circuit.library import CXGate, HGate
    from qiskit.quantum_info import Pauli

    nq, n = mem.n_qubits, mem.n_data
    pauli = Pauli("I" * nq)
    inject: dict[tuple, list] = {}
    for key, p in faults:
        inject.setdefault(key, []).append((mem.fault_qubit(key), p))
    meas = np.zeros(len(mem.meas_keys), dtype=np.uint8)
    final = np.zeros(n, dtype=np.uint8)
    cx, h = CXGate(), HGate()
    mi = 0
    for op in mem.ops:
        kind = op[0]
        if kind == "loc":
            for q, p in inject.get(op[1], ()):
                single = Pauli(p)
                pauli = pauli.compose(single, qargs=[q])
        elif kind == "cx":
            pauli = pauli.evolve(cx, qargs=[op[1], op[2]], frame="s")
        elif kind == "h":
            pauli = pauli.evolve(h, qargs=[op[1]], frame="s")
        elif kind == "m":
            meas[mi] = int(pauli.x[op[1]])
            mi += 1
        elif kind == "r":
            z, x = pauli.z.copy(), pauli.x.copy()
            z[op[1]] = x[op[1]] = False
            pauli = Pauli((z, x))
        elif kind == "md":
            final[:] = pauli.x[:n].astype(np.uint8)
    return meas, final


def replay_on_aer(mem: Memory, faults: list[tuple[tuple, str]], seed: int = 1) -> tuple[np.ndarray, np.ndarray, int]:
    """Run the circuit with the faults on the Aer stabilizer simulator (one shot) and read the detectors.
    Returns (Z-detectors, X-detectors, observable) as measured."""
    from qiskit_aer import AerSimulator

    qc = build_qiskit_circuit(mem, faults)
    ref = build_qiskit_circuit(mem, [])
    sim = AerSimulator(method="stabilizer")
    out = []
    for circ in (qc, ref):
        bits = sim.run(circ, shots=1, memory=True, seed_simulator=seed).result().get_memory()[0]
        data_str, meas_str = bits.split()
        meas = np.array([int(b) for b in reversed(meas_str)], dtype=np.uint8)
        final = np.array([int(b) for b in reversed(data_str)], dtype=np.uint8)
        out.append((meas, final))
    # same seed -> the random first X-check results match, so XOR with the fault-free run leaves the flips
    meas = out[0][0] ^ out[1][0]
    final = out[0][1] ^ out[1][1]
    zdet, xdet, obs = detectors(mem, meas[None, :], final[None, :])
    return zdet[0], xdet[0], int(obs[0])
