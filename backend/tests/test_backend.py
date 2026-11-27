import numpy as np
import pytest
from fastapi.testclient import TestClient

from syndrome_defender import decoder, game, noise
from syndrome_defender.server import app
from syndrome_defender.surface_code import build

DISTANCES = [3, 5, 7]


@pytest.mark.parametrize("d", DISTANCES)
def test_layout_counts(d):
    code = build(d)
    assert code.num_data == d * d
    assert len(code.checks) == d * d - 1
    assert len(code.x_check_ids) == len(code.z_check_ids) == (d * d - 1) // 2


@pytest.mark.parametrize("d", DISTANCES)
def test_stabilizers_commute(d):
    code = build(d)
    # every X-check overlaps every Z-check on an even number of qubits
    assert not ((code.hx @ code.hz.T) % 2).any()


@pytest.mark.parametrize("d", DISTANCES)
def test_logicals_are_valid(d):
    code = build(d)
    # logical X (column) is invisible to Z-checks, logical Z (row) is invisible to X-checks
    assert not ((code.hz @ code.logical_x) % 2).any()
    assert not ((code.hx @ code.logical_z) % 2).any()
    # and they anticommute with each other
    assert (code.logical_x @ code.logical_z) % 2 == 1


def test_column_of_x_errors_is_a_silent_logical_error():
    code = build(3)
    x = code.logical_x.copy()
    z = np.zeros_like(x)
    assert code.lit_checks(x, z) == []
    assert code.logical_flips(x, z)["x_logical_flip"]


@pytest.mark.parametrize("d", DISTANCES)
def test_single_error_lights_neighbouring_checks(d):
    code = build(d)
    centre = code.qubit_index(d // 2, d // 2)
    x = np.zeros(code.num_data, dtype=np.uint8)
    x[centre] = 1
    lit = code.lit_checks(x, np.zeros_like(x))
    assert len(lit) == 2
    assert all(code.checks[c].kind == "Z" and centre in code.checks[c].qubits for c in lit)


@pytest.mark.parametrize("mode", noise.NOISE_MODES)
@pytest.mark.parametrize("d", [3, 5])
def test_qiskit_syndrome_matches_numpy(d, mode):
    code = build(d)
    rng = np.random.default_rng(123)
    for _ in range(5):
        err = noise.sample_error(code, 0.2, mode, rng)
        q = noise.measure_syndrome_qiskit(code, err, seed=1)
        assert np.array_equal(q, noise.syndrome_numpy(code, err))


@pytest.mark.parametrize("d", DISTANCES)
def test_decoder_fixes_every_single_error(d):
    code = build(d)
    for qb in range(code.num_data):
        for kind in ("x", "z"):
            x = np.zeros(code.num_data, dtype=np.uint8)
            z = np.zeros(code.num_data, dtype=np.uint8)
            (x if kind == "x" else z)[qb] = 1
            cx, cz = decoder.decode(code, code.syndrome(x, z))
            flips = code.logical_flips(x ^ cx, z ^ cz)
            assert code.lit_checks(x ^ cx, z ^ cz) == []
            assert not flips["x_logical_flip"] and not flips["z_logical_flip"]


def test_threshold_bigger_code_helps_below_and_hurts_above():
    res = game.threshold([3, 7], [0.03, 0.20], "bitflip", shots=4000)
    d3, d7 = (c["logical_error_rate"] for c in res["curves"])
    assert d7[0] < d3[0]  # low noise: bigger code is better
    assert d7[1] > d3[1]  # high noise (above ~10% threshold): bigger code is worse


# ---------------- API ----------------
client = TestClient(app)


def test_api_round_flow_player_copies_true_error():
    r = client.post("/round", json={"level": 1, "seed": 42})
    assert r.status_code == 200
    body = r.json()
    assert body["params"]["distance"] == 3
    assert body["backend"] == "qiskit"
    assert len(body["layout"]["checks"]) == 8

    rnd = game.get_round(body["round_id"])
    x_true = [int(i) for i in np.flatnonzero(rnd.error.x)]
    res = client.post(f"/round/{body['round_id']}/submit", json={"x_flips": x_true}).json()
    assert res["player"]["outcome"] == "saved"
    assert res["true_error"]["x"] == x_true


def test_api_doing_nothing_leaves_checks_lit():
    body = client.post("/round", json={"distance": 3, "p": 0.1, "seed": 3}).json()
    res = client.post(f"/round/{body['round_id']}/submit", json={}).json()
    assert res["player"]["outcome"] == "checks_still_lit"


def test_api_other_endpoints():
    assert client.get("/health").json() == {"status": "ok"}
    root = client.get("/", follow_redirects=False)
    assert root.status_code in (302, 307) and root.headers["location"] in ("/docs", "/play/")
    assert len(client.get("/levels").json()["levels"]) >= 5
    assert client.get("/layout/5").json()["num_data"] == 25
    assert client.get("/layout/4").status_code == 400
    assert client.post("/round/nope/submit", json={}).status_code == 404
    # level 0 = custom settings (the docs page's auto-filled body uses 0)
    assert client.post("/round", json={"level": 0, "distance": 3, "seed": 0}).status_code == 200
    assert client.post("/round", json={"level": 99}).status_code == 400
    t = client.post("/threshold", json={"distances": [3], "physical_error_rates": [0.05], "shots": 200})
    assert client.post("/threshold", json={"distances": [3, 5, 7, 9], "shots": 20000, "decoders": ["basic", "smart"]}).status_code == 400
    assert client.post("/round", json={"distance": 51}).status_code == 422
    assert t.status_code == 200


# ---------------- smart (Y-aware) decoder & Y Hunter ----------------
@pytest.mark.parametrize("d", [3, 5])
def test_smart_decoder_fixes_every_single_error(d):
    code = build(d)
    for qb in range(code.num_data):
        for x_bit, z_bit in ((1, 0), (0, 1), (1, 1)):  # X, Z and Y
            x = np.zeros(code.num_data, dtype=np.uint8)
            z = np.zeros(code.num_data, dtype=np.uint8)
            x[qb], z[qb] = x_bit, z_bit
            cx, cz = decoder.decode_smart(code, code.syndrome(x, z), 0.1, "depolarizing")
            assert code.lit_checks(x ^ cx, z ^ cz) == []
            flips = code.logical_flips(x ^ cx, z ^ cz)
            assert not flips["x_logical_flip"] and not flips["z_logical_flip"]


def test_smart_equals_basic_without_y_errors():
    code = build(5)
    rng = np.random.default_rng(0)
    for _ in range(30):
        err = noise.sample_error(code, 0.1, "bitflip", rng)
        syn = code.syndrome(err.x, err.z)
        bx, bz = decoder.decode(code, syn)
        sx, sz = decoder.decode_smart(code, syn, 0.1, "bitflip")
        assert np.array_equal(bx, sx) and np.array_equal(bz, sz)


def test_smart_decoder_beats_basic_on_depolarizing_noise():
    res = game.threshold([5], [0.08, 0.12], "depolarizing", shots=4000, decoders=["basic", "smart"])
    basic = next(c for c in res["curves"] if c["decoder"] == "basic")["logical_error_rate"]
    smart = next(c for c in res["curves"] if c["decoder"] == "smart")["logical_error_rate"]
    assert sum(smart) < sum(basic)


def test_api_y_hunter_counts_caught_y_errors():
    # find a seed whose round on level 4 (depolarizing) contains a Y error
    for seed in range(200):
        body = client.post("/round", json={"level": 4, "seed": seed, "backend": "numpy"}).json()
        rnd = game.get_round(body["round_id"])
        ys = np.flatnonzero(rnd.error.x & rnd.error.z)
        if len(ys):
            break
    else:
        pytest.skip("no Y error found")
    xs = [int(i) for i in np.flatnonzero(rnd.error.x)]
    zs = [int(i) for i in np.flatnonzero(rnd.error.z)]
    res = client.post(f"/round/{body['round_id']}/submit",
                      json={"x_flips": xs, "z_flips": zs, "opponent": "smart"}).json()
    assert res["opponent"] == "smart"
    assert res["y_total"] == len(ys) == res["y_caught"]
    assert res["player"]["outcome"] == "saved"
    assert client.post(f"/round/{body['round_id']}/submit", json={"opponent": "nope"}).status_code == 422
