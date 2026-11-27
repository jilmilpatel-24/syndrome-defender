# Syndrome Defender

A game about **quantum error correction** built for the **Qiskit Fall Fest 2026 hackathon**
(Advanced track: *Gamifying Error Detection, Mitigation and Correction*, Error Correction sub-track).

You protect a logical qubit stored in a **surface code**. Noise flips hidden qubits every round; you only
see which **stabilizer checks** light up (the *syndrome*). Pick the qubits to correct, then see if the logical
qubit survived. A real **Minimum-Weight Perfect Matching (MWPM)** decoder plays the same round. Can you beat it?

The last level shows the **threshold**: bigger codes only help when the physical error rate is low enough.

## How it works

```
┌──────────── Unity (C#) ────────────┐        ┌────── Python backend ─────┐
│ Qubit grid, clicks, animations     │  HTTP  │ Qiskit / Aer  → noise     │
│ Score, levels, tutorial screens    │ ◄────► │ Stim          → syndromes │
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
