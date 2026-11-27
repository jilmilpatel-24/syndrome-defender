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

```
┌──────────── Unity (C#) ────────────┐        ┌────── Python backend ─────┐
│ Qubit grid, clicks, animations     │  HTTP  │ Qiskit / Aer  → noise     │
│ Score, levels, tutorial screens    │ ◄────► │ Qiskit circuit→ syndromes │
│ UnityWebRequest → localhost:8000   │  JSON  │ PyMatching    → decoder   │
└────────────────────────────────────┘        └───────────────────────────┘
```

## Repository layout

| Folder | What's inside |
|---|---|
| `backend/` | Python FastAPI server: surface-code logic, noise, decoder, tests |
| `SyndromeDefender/` | Unity 6 project (the game) |
| `docs/` | Notes, design, presentation material |

## Quick start

### 1. Backend (Python 3.10+)
```bash
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn syndrome_defender.server:app --reload --port 8000
```
Check it at http://localhost:8000/docs

### 2. Game (Unity 6000.x)
Open `SyndromeDefender/` in Unity Hub (**Add → Add project from disk**), open the main scene and press **Play**.
The backend must be running.

## Play in the browser / deploy for free
The backend can also serve a **WebGL** build of the game at `/play/`:
1. Unity menu **Syndrome Defender → Build WebGL** (writes `backend/webgl/`, git-ignored).
2. Start the backend and open http://localhost:8000. It redirects to the game.

To put it online for free on a **Hugging Face Space** (Docker, 2 CPUs, 16 GB RAM):
```bash
backend/.venv/bin/hf auth login                     # once, with a WRITE token
deploy/deploy_space.sh <hf-username>/syndrome-defender
```
The Space builds for a few minutes, then the game is live at `https://<hf-username>-syndrome-defender.hf.space/`.

## Team workflow
1. `git pull` before you start.
2. Work on a branch: `git checkout -b your-name/feature`.
3. Commit, push, open a Pull Request.
4. **Unity:** avoid two people editing the same scene at the same time; split work into prefabs/scripts.

## Hackathon
- Window: Nov 27 – Nov 29, 2026, 17:00 CET
- Prompt: https://github.com/quantumgrad/Qiskit-Fall-Fest-2026/tree/main/QFF26-hackathon-prompts

## License
MIT
