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


def test_one_confusable_serial_requests_closeup_without_hold(bundle, records):
    checks, verdict, _ = evaluate(records, bundle(serial=('AXO00123', None)))
    assert verdict == Decision.MORE_EVIDENCE_REQUIRED
    assert checks['identity'].status == Status.UNKNOWN
    assert 'OCR-confusable' in checks['identity'].reason


def test_physics_downgrades_only_the_rating_it_calls_into_question(bundle, records):
    checks, verdict, _ = evaluate(records, bundle(voltage_v=('280', 'V')))
    assert verdict == Decision.MORE_EVIDENCE_REQUIRED and checks['voltage_v'].status == Status.UNKNOWN
    assert 'mutually inconsistent' in checks['voltage_v'].reason
    checks, verdict, _ = evaluate(records, bundle(voltage_v=('280', 'V'), room='R2'))
    assert verdict == Decision.HOLD_ADVISED and checks['assigned_room'].status == Status.FAIL


def test_shared_asset_qr_links_closeup_to_wide_frame(tmp_path, monkeypatch, bundle, records):
    import cv2
    import numpy as np
    import qrcode
    from sitegate import perception
    from sitegate.schemas import RunMeta

    records.equipment['A']['asset_tag'] = 'UNIT-A'
    canvas = np.full((680, 1050, 3), 210, np.uint8)
    for x, payload in ((70, 'ASSET:UNIT-A'), (650, 'ROOM:R2')):
        code = np.asarray(qrcode.make(payload, box_size=6).convert('RGB'))
        canvas[130:130 + code.shape[0], x:x + code.shape[1]] = code
    path = tmp_path / 'wide.png'
    cv2.imwrite(str(path), canvas)
    monkeypatch.setattr(perception, '_cached_read', lambda *_: {'single_equipment_visible': True})
    wide = perception.read_photo(path, 'wide', RunMeta())
    close = bundle(room=None, asset_tag=('UNIT-A', None))
    checks, verdict, _ = evaluate(records, wide, close)
    assert verdict == Decision.HOLD_ADVISED and checks['assigned_room'].observed == 'R2'
    assert checks['assigned_room'].evidence[0].source == str(path)
