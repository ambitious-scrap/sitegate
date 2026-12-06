"""Independent nameplate cross-checks; never modify a reading."""
from __future__ import annotations

import re
from math import isfinite, sqrt

from .schemas import Citation, Epistemic, FieldReading, Observation, PhysicsCheck

TOLERANCE = 0.06
NUMBER = r"[+\-]?(?:\d+(?:\.\d+)?|\.\d+)"
QUANTITY = re.compile(rf"\s*({NUMBER})(?:\s*[-–—−]\s*({NUMBER}))?\s*([A-Za-z%]+)?\s*")
SCALES = {
    "V": {"v": 1, "kv": 1000}, "A": {"a": 1, "ma": .001, "ka": 1000},
    "kVA": {"va": .001, "kva": 1}, "kW": {"W": .001, "w": .001, "kW": 1, "kw": 1, "mW": .000001, "MW": 1000},
    "Hz": {"hz": 1, "khz": 1000}, "pf": {"": 1, "%": .01},
}


def read_field(obs: Observation, name: str) -> FieldReading | None:
    reading = obs.fields.get(name)
    return reading if (reading and reading.legible and reading.value and reading.value.strip()
                       and reading.state == Epistemic.observed) else None


def cite_field(obs: Observation, reading: FieldReading) -> Citation:
    return Citation(kind="photo", source=obs.photo, locator=reading.name, bbox=reading.bbox,
                    quote=" ".join(part for part in (reading.value, reading.unit) if part))


def quantity(value: str, unit: str | None, target: str) -> tuple[float, float] | None:
    """Return bounds in target units. Refuse unknown, absent, or conflicting units."""
    match = QUANTITY.fullmatch(value)
    if match is None:
        return None
    first, last, inline = match.groups()
    normalize = str.strip if target == "kW" else lambda text: text.strip().casefold()
    if inline and unit and normalize(inline) != normalize(unit):
        return None
    scale = SCALES[target].get(normalize(unit or inline or ""))
    if scale is None:
        return None
    low, high = float(first) * scale, float(last or first) * scale
    return (low, high) if isfinite(low) and isfinite(high) and 0 <= low <= high else None


def phase(value: str) -> int | None:
    match = re.fullmatch(r"([13])\s*(?:-?\s*ph(?:ase)?|[~φΦØø])?", value.strip(), re.I)
    return int(match[1]) if match else None


def check(obs: Observation) -> list[PhysicsCheck]:
    def scalar(name, unit):
        reading = read_field(obs, name)
        bounds = quantity(reading.value, reading.unit, unit) if reading else None
        return bounds[0] if bounds and bounds[0] == bounds[1] else None

    def relation(label, fields, computed, stated, *, upper=False, frequency=False):
        evidence = [cite_field(obs, item) for name in fields if (item := read_field(obs, name))]
        if computed is None or stated is None:
            return PhysicsCheck(relation=label, status="not_applicable", evidence=evidence, fields=fields,
                                detail="A rating is absent, disputed, a range, or has no usable unit.")
        if frequency:
            ok = stated in (50, 60)
            detail = f"The stated frequency is {stated:g} Hz; expected a marked 50 or 60 Hz."
            delta = None
        else:
            delta = abs(stated - computed) / computed if computed else None
            ok = stated <= computed * (1 + TOLERANCE) if upper else abs(stated - computed) <= computed * TOLERANCE
            qualifier = "an upper limit of" if upper else "about"
            detail = f"The ratings imply {qualifier} {computed:.3g}; the nameplate states {stated:.3g} (6% tolerance)."
        return PhysicsCheck(relation=label, status="consistent" if ok else "inconsistent",
                            computed=None if frequency else computed, stated=stated,
                            deviation_pct=None if delta is None else delta * 100, detail=detail,
                            evidence=evidence, fields=fields)

    v, i, s, p, pf, hz = (scalar(name, unit) for name, unit in (
        ("voltage_v", "V"), ("current_a", "A"), ("power_kva", "kVA"),
        ("power_kw", "kW"), ("power_factor", "pf"), ("frequency_hz", "Hz")))
    ph_reading = read_field(obs, "phase")
    ph = phase(ph_reading.value) if ph_reading else None
    apparent = (sqrt(3) if ph == 3 else 1) * v * i / 1000 if ph and v is not None and i is not None else None
    return [
        relation("S from voltage, current and phase (kVA)", ("voltage_v", "current_a", "phase", "power_kva"), apparent, s),
        relation("P from apparent power and power factor (kW)", ("power_kva", "power_factor", "power_kw"),
                 s * pf if s is not None and pf is not None else None, p),
        relation("Real power must not exceed apparent power", ("power_kva", "power_kw"), s, p, upper=True),
        relation("Mains frequency (Hz)", ("frequency_hz",), 0, hz, frequency=True),
    ]
