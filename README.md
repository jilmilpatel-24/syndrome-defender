# Syndrome Defender

A game about **quantum error correction** built for the **Qiskit Fall Fest 2026 hackathon**
(Advanced track: *Gamifying Error Detection, Mitigation and Correction*, Error Correction sub-track).

You protect a logical qubit stored in a **surface code**. Noise flips hidden qubits every round; you only
see which **stabilizer checks** light up (the *syndrome*). Pick the qubits to correct, then see if the logical
qubit survived. A real **Minimum-Weight Perfect Matching (MWPM)** decoder plays the same round. Can you beat it?
Pick a *basic* rival, or a *smart* Y-aware one that links both kinds of alarm, and earn **Y Hunter** bonuses for
spotting Y errors (a bit-flip and a phase-flip on the same qubit).

The last level shows the **threshold**: bigger codes only help when the physical error rate is low enough.

| Menu | Round result |
|---|---|
| ![Menu](docs/screenshots/1_menu.png) | ![Result](docs/screenshots/4_result.png) |
| **Distance-5 board** | **Threshold Lab** |
| ![Distance 5](docs/screenshots/5_distance5.png) | ![Threshold](docs/screenshots/6_threshold.png) |
| **Basic vs Smart decoder** | |
| ![Basic vs smart](docs/screenshots/7_basic_vs_smart.png) | |

## How it works

The game is **pure Python**: [NiceGUI](https://nicegui.io) draws it as a web page, and it calls the
physics code directly.

```
┌──────── Python game (NiceGUI) ────────┐      ┌──────── Python physics ────────┐
│ play/app.py   menu, rounds, scoring,  │ ───► │ game.py         levels, judge  │
│               Threshold Lab charts    │      │ noise.py        Qiskit + Aer   │
│ play/board.py draws the surface code  │      │ decoder.py      PyMatching     │
└───────────────────────────────────────┘      │ surface_code.py grid, checks   │
                                               └────────────────────────────────┘
```

## Quick start (Python 3.10+)
```bash
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m syndrome_defender.play
```
Your browser opens **http://localhost:8080**. That's the game. Stop it with Ctrl + C.

Options: `--port 8090`, `--no-browser`, `--host 0.0.0.0` (lets teammates on the same Wi-Fi open it via your IP).

Run the tests with `pytest` (inside `backend/`).

## Repository layout

| Folder | What's inside |
|---|---|
| `backend/syndrome_defender/play/` | **The game** (Python / NiceGUI): `app.py` screens and rules, `board.py` drawing |
| `backend/syndrome_defender/` | Physics: surface code, Qiskit syndrome circuit, decoders, levels; plus a FastAPI server |
| `backend/tests/` | 38 automated tests |
| `SyndromeDefender/` | Older Unity 6 version of the game (optional, talks to the FastAPI server) |
| `docs/` | Notes, screenshots, presentation material |

## Optional: the Unity version
The original Unity front end still works. Start the API server, then open `SyndromeDefender/` in Unity 6000.6 and press **Play**:
```bash
cd backend && source .venv/bin/activate && uvicorn syndrome_defender.server:app --port 8000
```
Unity can also build a WebGL copy (**Syndrome Defender → Build WebGL**) that the API server shows at http://localhost:8000/play/.

## Team workflow
1. `git pull` before you start.
2. Work on a branch: `git checkout -b your-name/feature`.
3. Commit, push, open a Pull Request.
4. Game look and text live in `play/app.py` and `play/board.py`; levels live in `game.py`.

## Hackathon

- Window: Nov 27 – Nov 29, 2026, 17:00 CET

- Prompt: https://github.com/quantumgrad/Qiskit-Fall-Fest-2026/tree/main/QFF26-hackathon-prompts

## License
MIT
