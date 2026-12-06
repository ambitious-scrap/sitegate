import json

import pytest

from sitegate.engine import decide
from sitegate.impact import assess_impact
from sitegate.ledger import Ledger
from sitegate.project import load
from sitegate.schemas import Decision


def test_glare_request_precedes_physics(bundle, records):
    item = bundle(serial=None, frequency_hz=('55', 'Hz'))
    item.observations[0].quality.glare_side = 'upper-right'
    result = decide([item], 'pre_installation', records)
    assert result.decision == Decision.MORE_EVIDENCE_REQUIRED
    assert result.next_evidence[0].kind == 'serial_closeup'
    assert 'upper-right' in result.next_evidence[0].instruction and '30 cm left' in result.next_evidence[0].instruction
    assert result.next_evidence[1].resolves == 'physics_consistency'


def test_clearance_requests_measurement_and_location_requires_frame(bundle, records):
    records.submittals['S1']['clearance_m'] = 1.2
    result = decide([bundle(room=None)], 'pre_installation', records)
    assert [item.kind for item in result.next_evidence] == ['location_in_frame', 'measurement_photo']


def test_two_different_serials_are_not_combined(bundle, records):
    result = decide([bundle(), bundle(photo='other.jpg', serial=('QY999876', None))], 'pre_installation', records)
    assert result.asset.status == 'ambiguous' and result.decision == Decision.MORE_EVIDENCE_REQUIRED


def test_disjoint_serial_and_asset_tag_photos_do_not_establish_location(bundle, records):
    serial = bundle(room=None)
    tag = bundle(photo='tagged-other-unit.jpg', serial=None, asset_tag=('UNKNOWN-TAG', None))
    result = decide([serial, tag], 'pre_installation', records)
    assert result.decision == Decision.MORE_EVIDENCE_REQUIRED and result.asset.status == 'ambiguous'


def test_mapped_room_conflicts_are_disputed_not_held(bundle, records):
    result = decide([bundle(), bundle(photo='other-room.jpg', room='R2')], 'pre_installation', records)
    room = next(check for check in result.checks if check.obligation.check == 'assigned_room')
    assert result.decision == Decision.MORE_EVIDENCE_REQUIRED and room.observed is None
    assert result.next_evidence[0].kind == 'location_in_frame'


def test_anonymous_photo_cannot_fill_a_rating_for_identified_unit(bundle, records):
    result = decide([bundle(voltage_v=None), bundle(photo='anonymous.jpg', serial=None)], 'pre_installation', records)
    assert result.decision == Decision.MORE_EVIDENCE_REQUIRED
    assert result.next_evidence[0].resolves == 'voltage_v'


def test_schedule_blocking_and_slip_are_distinct(records):
    unassessed = assess_impact('A', project=records)
    assert unassessed.project_finish_slip_days is None
    assert [activity.activity_id for activity in unassessed.blocked] == ['01', '02', '04']
    assert unassessed.blocked[0].total_float_days == 2
    assert assess_impact('A', 1, project=records).project_finish_slip_days == 0
    assert assess_impact('A', 4, project=records).project_finish_slip_days == 2


def test_bad_schedule_cannot_create_assumed_slip(bundle, records):
    records.schedule['01']['predecessors'] = '04'
    with pytest.raises(ValueError, match='cycle'):
        assess_impact('A', 3, project=records)
    result = decide([bundle(room='R2')], 'pre_installation', records, delay_days=3)
    assert result.decision == Decision.HOLD_ADVISED and result.impact.project_finish_slip_days is None


def test_revalidation_is_append_only(bundle, project_path, tmp_path):
    project = load(project_path)
    ledger = Ledger(tmp_path / 'state', project_path)
    decision = decide([bundle()], 'pre_installation', project)
    assert decision.decision == Decision.READY_FOR_REVIEW
    ledger.append(decision)
    assert ledger.revalidate() == []
    path = project_path / 'equipment_register.csv'
    path.write_text(path.read_text().replace(',R1,L1,', ',R2,L1,'))
    expected = [{'decision_id': decision.decision_id, 'status': 'STALE', 'changed_files': ['equipment_register.csv']}]
    assert ledger.revalidate() == expected
    assert ledger.revalidate() == expected
    assert ledger.get(decision.decision_id).decision == Decision.READY_FOR_REVIEW
    assert [json.loads(line)['type'] for line in ledger.path.read_text().splitlines()] == ['observed', 'decision', 'revision']
