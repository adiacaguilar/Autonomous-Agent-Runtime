"""Shared helpers for the benchmark scripts."""

from __future__ import annotations

import json
import math
import pathlib
import platform
import sys
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent
RESULTS = ROOT / "results"
TIMING = RESULTS / "timing"


def write_json(path: pathlib.Path, payload: dict[str, Any]) -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def write_result(name: str, payload: dict[str, Any]) -> pathlib.Path:
    """Deterministic results: CI re-runs the script and fails if this file changes."""
    return write_json(RESULTS / f"{name}.json", payload)


def write_timing(name: str, payload: dict[str, Any]) -> pathlib.Path:
    """Machine-dependent timings: committed for the record, checked against ceilings only."""
    machine = {
        "python": platform.python_version(),
        "platform": sys.platform,
        "machine": platform.machine(),
        "processor": platform.processor() or "unknown",
    }
    return write_json(TIMING / f"{name}.json", {"machine": machine, **payload})


def percentile(values: list[float], q: float) -> float:
    """Nearest-rank percentile (q in 0..100) of a non-empty list."""
    ordered = sorted(values)
    rank = max(1, math.ceil(q / 100 * len(ordered)))
    return ordered[rank - 1]
