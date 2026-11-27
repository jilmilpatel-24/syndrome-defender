---
title: Syndrome Defender
emoji: 🛡️
colorFrom: blue
colorTo: yellow
sdk: docker
app_port: 7860
pinned: false
short_description: Play the decoder in a quantum error correction game
---

# Syndrome Defender

A game about **quantum error correction** (Qiskit Fall Fest 2026 hackathon).
Noise flips hidden qubits in a surface code; you only see which checks light up.
Find the errors and beat a real MWPM decoder.

- Play: open this Space (the game is at `/play/`)
- API docs: `/docs`
- Source: https://github.com/jilmilpatel-24/syndrome-defender

Syndromes come from a Qiskit stabilizer circuit on the Aer simulator; decoding uses PyMatching.
