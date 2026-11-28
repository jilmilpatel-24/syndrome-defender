"""Adversary mode: circuit-level fault propagation, hook errors, decoders, the AI attacker, the leaderboard."""
import random

import numpy as np
import pytest

from syndrome_defender import adversary as adv
from syndrome_defender import circuit_noise as cn


def _random_attack(mem, rng, n):
    locs = mem.all_locations()
    out = []
    for _ in range(n):
        k = rng.choice(locs)
        out.append((k, "X" if k[0] == "meas" else rng.choice(cn.PAULIS)))
    return out


@pytest.mark.parametrize("schedule", cn.SCHEDULES)
def test_numpy_propagation_matches_qiskit_pauli_evolve_and_aer(schedule):
    mem = cn.memory(3, schedule)
    rng = random.Random(7)
    for trial in range(8):
        faults = _random_attack(mem, rng, rng.randint(1, 3))
        e = cn.propagate(mem, [faults])
        meas, final = cn.propagate_qiskit(mem, faults)
        assert (e.meas[0] == meas).all() and (e.final[0] == final).all()
        zd, xd, obs = cn.replay_on_aer(mem, faults, seed=trial)
        assert (e.zdet[0] == zd).all() and (e.xdet[0] == xd).all() and e.obs[0] == obs


def test_no_faults_no_alarms_even_on_aer():
    mem = cn.memory(3, "N")
    zd, xd, obs = cn.replay_on_aer(mem, [])
    assert zd.sum() == 0 and xd.sum() == 0 and obs == 0


def test_a_full_column_of_x_errors_is_a_silent_logical_error():
    mem = cn.memory(5, "Z")
    e = cn.propagate(mem, [[(("data", 3, r * 5 + 2), "X") for r in range(5)]])
    assert e.zdet.sum() == 0 and e.obs[0] == 1


def test_hook_shape_depends_on_cnot_order():
    """After 2 CNOTs, an X fault on an X-check ancilla copies onto a vertical pair (N) or a horizontal pair (Z)."""
    for schedule, same in (("N", "col"), ("Z", "row")):
        mem = cn.memory(5, schedule)
        bulk_x = next(c for c in mem.code.checks if c.kind == "X" and len(c.qubits) == 4)
        a, b = mem.hook_footprint(("cnot", 1, bulk_x.id, 2), "X")
        d = mem.distance
        assert (a % d == b % d) if same == "col" else (a // d == b // d)


@pytest.mark.parametrize("d, schedule, expected", [(3, "N", 2), (3, "Z", 3), (5, "N", 3), (5, "Z", 5)])
def test_effective_distance(d, schedule, expected):
    """N order halves (roughly) the distance: hooks run along the logical operator."""
    assert adv.effective_distance(d, schedule) == expected


@pytest.mark.parametrize("d", [3, 5])
@pytest.mark.parametrize("decoder", adv.DECODERS)
def test_every_decoder_survives_any_single_fault_on_a_safe_circuit(d, decoder):
    m = adv.model(d, "Z")
    assert not any(adv.judge(d, "Z", decoder, [f])["noise_wins"] for f in m.faults)


def test_one_hook_breaks_an_exposed_distance_3_code():
    m = adv.model(3, "N")
    winners = [f for f in m.faults if adv.judge(3, "N", "mwpm", [f])["noise_wins"]]
    assert winners and all(k[0] == "cnot" for k, _ in winners)


def test_ai_noise_breaks_exposed_d5_within_budget_but_not_safe_d5():
    a = adv.ai_attack(5, "N", "mwpm", tries=10)
    assert a is not None and a["n_faults"] == 2 and a["cost"] <= adv.budget(5)
    assert adv.judge(5, "N", "mwpm", a["faults"])["noise_wins"]
    b = adv.ai_attack(5, "Z", "mwpm", tries=10)
    assert b is None or b["cost"] > adv.budget(5)


def test_exposed_order_loses_more_often_at_random():
    assert adv.logical_error_rate(5, "N", 0.006, shots=3000) > adv.logical_error_rate(5, "Z", 0.006, shots=3000)


def test_union_find_fixes_isolated_faults():
    m = adv.model(5, "Z")
    zd, xd, obs = adv.effect_of(5, "Z", [(("data", 2, 6), "X")])
    pred, used = adv.union_find_decode(5, "Z", zd)
    assert pred == obs and used


def test_leaderboard_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(adv, "LEADERBOARD", str(tmp_path / "lb.json"))
    faults = [(("cnot", 1, 5, 2), "X")]
    adv.add_to_leaderboard("ada", 3, "N", "mwpm", faults, 10.6)
    adv.add_to_leaderboard("bob", 3, "N", "mwpm", faults + [(("data", 1, 0), "X")], 20.6)
    top = adv.top_attacks(3, "N", "mwpm")
    assert [e["name"] for e in top] == ["ada", "bob"]
    assert adv.fewest_faults_table()[(3, "N", "mwpm")] == 1


# --------------------------------------------------------------------------
# RL Noise (REINFORCE attacker)
# --------------------------------------------------------------------------
from syndrome_defender import rl_noise as rl  # noqa: E402


def test_rl_learns_the_hook_on_d3_n_order():
    agent = rl.NoiseAgent(3, "N", "mwpm", seed=0)
    log = agent.train(2000)
    assert log.win_rate[0] < 0.2 and log.win_rate[-1] > 0.8  # random noise -> reliable attacker
    a = agent.greedy_attack()
    assert a is not None and a["n_faults"] == 1 and a["faults"][0][0][0] == "cnot"
    assert adv.judge(3, "N", "mwpm", a["faults"])["noise_wins"]


def test_rl_breaks_d5_n_order_with_two_faults():
    r = rl.train_rl_noise(5, "N", "mwpm", episodes=4000)
    a = r["attack"]
    assert a is not None and a["n_faults"] == 2 and a["cost"] <= adv.budget(5)
    assert adv.judge(5, "N", "mwpm", a["faults"])["noise_wins"]


def test_rl_cannot_break_z_order():
    r = rl.train_rl_noise(3, "Z", "mwpm", episodes=1000)
    assert r["attack"] is None and max(r["win_rate"]) == 0


def test_rl_training_continues_a_log():
    agent = rl.NoiseAgent(3, "N", "uf", seed=1)
    log = agent.train(512)
    agent.train(512, log=log)
    assert log.episodes[-1] == 1024
