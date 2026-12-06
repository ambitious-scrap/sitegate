import pytest

from sitegate.physics import check


def test_single_phase_and_units(bundle):
    checks = check(bundle().observations[0])
    assert [item.status for item in checks] == ['consistent'] * 4
    assert checks[0].computed == pytest.approx(2.9992)
    assert checks[1].stated == pytest.approx(2.7)


def test_three_phase_and_frequency(bundle):
    observation = bundle(voltage_v=('400', 'V'), current_a=('10', 'A'), phase=('3φ', None),
                         power_kva=('7', 'kVA'), frequency_hz=('55', 'Hz')).observations[0]
    results = check(observation)
    assert results[0].status == 'consistent'
    assert results[3].status == 'inconsistent'
    assert observation.fields['frequency_hz'].value == '55'


def test_ranges_and_unknowns_do_not_invent_scalar(bundle):
    results = check(bundle(voltage_v=('220–240', 'V'), power_factor=None).observations[0])
    assert [item.status for item in results[:3]] == ['not_applicable', 'not_applicable', 'consistent']
