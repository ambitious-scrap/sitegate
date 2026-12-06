"""Report measured outcomes with explicit denominators and provenance."""
from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from statistics import fmean

from .engine import decide, inspect
from .linkage import normal_text
from .project import load
from .schemas import Citation, Decision, FieldReading, ImageQuality, LocationEvidence, Observation, ObservationBundle


def _fraction(numerator, denominator):
    return {"numerator": numerator, "denominator": denominator,
            "rate": numerator / denominator if denominator else None}


def _summarize(outcomes, kind, split=None, truth=None):
    rows = []
    seen = set()
    right_fields = total_fields = 0
    for case, result in outcomes:
        expected = Decision(case['expected_decision'])
        actual = result.decision
        wanted_evidence = case.get('expected_evidence', '')
        first_request = result.next_evidence[0] if result.next_evidence else None
        evidence_right = first_request is not None and wanted_evidence in (
            first_request.kind, first_request.resolves, f'{first_request.kind}:{first_request.resolves}')
        rows.append({"case": case.get('case') or case.get('photo'), "expected": expected.value, "actual": actual.value,
                     "asset": result.asset.asset_id, "expected_asset": case.get('expected_asset') or None,
                     "first_evidence": first_request.resolves if first_request else None,
                     "expected_evidence": wanted_evidence or None, "evidence_correct": evidence_right,
                     "cost_usd": result.meta.est_cost_usd, "latency_s": result.meta.latency_s,
                     "llm_calls": result.meta.llm_calls, "models": result.meta.models})
        if truth is None:
            continue
        for photo, fields in result.field_readings.items():
            if photo in seen:
                continue
            seen.add(photo)
            for name, label in truth.get(photo, {}).items():
                reading = fields.get(name)
                expected_value = label['value'] if isinstance(label, dict) else label
                actual_value = reading.value if reading is not None and reading.legible else None
                matches = ((actual_value is None and expected_value is None) or
                           (actual_value is not None and expected_value is not None and
                            normal_text(actual_value) == normal_text(str(expected_value))))
                if isinstance(label, dict) and 'unit' in label and expected_value is not None:
                    matches = matches and (reading.unit or '') == (label['unit'] or '')
                right_fields += matches
                total_fields += 1
    count = len(rows)
    unsafe = [row for row in rows if row['expected'] != Decision.READY_FOR_REVIEW]
    nonhold = [row for row in rows if row['expected'] != Decision.HOLD_ADVISED]
    scored_evidence = [row for row in rows if row['expected_evidence']]
    scored_asset = [row for row in rows if row['expected_asset']]
    false_ready = sum(row['actual'] == Decision.READY_FOR_REVIEW for row in unsafe)
    return {
        "provenance": kind, "split": split, "case_count": count,
        "decision_accuracy": _fraction(sum(row['actual'] == row['expected'] for row in rows), count),
        "false_ready_rate": _fraction(false_ready, len(unsafe)),
        "false_hold_rate": _fraction(sum(row['actual'] == Decision.HOLD_ADVISED for row in nonhold), len(nonhold)),
        "correct_evidence_request_rate": _fraction(sum(row['evidence_correct'] for row in scored_evidence), len(scored_evidence)),
        "asset_accuracy": _fraction(sum(row['asset'] == row['expected_asset'] for row in scored_asset), len(scored_asset)),
        "field_reading_accuracy": _fraction(right_fields, total_fields),
        "approx_false_ready_95_upper_bound_if_independent": (
            min(1, 3 / len(unsafe)) if unsafe and false_ready == 0 and split == 'holdout' else None),
        "mean_cost_usd": fmean(row['cost_usd'] for row in rows) if rows else None,
        "mean_latency_s": fmean(row['latency_s'] for row in rows) if rows else None,
        "llm_calls": sum(row['llm_calls'] for row in rows),
        "models": sorted({model for row in rows for model in row['models']}), "cases": rows,
    }


def evaluate_photos(labels: Path, truth: Path, split: str = 'all') -> dict:
    with labels.open(newline='', encoding='utf-8-sig') as handle:
        reader = csv.DictReader(handle)
        if not {'photo', 'gate', 'expected_decision', 'expected_asset', 'notes'} <= set(reader.fieldnames or ()):
            raise ValueError('Photo labels require photo, gate, expected_decision, expected_asset, notes columns.')
        cases = list(reader)
    group_splits = {}
    photo_splits = {}
    for case in cases:
        partition = case.get('split') or 'dev'
        if partition not in {'dev', 'holdout'}:
            raise ValueError(f'Unknown evaluation split: {partition}')
        group = case.get('group') or case['expected_asset']
        if partition == 'holdout' and not group:
            raise ValueError('Each holdout row needs a physical equipment group.')
        if group and group_splits.setdefault(group, partition) != partition:
            raise ValueError(f'Physical equipment group {group!r} spans dev and holdout.')
        case['_photos'] = [str(Path(name.strip()).resolve()) for name in case['photo'].split(';') if name.strip()]
        for photo in case['_photos']:
            if photo_splits.setdefault(photo, partition) != partition:
                raise ValueError('A photo appears in both dev and holdout.')
    truth_map = {str(Path(photo).resolve()): fields for photo, fields in json.loads(truth.read_text()).items()}
    results = [(case, inspect(case['_photos'], case['gate'])) for case in cases
               if split == 'all' or (case.get('split') or 'dev') == split]
    return _summarize(results, 'Real-photo evaluation manifest; empty until real photos are labelled.', split, truth_map)


def _fixture_bundles(case, defaults):
    for index, frame in enumerate(case.get('frames', [{}]), 1):
        photo = f"fixture:{case['case']}/{index}"
        fields = {}
        for name, label in (defaults | frame.get('fields', {})).items():
            fields[name] = FieldReading(name=name, value=label[0] if label else None, unit=label[1] if label else None,
                                        legible=label is not None, agreement=1 if label is not None else 0,
                                        readings=[label[0]] if label else [])
        room = frame.get('room', 'SITEGATE:R1')
        visible = frame.get('equipment_visible', True)
        observation = Observation(observation_id=photo, photo=photo, equipment_visible=visible,
                                  equipment_type='UPS' if visible else None, fields=fields,
                                  quality=ImageQuality(path=photo, width=0, height=0, sharpness=0, glare_fraction=0,
                                                       verdict=frame.get('quality', 'usable'), glare_side=frame.get('glare_side')))
        location = [LocationEvidence(room_id=room, method='qr', colocated=visible,
                                     citation=Citation(kind='photo', source=photo, locator='fixture room marker'))] if room else []
        yield ObservationBundle(bundle_id=photo, captured_at=datetime(2026, 12, 6, tzinfo=timezone.utc),
                                source_kind='photo', observations=[observation], location_evidence=location)


def evaluate_fixtures(manifest: Path) -> dict:
    data = json.loads(manifest.read_text())
    project = load(manifest.parent / data['project'])
    results = [(case, decide(list(_fixture_bundles(case, data['default_fields'])), case['gate'], project))
               for case in data['cases']]
    return _summarize(results, 'FICTIONAL hand-written rule scenarios; no photos, vision accuracy, or field performance measured.')
