"""Synthetic hospital admissions for the demo. No real data.

Three simulated hospitals, each a small table of admissions:
age band, diagnosis code, length of stay (days) and a 30-day readmission
flag. The numbers come from a fixed seed and invented rates; they describe
no real hospital or patient and are not clinical findings.
"""

from __future__ import annotations

import csv
import random
from pathlib import Path
from typing import Dict, List

SEED = 20261211

# Diagnosis groups, by ICD-10 category code. Rates below are invented.
DIAGNOSES = [
    ("I50", "Heart failure"),
    ("J44", "COPD"),
    ("J18", "Pneumonia"),
    ("N39", "Urinary tract infection"),
    ("E11", "Type 2 diabetes"),
]
AGE_BANDS = ["18-44", "45-64", "65-79", "80+"]

_BASE_READMIT = {"I50": 0.22, "J44": 0.19, "J18": 0.14, "N39": 0.10, "E11": 0.12}
_BASE_LOS = {"I50": 5.5, "J44": 4.5, "J18": 5.0, "N39": 3.5, "E11": 4.0}
_AGE_READMIT = [0.00, 0.02, 0.04, 0.07]
_AGE_LOS = [0.8, 0.95, 1.1, 1.3]

HOSPITALS: Dict[str, dict] = {
    "a": dict(name="Hospital A", admissions=1200, mix=[0.25, 0.20, 0.25, 0.15, 0.15],
              ages=[0.15, 0.30, 0.35, 0.20], readmit_shift=0.00, los_factor=1.00),
    "b": dict(name="Hospital B", admissions=1500, mix=[0.20, 0.25, 0.20, 0.15, 0.20],
              ages=[0.20, 0.35, 0.30, 0.15], readmit_shift=0.02, los_factor=0.90),
    "c": dict(name="Hospital C", admissions=800, mix=[0.30, 0.15, 0.20, 0.20, 0.15],
              ages=[0.10, 0.25, 0.35, 0.30], readmit_shift=-0.01, los_factor=1.15),
}

FIELDS = ["admission_id", "age_band", "diagnosis", "length_of_stay", "readmitted_30d"]


def _pick(rng: random.Random, weights: List[float]) -> int:
    u, acc = rng.random(), 0.0
    for i, w in enumerate(weights):
        acc += w
        if u < acc:
            return i
    return len(weights) - 1


def generate(site: str) -> List[dict]:
    """One hospital's admissions, deterministic for the fixed seed."""
    h = HOSPITALS[site]
    rng = random.Random(f"{SEED}-{site}")
    rows = []
    for i in range(h["admissions"]):
        dx = DIAGNOSES[_pick(rng, h["mix"])][0]
        age = _pick(rng, h["ages"])
        mean = _BASE_LOS[dx] * _AGE_LOS[age] * h["los_factor"]
        los = min(60, 1 + int(rng.expovariate(1.0 / (mean - 1.0))))
        p = _BASE_READMIT[dx] + _AGE_READMIT[age] + h["readmit_shift"] + 0.005 * min(los, 14)
        rows.append({
            "admission_id": f"{site.upper()}-{i + 1:05d}",
            "age_band": AGE_BANDS[age],
            "diagnosis": dx,
            "length_of_stay": los,
            "readmitted_30d": int(rng.random() < p),
        })
    return rows


def write_csv(rows: List[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)


def local_totals(rows: List[dict]) -> List[float]:
    """What one hospital computes on its own records before contributing:
    per diagnosis, [admissions, readmissions, bed-days]. 15 numbers."""
    out: List[float] = []
    for dx, _ in DIAGNOSES:
        mine = [r for r in rows if r["diagnosis"] == dx]
        out += [len(mine), sum(r["readmitted_30d"] for r in mine), sum(r["length_of_stay"] for r in mine)]
    return [float(x) for x in out]
