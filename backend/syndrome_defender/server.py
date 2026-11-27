"""HTTP API for the Unity game.

Run:  uvicorn syndrome_defender.server:app --reload --port 8000
Docs: http://localhost:8000/docs
"""

from __future__ import annotations

import threading
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from . import game
from .surface_code import build

# The two charts the Unity Threshold Lab asks for. They are computed in the background
# when the server starts, so the game shows them instantly (results are cached).
PHYSICAL_RATES = [0.02, 0.04, 0.06, 0.08, 0.10, 0.12, 0.14, 0.16]
LAB_PRESETS = [
    dict(distances=[3, 5, 7], ps=PHYSICAL_RATES, mode="bitflip", shots=20000, decoders=["basic"]),
    dict(distances=[3, 5, 7], ps=PHYSICAL_RATES, mode="depolarizing", shots=3000, decoders=["basic", "smart"]),
]


def _warm_cache() -> None:
    for preset in LAB_PRESETS:
        game.threshold(**preset)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    threading.Thread(target=_warm_cache, daemon=True).start()
    yield


app = FastAPI(title="Syndrome Defender backend", version="0.2.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

Mode = Literal["bitflip", "phaseflip", "depolarizing"]


class RoundRequest(BaseModel):
    model_config = {
        "json_schema_extra": {
            "examples": [
                {"level": 1},
                {"distance": 3, "p": 0.08, "mode": "depolarizing"},
            ]
        }
    }

    level: int | None = Field(
        None,
        description="Predefined level 1-7 (overrides the fields below). Leave out, or use 0, for custom settings.",
    )
    distance: int = 3
    p: float = Field(0.05, ge=0.0, le=0.5)
    mode: Mode = "bitflip"
    measurement_error: float = Field(0.0, ge=0.0, le=0.5)
    min_errors: int = Field(1, ge=0)
    seed: int | None = None
    backend: Literal["qiskit", "numpy"] = "qiskit"


class SubmitRequest(BaseModel):
    x_flips: list[int] = []
    z_flips: list[int] = []
    opponent: Literal["basic", "smart"] = Field("basic", description="basic MWPM, or smart = Y-aware MWPM")


class ThresholdRequest(BaseModel):
    distances: list[int] = [3, 5, 7]
    physical_error_rates: list[float] = [0.02, 0.04, 0.06, 0.08, 0.10, 0.12, 0.14, 0.16]
    mode: Mode = "bitflip"
    shots: int = Field(5000, ge=100, le=200_000)
    decoders: list[Literal["basic", "smart"]] = ["basic"]


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    """Opening http://localhost:8000 in a browser goes straight to the API docs."""
    return RedirectResponse(url="/docs")


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/levels")
def levels() -> dict:
    return {"levels": game.LEVELS}


@app.get("/layout/{distance}")
def layout(distance: int) -> dict:
    try:
        return build(distance).to_json()
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/round")
def new_round(req: RoundRequest) -> dict:
    params = req.model_dump()
    if req.level:  # None or 0 -> custom settings
        try:
            lv = game.level(req.level)
        except KeyError:
            ids = [lv["id"] for lv in game.LEVELS]
            raise HTTPException(400, f"unknown level {req.level}; choose one of {ids} or 0 for custom")
        params.update({k: lv[k] for k in ("distance", "p", "mode", "measurement_error")})
    params.pop("level")
    try:
        rnd = game.new_round(**params)
    except ValueError as e:
        raise HTTPException(400, str(e))
    lit = [int(i) for i, v in enumerate(rnd.observed_syndrome) if v]
    return {
        "round_id": rnd.id,
        "level": req.level,
        "params": rnd.params,
        "backend": rnd.backend,
        "lit_checks": lit,
        "layout": rnd.code.to_json(),
    }


@app.post("/round/{round_id}/submit")
def submit(round_id: str, req: SubmitRequest) -> dict:
    try:
        return game.submit(round_id, req.x_flips, req.z_flips, req.opponent)
    except KeyError:
        raise HTTPException(404, "unknown round_id")
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/threshold")
def threshold(req: ThresholdRequest) -> dict:
    for d in req.distances:
        if d < 3 or d % 2 == 0 or d > 15:
            raise HTTPException(400, "distances must be odd numbers between 3 and 15")
    # round the rates so 0.1 sent as 0.10000000149 (a C# float) hits the same cache entry
    ps = [round(p, 6) for p in req.physical_error_rates]
    return game.threshold(req.distances, ps, req.mode, req.shots, req.decoders)
