"""Fellegi–Sunter scoring with an explicit not-in-register hypothesis."""
from __future__ import annotations

from math import fsum

from rapidfuzz.distance import Levenshtein

from .physics import cite_field, quantity, read_field
from .project import Project
from .schemas import Candidate, IdentityResolution, Observation

WEIGHTS = {"serial": (12, -8), "asset_tag": (12, -8), "model": (5, -4),
           "manufacturer": (1.5, -3), "voltage_v": (1, -2), "category": (.5, -1)}
OPEN_SET_WEIGHT = 4.0
CONFUSIONS = str.maketrans({"O": "0", "I": "1", "L": "1", "S": "5", "B": "8", "Z": "2"})


def normal_text(value: str) -> str:
    return " ".join(value.split()).casefold()


def normal_serial(value: str) -> str:
    return "".join(char for char in value.upper() if char.isalnum())


def _serial(observed, expected) -> str:
    left, right = normal_serial(observed), normal_serial(expected)
    if not left or not right:
        return "missing"
    if left == right:
        return "agree"
    return ("fuzzy" if Levenshtein.distance(left.translate(CONFUSIONS), right.translate(CONFUSIONS), score_cutoff=1) <= 1
            else "disagree")


def _expected(row, field):
    return (row.get(field) or row.get("asset_id")) if field == "asset_tag" else row.get(field)


def identify(obs: Observation, project: Project, asset_hint: str | None = None) -> IdentityResolution:
    readings = {name: read_field(obs, name) for name in WEIGHTS if name != "category"}
    evidence = [cite_field(obs, reading) for reading in readings.values() if reading]
    source = project.cite("equipment_register.csv", "asset_id=* (identity search)")
    candidates = []
    for asset_id, row in project.equipment.items():
        agreements = {}
        weight = 0.0
        for field, (agree_weight, disagree_weight) in WEIGHTS.items():
            expected = _expected(row, field)
            reading = readings.get(field)
            observed = (reading.value if reading else obs.equipment_type if field == "category" else None)
            if not observed or not expected:
                outcome = "missing"
            elif field == "serial":
                outcome = _serial(observed, expected)
            elif field == "voltage_v":
                actual = quantity(observed, reading.unit, "V")
                target = quantity(expected, "V", "V")
                if actual is None or target is None or actual[0] != actual[1] or target[0] != target[1]:
                    outcome = "missing"
                else:
                    outcome = "agree" if actual == target else "disagree"
            else:
                outcome = "agree" if normal_text(observed) == normal_text(expected) else "disagree"
            agreements[field] = outcome
            weight += {"agree": agree_weight, "fuzzy": agree_weight / 2, "disagree": disagree_weight, "missing": 0}[outcome]
        candidates.append(Candidate(asset_id=asset_id, weight=weight, posterior=0, agreements=agreements,
                                    source=project.cite("equipment_register.csv", f"asset_id={asset_id}")))
    candidates.sort(key=lambda item: (-item.weight, item.asset_id))
    best_weight = max(OPEN_SET_WEIGHT, candidates[0].weight if candidates else OPEN_SET_WEIGHT)
    open_score = 2 ** (OPEN_SET_WEIGHT - best_weight)
    normalizer = open_score + fsum(2 ** (item.weight - best_weight) for item in candidates)
    for item in candidates:
        item.posterior = 2 ** (item.weight - best_weight) / normalizer
    common = {"candidates": candidates, "source": source, "evidence": evidence}
    if not candidates or OPEN_SET_WEIGHT > candidates[0].weight:
        return IdentityResolution(status="unknown_asset", posterior=open_score / normalizer,
                                  discriminating_field="serial", note="Not in register is the strongest hypothesis.", **common)
    first = candidates[0]
    second = candidates[1] if len(candidates) > 1 and candidates[1].weight >= OPEN_SET_WEIGHT else None
    runner_up = second.weight if second else OPEN_SET_WEIGHT
    if first.posterior >= .9 and first.weight - runner_up >= 6:
        common["source"] = project.cite("equipment_register.csv", f"asset_id={first.asset_id}")
        note = "Identity matched without location."
        if asset_hint and asset_hint != first.asset_id:
            note += " The provided asset hint differs from the photo match."
        return IdentityResolution(status="identified", asset_id=first.asset_id, posterior=first.posterior,
                                  note=note, **common)
    field = "serial"
    if second is not None:
        left, right = project.equipment[first.asset_id], project.equipment[second.asset_id]
        field = next((name for name in WEIGHTS if _expected(left, name) != _expected(right, name)), "serial")
    return IdentityResolution(status="ambiguous", posterior=first.posterior, discriminating_field=field,
                              note="The evidence does not separate the leading hypotheses.", **common)
