"""Decoder vulnerability heatmap: do attacks learned against one decoder also beat the others?

For each decoder, RL Noise is trained against it (a few seeds) on a d = 5 circuit, and every DISTINCT winning
attack it finds along the way is kept. Each attack is then replayed against every decoder.

    matrix[i][j] = fraction of the attacks learned against decoder i that also fool decoder j

The diagonal is 100% by construction. Off-diagonal cells show whether a weakness is shared (a circuit problem,
like N-order hooks, that every decoder suffers) or private to one decoder (a decoding problem). The original
correlated decoder ("correlated_v1", before the bug RL Noise found was fixed) is included for comparison.
"""

from __future__ import annotations

from . import adversary as adv
from .rl_noise import NoiseAgent

TRANSFER_DECODERS = ("mwpm", "uf", "correlated", "correlated_v1")


def learned_attacks(distance: int, schedule: str, decoder: str, seeds=(0, 1), episodes: int = 4000) -> list:
    found: set = set()
    faults = adv.model(distance, schedule).faults
    for seed in seeds:
        NoiseAgent(distance, schedule, decoder, seed=seed).train(episodes, collect=found)
    return [[faults[a] for a in rows] for rows in sorted(found)]


def transfer_matrix(distance: int = 5, schedule: str = "N", decoders=TRANSFER_DECODERS, seeds=(0, 1),
                    episodes: int = 4000) -> dict:
    rows, counts, cheapest, private = [], [], [], []
    for src in decoders:
        attacks = learned_attacks(distance, schedule, src, seeds, episodes)
        counts.append(len(attacks))
        cheapest.append(min((sum(adv.fault_cost(k) for k, _ in a) for a in attacks), default=None))
        beats = [[adv.judge(distance, schedule, dst, a)["noise_wins"] for dst in decoders] for a in attacks]
        rows.append([sum(b[j] for b in beats) / len(attacks) if attacks else None for j in range(len(decoders))])
        # attacks that beat ONLY this decoder (among the fixed, in-game ones)
        game = [j for j, d in enumerate(decoders) if d in adv.DECODERS]
        i = decoders.index(src)
        private.append(sum(1 for b in beats if b[i] and not any(b[j] for j in game if j != i)))
    return {"distance": distance, "schedule": schedule, "decoders": list(decoders),
            "names": [adv.DECODER_NAMES[d] for d in decoders], "matrix": rows, "counts": counts,
            "cheapest": cheapest, "private": private, "episodes": episodes * len(seeds)}
