from sitegate.linkage import identify
from sitegate.project import record_revisions


def test_project_fingerprints_exact_input(project_path, records):
    assert records.room_for('sitegate:r1') == 'R1'
    assert records.room_for('not in room register') is None
    assert records.cite('equipment_register.csv', 'asset_id=A').revision == records.revisions['equipment_register.csv']
    file = project_path / 'equipment_register.csv'
    file.write_text(file.read_text().replace('AX000123', 'AX000124'))
    changed = record_revisions(project_path)
    assert [name for name, digest in changed.items() if digest != records.revisions[name]] == ['equipment_register.csv']


def test_location_and_hint_cannot_disambiguate_identical_models(bundle, records):
    result = identify(bundle(room='R1', serial=None).observations[0], records, 'A')
    assert result.status == 'ambiguous' and result.discriminating_field == 'serial'
    assert result.candidates[0].weight == result.candidates[1].weight


def test_exact_serial_beats_wrong_room_and_conflicted_hint(bundle, records):
    result = identify(bundle(room='R2').observations[0], records, 'B')
    assert result.status == 'identified' and result.asset_id == 'A'
    assert result.posterior >= .9


def test_fuzzy_serial_earns_half_weight(bundle, records):
    result = identify(bundle(serial=('AXO00123', None)).observations[0], records)
    assert result.candidates[0].agreements['serial'] == 'fuzzy'
    assert result.candidates[0].weight == 14


def test_open_set_wins_without_register_evidence(bundle, records):
    result = identify(bundle(serial=('NOT-KNOWN', None), model=None, manufacturer=None, voltage_v=None).observations[0], records)
    assert result.status == 'unknown_asset' and result.asset_id is None
