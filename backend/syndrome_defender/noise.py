"""Noise sampling and syndrome extraction.

Two ways to get a syndrome:

1. ``measure_syndrome_qiskit`` (used by the game): builds a real stabilizer-measurement
   circuit in **Qiskit** and runs it on the **Aer** stabilizer simulator.
       round 1: measure every check  -> projects data qubits into the code space
       noise:   apply the sampled Pauli errors (X, Y or Z gates) on data qubits
       round 2: measure every check again
   syndrome = round1 XOR round2   (a check "lights up" when its value changed)
   Optional ``measurement_error`` flips round-2 readouts (Aer ReadoutError),
   which makes syndromes unreliable, just like real hardware.

2. ``syndrome_numpy``: syndrome = H @ error mod 2. Fast; used for threshold statistics
   with thousands of shots. Tests check both methods agree.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister
from qiskit_aer import AerSimulator
from qiskit_aer.noise import NoiseModel, ReadoutError

from .surface_code import SurfaceCode

NOISE_MODES = ("bitflip", "phaseflip", "depolarizing")


@dataclass
class PauliError:
    x: np.ndarray  # 1 where the qubit has an X component (X or Y)
    z: np.ndarray  # 1 where the qubit has a Z component (Z or Y)

    def labels(self) -> list[str]:
        out = []
        for xi, zi in zip(self.x, self.z):
            out.append({(0, 0): "I", (1, 0): "X", (0, 1): "Z", (1, 1): "Y"}[(int(xi), int(zi))])
        return out


def sample_error(code: SurfaceCode, p: float, mode: str, rng: np.random.Generator) -> PauliError:
    """Each data qubit gets an error with probability p."""
    if mode not in NOISE_MODES:
        raise ValueError(f"mode must be one of {NOISE_MODES}")
    n = code.num_data
    hit = rng.random(n) < p
    x = np.zeros(n, dtype=np.uint8)
    z = np.zeros(n, dtype=np.uint8)
    if mode == "bitflip":
        x[hit] = 1
    elif mode == "phaseflip":
        z[hit] = 1
    else:  # depolarizing: X, Y, Z equally likely
        kind = rng.integers(0, 3, size=n)
        x[hit & (kind != 2)] = 1  # X or Y
        z[hit & (kind != 0)] = 1  # Y or Z
    return PauliError(x, z)


def syndrome_numpy(code: SurfaceCode, err: PauliError) -> np.ndarray:
    return code.syndrome(err.x, err.z)


# --------------------------------------------------------------------------
# Qiskit circuit
# --------------------------------------------------------------------------
def build_syndrome_circuit(code: SurfaceCode, err: PauliError) -> QuantumCircuit:
    n_checks = len(code.checks)
    data = QuantumRegister(code.num_data, "data")
    anc = QuantumRegister(n_checks, "anc")
    r1 = ClassicalRegister(n_checks, "round1")
    r2 = ClassicalRegister(n_checks, "round2")
    qc = QuantumCircuit(data, anc, r1, r2)

    def measure_all_checks(creg: ClassicalRegister) -> None:
        for chk in code.checks:
            a = anc[chk.id]
            if chk.kind == "Z":
                for qb in chk.qubits:
                    qc.cx(data[qb], a)
            else:  # X-check
                qc.h(a)
                for qb in chk.qubits:
                    qc.cx(a, data[qb])
                qc.h(a)
            qc.measure(a, creg[chk.id])
            qc.reset(a)

    measure_all_checks(r1)
    qc.barrier(label="noise")
    for qb, label in enumerate(err.labels()):
        if label == "X":
            qc.x(data[qb])
        elif label == "Z":
            qc.z(data[qb])
        elif label == "Y":
            qc.y(data[qb])
    qc.barrier()
    measure_all_checks(r2)
    return qc


def _simulator(measurement_error: float, n_checks: int, num_qubits: int) -> AerSimulator:
    if measurement_error <= 0:
        return AerSimulator(method="stabilizer")
    nm = NoiseModel()
    pe = measurement_error
    ro = ReadoutError([[1 - pe, pe], [pe, 1 - pe]])
    # readout error on ancillas only (they are the qubits we measure)
    for a in range(num_qubits - n_checks, num_qubits):
        nm.add_readout_error(ro, [a])
    return AerSimulator(method="stabilizer", noise_model=nm)


def measure_syndrome_qiskit(
    code: SurfaceCode,
    err: PauliError,
    measurement_error: float = 0.0,
    seed: int | None = None,
) -> np.ndarray:
    """Run the circuit once and return the syndrome (one 0/1 per check id).

    Readout noise (if any) is applied to both rounds; with measurement_error=0
    the result always equals ``syndrome_numpy``.
    """
    qc = build_syndrome_circuit(code, err)
    sim = _simulator(measurement_error, len(code.checks), qc.num_qubits)
    result = sim.run(qc, shots=1, memory=True, seed_simulator=seed).result()
    # memory string: "round2 round1", each register written with bit 0 on the right
    r2_str, r1_str = result.get_memory()[0].split()
    r1 = np.array([int(b) for b in reversed(r1_str)], dtype=np.uint8)
    r2 = np.array([int(b) for b in reversed(r2_str)], dtype=np.uint8)
    return r1 ^ r2
