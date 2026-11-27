# Backend (Python)

The quantum part of Syndrome Defender. Unity talks to it over HTTP.

| File | Job |
|---|---|
| `syndrome_defender/surface_code.py` | Rotated surface code: qubit grid, X/Z checks, logical operators |
| `syndrome_defender/noise.py` | Samples errors; **Qiskit + Aer** circuit measures the syndrome |
| `syndrome_defender/decoder.py` | **PyMatching** MWPM decoders: *basic* and *smart* (Y-aware), the player's rivals |
| `syndrome_defender/game.py` | Levels, rounds, judging player vs. decoder, threshold statistics |
| `syndrome_defender/server.py` | FastAPI endpoints |
| `tests/` | `pytest` checks of the physics and the API |

## Run
```bash
cd backend
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest                      # all tests should pass
uvicorn syndrome_defender.server:app --reload --port 8000
```
Interactive docs: http://localhost:8000/docs

## API (what Unity calls)

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/health` | | `{"status":"ok"}` |
| GET | `/levels` | | list of levels (name, distance, noise, lesson text) |
| GET | `/layout/{d}` | | data qubits `{id,x,y}`, checks `{id,kind,x,y,qubits}` |
| POST | `/round` | `{"level": 1}` or `{"distance":3,"p":0.05,"mode":"bitflip"}` | `round_id`, `lit_checks`, `layout` |
| POST | `/round/{id}/submit` | `{"x_flips":[4], "z_flips":[], "opponent":"smart"}` | player result, decoder result, `verdict`, the true error, Y Hunter counts (`y_total`, `y_caught`) |
| POST | `/threshold` | `{"distances":[3,5,7], "shots":5000, "mode":"depolarizing", "decoders":["basic","smart"]}` | logical error rate vs. physical error rate, per decoder (cached; the Unity presets are pre-computed at startup) |

**Modes:** `bitflip` (X errors, seen by Z-checks), `phaseflip` (Z errors, seen by X-checks),
`depolarizing` (X, Y or Z).

**Outcomes:** `saved`, `checks_still_lit` (your fix doesn't explain the syndrome),
`logical_error` (checks cleared, but the stored data got flipped).

**Verdicts:** `player_beat_decoder`, `decoder_won`, `both_saved`, `both_failed`.

### Coordinates
Data qubit `id = row * d + col`, drawn at `(x=col, y=row)`.
Checks sit between qubits at half-integer positions (e.g. `x=0.5, y=-0.5`).
Logical X = a full column, logical Z = a full row.

## Physics notes (for the presentation)
- The syndrome only tells you **where error chains end**, never the exact qubits.
- Two different corrections can both be right: they differ by a stabilizer, which does nothing to the data.
- MWPM pairs up lit checks with the shortest total chain length, which is the most likely explanation when errors are rare.
- Threshold (bit-flip noise, perfect measurements, MWPM) ≈ **10%**: below it, bigger codes protect better; above it, they're worse.

Measured with `POST /threshold`, 20,000 shots:

| p | 0.02 | 0.04 | 0.06 | 0.08 | 0.10 | 0.12 | 0.14 | 0.16 |
|---|---|---|---|---|---|---|---|---|
| d=3 | 0.007 | 0.024 | 0.052 | 0.082 | 0.122 | 0.155 | 0.195 | 0.234 |
| d=5 | 0.002 | 0.014 | 0.038 | 0.075 | 0.121 | 0.175 | 0.230 | 0.280 |
| d=7 | 0.001 | 0.007 | 0.031 | 0.074 | 0.130 | 0.192 | 0.260 | 0.321 |

## Smart (Y-aware) decoder
The basic decoder solves the amber (Z-check) and blue (X-check) puzzles separately, so it never notices that
one **Y** error explains an alarm of each colour. The smart decoder solves both, then re-solves each puzzle with
the qubits flagged by the other one made cheap (a Y is likely there). This is a simple form of *correlated decoding*.

Depolarizing noise, 5,000 rounds per point, same errors for both decoders (the in-game chart uses 3,000):

| d | p = 0.08 basic | smart | p = 0.10 basic | smart |
|---|---|---|---|---|
| 3 | 0.082 | 0.077 | 0.120 | 0.115 |
| 5 | 0.058 | 0.049 | 0.098 | 0.080 |
| 7 | 0.038 | 0.029 | 0.078 | 0.059 |

The gain grows with code size (25% fewer failures at d = 7, p = 10%).
