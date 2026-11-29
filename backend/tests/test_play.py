"""Tests for the Python (NiceGUI) game's board drawing and click mapping."""
import pytest

from syndrome_defender.play import board
from syndrome_defender.surface_code import build


@pytest.mark.parametrize("d", [3, 5, 7])
def test_every_qubit_centre_maps_back_to_that_qubit(d):
    code = build(d)
    for q, (x, y) in enumerate(code.data_xy):
        px, py = board.px(x, y)
        assert board.qubit_at(code, px, py) == q
        assert board.qubit_at(code, px + 10, py - 10) == q  # a slightly-off click still counts


def test_click_between_qubits_hits_nothing():
    code = build(3)
    x, y = board.px(0.5, 0.5)  # middle of a check tile
    assert board.qubit_at(code, x, y) is None


@pytest.mark.parametrize("d", [3, 5])
def test_render_draws_every_check_and_qubit(d):
    code = build(d)
    svg = board.render(code, lit={0}, marks={0: "X"})
    assert svg.count("<rect") - 1 == sum(len(c.qubits) == 4 for c in code.checks)  # minus the background
    assert svg.count("<path") == sum(len(c.qubits) == 2 for c in code.checks)
    assert svg.count('class="lit"') == 1
    assert svg.count("<circle") == code.num_data


def test_render_reveal_adds_ring_and_badge():
    code = build(3)
    truth = ["I"] * 9
    truth[4] = "Y"
    svg = board.render(code, set(), {}, reveal_truth=truth, reveal_decoder={4: "Y"})
    assert svg.count("<circle") == 9 + 1 + 1  # qubits + truth ring + decoder badge


def test_render_marks_lying_sensors():
    code = build(3)
    svg = board.render(code, lit={1}, marks={}, liars={0: "fake", 1: "missed"})
    assert svg.count('class="liar"') == 2
    assert "FAKE" in svg and "MISSED" in svg
    assert 'class="liar"' not in board.render(code, lit={1}, marks={})
