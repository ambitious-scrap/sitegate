import pytest

from sitegate.linkage import identify
from sitegate.obligations import compile
from sitegate.observations import merge
from sitegate.physics import check
from sitegate.schemas import CheckStatus as Status, Decision
from sitegate.verify import verify


def evaluate(records, *bundles, gate='pre_installation'):
    merged = merge(list(bundles))
    identity = identify(merged.observation, records)
    checks = compile(gate, identity.asset_id, records) if identity.asset_id else []
    results, decision, confidence = verify(merged, identity, checks, records, check(merged.observation))
    return {result.obligation.check: result for result in results}, decision, confidence


def test_obligations_source_approved_ratings_not_register(records):
    records.equipment['A']['voltage_v'] = '999'
    source = {item.check: item for item in compile('pre_installation', 'A', records)}['voltage_v']
    assert source.expected == 230 and source.tolerance_pct == 5
    assert source.source.locator == 'asset_id=A; submittal_id=S1; section=2.1'


@pytest.mark.parametrize(('value', 'expected'), [('220-240', Status.PASS), ('220–240', Status.PASS),
                                                 ('250', Status.FAIL), ('230/400', Status.UNKNOWN)])
def test_voltage_ranges_and_ambiguity(bundle, records, value, expected):
    checks, _, _ = evaluate(records, bundle(voltage_v=(value, 'V'), current_a=None))
    assert checks['voltage_v'].status == expected


def test_room_conflict_makes_hold_and_cites_location(bundle, records):
    checks, verdict, _ = evaluate(records, bundle(room='SITEGATE:R2'))
    assert verdict == Decision.HOLD_ADVISED
    assert checks['assigned_room'].observed == 'R2'
    assert [cite.source for cite in checks['assigned_room'].evidence] == ['unit.jpg', 'rooms.csv']


def test_room_tag_only_is_unknown(bundle, records):
    tag_only = bundle(photo='tag.jpg', room='SITEGATE:R2', equipment=False, colocated=False, serial=None)
    checks, verdict, _ = evaluate(records, bundle(room=None), tag_only)
    assert verdict == Decision.MORE_EVIDENCE_REQUIRED and checks['assigned_room'].status == Status.UNKNOWN


def test_independent_retake_resolves_absence_not_conflicting_values(bundle, records):
    readings, verdict, _ = evaluate(records, bundle(photo='glare.jpg', voltage_v=None), bundle())
    assert verdict == Decision.READY_FOR_REVIEW
    assert readings['voltage_v'].evidence[0].source == 'unit.jpg'
    readings, verdict, _ = evaluate(records, bundle(photo='dissent.jpg', voltage_v=('229', 'V')), bundle())
    assert verdict == Decision.MORE_EVIDENCE_REQUIRED and readings['voltage_v'].status == Status.UNKNOWN


def test_physics_only_requests_investigation_and_penalizes_confidence(bundle, records):
    checks, verdict, confidence = evaluate(records, bundle(frequency_hz=('55', 'Hz'), quality='marginal'))
    assert verdict == Decision.MORE_EVIDENCE_REQUIRED
    assert all(item.status == Status.PASS for item in checks.values())
    assert 0 < confidence < .48


def test_receiving_short_quantity_has_delivery_citation(bundle, records):
    checks, verdict, _ = evaluate(records, bundle(), gate='receiving')
    assert verdict == Decision.HOLD_ADVISED and checks['qty_delivered'].observed == 1
    assert checks['qty_delivered'].evidence[0].locator == 'delivery_id=D1; po_line=L1'


def test_clearance_without_measurement_is_unknown(bundle, records):
    records.submittals['S1']['clearance_m'] = 1.2
    checks, verdict, _ = evaluate(records, bundle())
    assert verdict == Decision.MORE_EVIDENCE_REQUIRED and checks['clearance'].status == Status.UNKNOWN


def test_substitution_fails_against_submittal(bundle, records):
    checks, verdict, _ = evaluate(records, bundle(model=('SRT2200XLI', None)))
    assert verdict == Decision.HOLD_ADVISED and checks['approved_model'].status == Status.FAIL
