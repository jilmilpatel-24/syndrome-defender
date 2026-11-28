"""Tests for the gameplay additions: Close Call rounds, hints, scoring, and the 'right call' flag."""
import numpy as np
import pytest

from syndrome_defender import decoder, game
from syndrome_defender.surface_code import build


def test_close_call_level_exists():
    lv = game.level(8)
    assert lv["close_call"] and lv["distance"] == 3 and lv["mode"] == "bitflip"


@pytest.mark.parametrize("seed", range(20))
def test_close_call_rounds_have_two_stories_one_flip_apart(seed):
    rnd = game.new_round(3, 0.10, "bitflip", close_call=True, seed=seed, backend="numpy")
    short, long_ = rnd.params["stories"]
    assert long_["flips"] - short["flips"] == 1
    assert short["is_true"] != long_["is_true"]  # exactly one story saves the qubit
    code = rnd.code
    for st in (short, long_):  # both stories explain exactly the alarms the player sees
        v = np.zeros(code.num_data, dtype=np.uint8)
        v[st["qubits"]] = 1
        assert np.array_equal((code.hz @ v) % 2, (code.hz @ rnd.error.x) % 2)


def test_shorter_story_is_usually_true():
    wins = sum(game.new_round(3, 0.10, "bitflip", close_call=True, seed=s, backend="numpy")
               .params["stories"][0]["is_true"] for s in range(300))
    assert 0.65 < wins / 300 < 0.95  # a real decision: usually, not always


def test_close_call_needs_bitflip():
    with pytest.raises(ValueError):
        game.new_round(3, 0.10, "depolarizing", close_call=True, backend="numpy")


def test_hint_matches_the_decoder_fix():
    rnd = game.new_round(3, 0.05, "bitflip", seed=3, backend="numpy")
    h = game.hint(rnd.id)
    assert h["lit"] == int(rnd.observed_syndrome.sum())
    q = h["one_fix"]["qubit"]
    assert q in h["near_alarms"]  # the suggested qubit touches a lit check
    res = game.submit(rnd.id, [q] if h["fewest_fixes"] == 1 else [], [])
    if h["fewest_fixes"] == 1:
        assert res["player"]["outcome"] != "checks_still_lit"


def test_good_call_flag_follows_the_decoder_story():
    code = build(3)
    for seed in range(30):
        rnd = game.new_round(3, 0.12, "bitflip", seed=seed, backend="numpy")
        dx, _ = decoder.decode(code, rnd.observed_syndrome)
        same = game.submit(rnd.id, [int(i) for i in np.flatnonzero(dx)], [])
        assert same["good_call"]
        flipped = dx ^ code.logical_x  # same alarms, opposite story
        other = game.submit(rnd.id, [int(i) for i in np.flatnonzero(flipped)], [])
        assert not other["good_call"]
        assert same["player"]["success"] != other["player"]["success"]


def test_points_breakdown():
    p = game.round_points(saved=True, beat=True, y_caught=1, seconds=5.0, streak=3, hints=0)
    assert dict(p["parts"]) == {"Qubit saved": 100, "Beat the decoder": 50, "Y Hunter": 25,
                                "Fast (under 8 s)": 30, "Streak ×3": 20}
    assert p["total"] == 225
    assert game.round_points(True, False, seconds=12.0)["total"] == 115
    assert game.round_points(True, False, seconds=40.0)["total"] == 100
    assert game.round_points(True, False, streak=9)["total"] == 100 + game.STREAK_MAX


def test_points_hints_never_go_negative_and_unlucky_call_scores():
    assert game.round_points(False, False, hints=3)["total"] == 0
    assert game.round_points(True, False, hints=2)["total"] == 50
    assert game.round_points(False, False, good_call=True)["total"] == 25
    assert game.round_points(True, False, good_call=True)["total"] == 100  # no consolation on a win


# ---------------------------------------------------------------- Timed mode
def test_every_level_has_a_five_letter_word_and_a_short_clock():
    assert {lv["id"] for lv in game.LEVELS} == set(range(1, 9))
    for lv in game.LEVELS:
        assert len(lv["word"]) == 5 and lv["word"].isalpha() and lv["word"].isupper()
        assert 4 <= lv["time_limit"] <= 7
        hard = lv["distance"] == 5 or lv["mode"] == "depolarizing" or lv.get("close_call")
        if hard:  # 25 qubits to scan, Y needs 3 clicks, or two stories to compare
            assert lv["time_limit"] == 7
        else:
            assert lv["time_limit"] in (4, 5)


def test_timed_points_pay_for_seconds_left_instead_of_speed_bonus():
    p = game.round_points(True, False, time_left=2.9, streak=1)
    assert dict(p["parts"]) == {"Qubit saved": 100, "Time left 2 s": 20}
    assert game.round_points(True, False, time_left=0.4)["total"] == 100


def test_running_out_of_time_costs_points():
    p = game.round_points(False, False, time_left=0.0, timed_out=True)
    assert p["total"] == -game.TIMEOUT_PENALTY
    # a save that happens to land on the buzzer is still a save, no penalty
    assert game.round_points(True, False, time_left=0.0, timed_out=True)["total"] == 100


# ---------------------------------------------------------------- Lying sensors (Level 7)
def test_decoder_and_hints_ignore_alarms_the_noise_cannot_make():
    lv = game.level(7)
    found = 0
    for seed in range(300):
        rnd = game.new_round(lv["distance"], lv["p"], lv["mode"], lv["measurement_error"], seed=seed,
                             backend="numpy")
        code = rnd.code
        blue_lie = any(rnd.observed_syndrome[i] for i in code.x_check_ids)  # X-only noise can't light blue
        if not blue_lie:
            continue
        found += 1
        h = game.hint(rnd.id)
        assert h["one_fix"] is None or h["one_fix"]["letter"] == "X"
        res = game.submit(rnd.id, [], [])
        assert res["decoder"]["z_flips"] == []  # never 'fixes' a fake blue alarm with a Z
    assert found > 0
