"""Deterministic checks: observations establish facts; records establish requirements."""
from __future__ import annotations

from math import isfinite

from .linkage import _serial, normal_text
from .observations import MergedEvidence
from .physics import cite_field, phase, quantity, read_field
from .project import Project
from .schemas import CheckResult, CheckStatus, Decision, Epistemic, IdentityResolution, Obligation, PhysicsCheck


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if isfinite(number) and number >= 0 else None


def _count(value):
    number = _number(value)
    return int(number) if number is not None and number.is_integer() else None


def _comparable_rating(observed, expected, unit, tolerance):
    actual = quantity(observed.value, observed.unit, unit)
    target = quantity(str(expected), unit, unit)
    if not actual or not target:
        return None
    if target[0] == target[1]:
        # Distance from the specified rating to the interval actually printed on the plate.
        low, high = target[0] * (1 - tolerance), target[1] * (1 + tolerance)
        return actual[0] <= high and actual[1] >= low
    return actual[0] >= target[0] * (1 - tolerance) and actual[1] <= target[1] * (1 + tolerance)


def verify(evidence: MergedEvidence, identity: IdentityResolution, obligations: list[Obligation],
           project: Project, physics: list[PhysicsCheck]) -> tuple[list[CheckResult], Decision, float]:
    if identity.status != "identified" or evidence.conflicting_identity:
        return [], Decision.MORE_EVIDENCE_REQUIRED, 0.0
    anomalies = [result for result in physics if result.status == "inconsistent"]
    suspect = {name for result in anomalies for name in result.fields}
    asset = project.equipment[identity.asset_id]
    checks = [_verify_one(evidence, obligation, project, asset, identity.posterior, bool(anomalies), suspect)
              for obligation in obligations]
    mandatory = [result for result in checks if result.obligation.mandatory]
    if any(result.status == CheckStatus.FAIL for result in mandatory):
        decision = Decision.HOLD_ADVISED
    elif anomalies or any(result.status == CheckStatus.UNKNOWN for result in mandatory):
        decision = Decision.MORE_EVIDENCE_REQUIRED
    else:
        decision = Decision.READY_FOR_REVIEW
    return checks, decision, min((result.confidence for result in mandatory), default=0.0)


def _verify_one(evidence, obligation, project, asset, posterior, inconsistent, suspect):
    name = obligation.check
    expected = obligation.expected
    citations = []
    scores = []
    state = Epistemic.observed

    def finish(outcome=None, observed=None, reason=None):
        if outcome is False and name in suspect:
            outcome = None
            reason = "Values on the plate are mutually inconsistent; re-photograph the ratings block."
        status = CheckStatus.UNKNOWN if outcome is None else CheckStatus.PASS if outcome else CheckStatus.FAIL
        confidence = (min(scores, default=1.0) * posterior * (.6 if inconsistent else 1.0)
                      if outcome is not None else 0.0)
        return CheckResult(obligation=obligation, status=status, observed=observed, evidence=citations,
                           observed_state=state if observed is not None else None,
                           conclusion_state=Epistemic.verified if outcome is not None else None,
                           confidence=confidence, reason=reason or (
                               "Evidence matches the requirement." if outcome else "Evidence conflicts with the requirement."
                               if outcome is False else "A legible, undisputed reading is missing."))

    def read(field):
        item = read_field(evidence.observation, field)
        if item is None:
            return None
        frame = evidence.sources[field]
        citations.append(cite_field(frame, item))
        scores.append(item.agreement * (.8 if frame.quality.verdict == "marginal" else 1.0))
        return item

    if expected is None:
        return finish(reason="Missing project record or required value.")
    if name == "assigned_room":
        matches = set()
        frames = {frame.photo: frame for frame in evidence.bundle.observations}
        for location in evidence.bundle.location_evidence:
            frame = frames.get(location.citation.source)
            if not (location.colocated and frame and frame.equipment_visible and evidence.ties_to_unit(frame)):
                continue
            room = project.room_for(location.room_id)
            if room is None:
                continue
            matches.add(room)
            citations.extend((location.citation, project.cite("rooms.csv", f"room_id={room}", location.room_id)))
            scores.append(.8 if frame.quality.verdict == "marginal" else 1.0)
        if len(matches) != 1:
            return finish(reason="Conflicting same-frame room tags." if matches else
                          "No mapped room tag in a photo that shows and identifies this unit.")
        room = next(iter(matches))
        return finish(room == expected, room)
    if name in {"po_line", "qty_delivered"}:
        state = Epistemic.reported
        line = asset.get("po_line", "")
        order = project.orders.get(line)
        if not order:
            return finish(reason="Missing project record: purchase order line.")
        if name == "po_line":
            return finish(order.get("asset_id") == asset["asset_id"], line)
        # Do not treat a delivery against somebody else's order line as this unit's receipt.
        if order.get("asset_id") != asset["asset_id"]:
            return finish(reason="Purchase order line belongs to another asset.")
        note_rows = [(key, row) for key, row in project.deliveries.items() if row.get("po_line") == line]
        amounts = [_count(row.get("qty_delivered")) for _, row in note_rows]
        ordered = _count(expected)
        if not amounts or ordered is None or None in amounts:
            return finish(reason="Missing project record: a usable order or delivery quantity.")
        citations.extend(project.cite("deliveries.csv", f"delivery_id={key}; po_line={line}", row.get("qty_delivered"))
                         for key, row in note_rows)
        actual = sum(amounts)
        return finish(actual == ordered, actual)
    if name == "clearance":
        matches = [item for item in evidence.bundle.measurements if item.name == "clearance" and item.unit == "m"]
        target = _number(expected)
        if not matches or target is None:
            return finish(reason="No usable clearance measurement; show a tape measure in the photo.")
        outcomes = set()
        for item in matches:
            citations.append(item.citation)
            outcomes.add(True if item.value - item.uncertainty >= target else
                         False if item.value + item.uncertainty < target else None)
        return finish(outcomes.pop(), [item.model_dump() for item in matches]) if len(outcomes) == 1 else finish(
            reason="Clearance measurements disagree.")
    if name == "approved_model":
        if "model" not in expected:
            return finish(reason="Missing project record: approved model.")
        observed = {field: item.value for field in expected if (item := read(field))}
        if any(normal_text(value) != normal_text(expected[field]) for field, value in observed.items()):
            return finish(False, observed)
        return finish(True, observed) if observed.keys() == expected.keys() else finish()
    item = read("serial" if name == "identity" else name)
    if item is None:
        return finish()
    if name == "identity":
        match = _serial(item.value, str(expected))
        if match == "fuzzy":
            return finish(reason="Serial differs only by an OCR-confusable or single character. Retake the serial close-up.")
        return finish(match == "agree", item.value) if match != "missing" else finish()
    if name == "phase":
        actual, target = phase(item.value), phase(str(expected))
        return finish(actual == target, item.value) if actual is not None and target is not None else finish()
    if obligation.unit:
        outcome = _comparable_rating(item, expected, obligation.unit, (obligation.tolerance_pct or 0) / 100)
        return finish(outcome, item.value if outcome is not None else None,
                      "The value has ambiguous notation or missing units." if outcome is None else None)
    return finish(reason="This check requires human evidence.")
