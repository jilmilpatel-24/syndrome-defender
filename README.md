# Syndrome Defender

A game about **quantum error correction** built for the **Qiskit Fall Fest 2026 hackathon**
(Advanced track: *Gamifying Error Detection, Mitigation and Correction*, Error Correction sub-track).

You protect a logical qubit stored in a **surface code**. Noise flips hidden qubits every round; you only
see which **stabilizer checks** light up (the *syndrome*). Pick the qubits to correct, then see if the logical
qubit survived. A real **Minimum-Weight Perfect Matching (MWPM)** decoder plays the same round. Can you beat it?
Pick a *basic* rival, or a *smart* Y-aware one that links both kinds of alarm, and earn **Y Hunter** bonuses for
spotting Y errors (a bit-flip and a phase-flip on the same qubit).

The last level shows the **threshold**: bigger codes only help when the physical error rate is low enough.

| Menu | Full Storm: spot the Y error |
|---|---|
| ![Menu](docs/screenshots/1_menu.png) | ![Y Hunter](docs/screenshots/2_y_hunter.png) |
| **Round result** | **Distance-5 board** |
| ![Result](docs/screenshots/4_result.png) | ![Distance 5](docs/screenshots/5_distance5.png) |
| **Threshold Lab** | **Basic vs Smart decoder** |
| ![Threshold](docs/screenshots/6_threshold.png) | ![Basic vs smart](docs/screenshots/7_basic_vs_smart.png) |
| **Adversary: a 2-fault hook attack** | **Hook: N-order vs Z-order** |
| ![Adversary](docs/screenshots/9_adversary.png) | ![Hook](docs/screenshots/8_hook.png) |
| **RL Noise learning an attack** | **Arms race: AI Architect vs RL Noise** |
| ![RL Noise](docs/screenshots/10_rl_noise.png) | ![Arms race](docs/screenshots/11_arms_race.png) |
| **You patch it** | **Decoder attack heatmap** |
| ![Patch](docs/screenshots/12_patch.png) | ![Heatmap](docs/screenshots/13_heatmap.png) |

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

## Adversary mode: play as the noise
In **Adversary** you attack: drop faults into the syndrome-measurement
circuit (data errors, mid-CNOT faults, measurement flips, idle errors) and flip the logical qubit as cheaply as
possible. Each fault costs −log₂ p bits, and the budget is just under what a well-built code needs.

The **Architect** picks the board (d = 3 / 5), the CNOT order of the X-checks and the decoder (MWPM,
Union-Find, correlated MWPM). With **N-order** a single fault on a check's helper qubit is copied onto two data
qubits *along* the logical column (a **hook error**), so the effective distance drops (d = 5: 5 → 3,
d = 3: 3 → 2) and Noise wins with 2 faults instead of 3. **Z-order** turns the hook sideways and the code holds.
The Threshold Lab's *Hook: N vs Z* chart shows the same effect statistically.

Every attack is propagated through the circuit three ways (numpy, Qiskit `Pauli.evolve`, an Aer stabilizer
replay), and the game checks they agree.

### RL Noise: an attacker that learns by playing
**Train RL Noise** starts a reinforcement-learning agent from random noise and lets it attack the Architect's
circuit for 6,000 episodes, with a live learning curve. It knows nothing about detector graphs: it sees only
the alarms its faults have lit, picks the next fault, and is rewarded when the decoder is fooled (more for
fewer bits). The policy is a linear softmax, `softmax(θ + W·alarms)`, trained with REINFORCE (baseline,
entropy bonus, Adam) in pure numpy.

Because the decoder is a black box to the agent, it finds each decoder's *own* weak spots. Against
Union-Find on d = 5 N-order it learns a 2-data-fault attack (20.0 bits) that is cheaper than the
shortest-path AI Noise (20.6 bits) and that MWPM and correlated MWPM both survive. On Z-order it never wins:
the circuit holds.

| Setup (d = 5, N-order) | Random noise wins | After training |
|---|---|---|
| MWPM | ~0.4% | ~100%, 2 faults |
| Union-Find | ~1% | ~100%, 2 faults (20.0 bits, UF-only) |
| Correlated MWPM | ~0.1% | ~100%, 2 faults |

### Arms race: AI Architect vs RL Noise
**Arms race** (in the Architect card) lets every X-check pick its own CNOT order, N or Z, and plays the two AIs
against each other. The circuit starts all N-order. Each round, RL Noise (warm-started from the last round)
re-learns an attack on the current circuit. Then the AI Architect re-wires the one check that stops the most
attacks Noise has *ever* found (fictitious play), breaking ties by effective distance. Nobody tells the
Architect about hooks.

Before the race declares the circuit safe, it retries with a fresh RL agent and then checks with the exact
shortest-path search.

What it finds:
- **MWPM and Union-Find, d = 5:** in about 9 rounds (about 25 s) every interior check ends up in Z-order and
  the effective distance climbs from 3 to 5. The race **rediscovers the Z-order rule from play alone**.
- **Correlated MWPM (first version):** RL Noise found a 2-fault attack (a Y fault mid-CNOT on a Z-check plus
  a Z fault on an X-check, 21.2 bits) that beat it under *every* CNOT order. The race correctly reported a
  decoder weakness, not a circuit one. That led to the bug fix below.

**Play against this circuit** loads the Architect's final wiring into the game.

**You patch it** puts *you* in the Architect's seat. RL Noise attacks, its faults show up on a check map (hooked
check in red, hit qubits marked), and you re-wire one check per round. Feedback after each patch tells you
whether it stopped the attack and why. You win when neither RL Noise nor the shortest-path scout can break
the circuit, and you're graded on wasted patches. A perfect d = 5 run takes 8 patches, which is how the
player discovers the Z-order rule for themselves.

### RL found a bug in our decoder, and we fixed it
The first correlated decoder (kept as `correlated_v1`) solved the X-check graph first, then made **every**
Z-edge linked to the X-edges it used nearly free. RL Noise learned to exploit this: the X-halves of its faults
misled the X-matching into picking boundary edges, and the Z-matching then got a free path that flipped the
logical qubit. This worked even on Z-order, where the circuit itself is safe.

We fixed it in two rounds, re-running RL Noise after each:
1. A linked Z-edge only gets cheaper if it touches a lit Z-alarm, so the two halves of the Y fault must agree
   with what was measured. RL Noise then found a second attack (Y mid-CNOT plus an idle Y, 22.3 bits).
2. A linked edge gets **half price**, not nearly free: the X-matching is evidence for a Y fault, not proof.
   Six fresh RL Noise runs (8,000 attacks each) on Z-order now find nothing, and the exact search needs 30 bits
   against a 25-bit budget.

The fix also made the decoder more accurate on ordinary random noise. At d = 5, Z-order, 20,000 shots, logical
errors drop from 0.12% to 0.07% at p = 0.4%, and from 0.94% to 0.51% at p = 0.8%. Plain MWPM gets 0.10% and
0.74% at the same points.

### Decoder attacks: a vulnerability heatmap
Threshold Lab → **Decoder attacks**. RL Noise is trained against each decoder (d = 5, N-order), every distinct
winning attack is kept, and each one is replayed against every decoder:

| Learned against ↓ / replayed against → | MWPM | Union-Find | Correlated | Correlated v1 |
|---|---|---|---|---|
| **MWPM** | 100% | 74% | 49% | 40% |
| **Union-Find** | 31% | 100% | 15% | 12% |
| **Correlated (fixed)** | 94% | 76% | 100% | 82% |
| **Correlated v1** | 80% | 52% | 80% | 100% |

Union-Find's weaknesses are mostly its own: 50 of its 72 attacks beat no other decoder, a *decoding* problem.
Almost every attack on the fixed correlated decoder also beats the others: what's left is the shared N-order
hook, a *circuit* problem.

## Repository layout

| Folder | What's inside |
|---|---|
| `backend/syndrome_defender/play/` | **The game** (Python / NiceGUI): `app.py` screens and rules, `board.py` drawing |
| `backend/syndrome_defender/` | Physics: surface code, Qiskit syndrome circuit, decoders, levels; plus a FastAPI server |
| `backend/syndrome_defender/circuit_noise.py`, `adversary.py` | Adversary mode: circuit-level memory experiment, fault propagation (numpy, Qiskit `Pauli.evolve`, Aer replay), MWPM / Union-Find / correlated decoders, AI attacker, leaderboard |
| `backend/syndrome_defender/rl_noise.py` | RL Noise: a REINFORCE agent that learns attacks by playing against a decoder |
| `backend/syndrome_defender/arms_race.py` | Arms race: an AI Architect re-wires CNOT orders per check while RL Noise re-learns attacks |
| `backend/syndrome_defender/transfer.py` | Decoder vulnerability heatmap: RL attacks learned on one decoder, replayed on the others |
| `backend/tests/` | 69 automated tests |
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
