from pathlib import Path

import pytest

from sitegate.evaluation import evaluate_fixtures, evaluate_photos


def test_fixtures_report_denominators_without_claiming_photo_accuracy():
    manifest = Path(__file__).resolve().parents[1] / 'eval' / 'rules_cases.json'
    result = evaluate_fixtures(manifest)
    unsafe = sum(row['expected'] != 'READY_FOR_REVIEW' for row in result['cases'])
    assert result['false_ready_rate'] == {'numerator': 0, 'denominator': unsafe, 'rate': 0}
    assert result['correct_evidence_request_rate']['numerator'] == result['correct_evidence_request_rate']['denominator']
    assert result['correct_evidence_request_rate']['denominator'] > 0
    assert result['field_reading_accuracy']['rate'] is None
    assert result['llm_calls'] == 0


def test_holdout_refuses_equipment_group_leakage(tmp_path):
    labels, truth = tmp_path / 'cases.csv', tmp_path / 'truth.json'
    labels.write_text('photo,gate,expected_decision,expected_asset,notes,split,group\n'
                      'clear.jpg,receiving,HOLD_ADVISED,A,,dev,unit-a\n'
                      'glare.jpg,receiving,MORE_EVIDENCE_REQUIRED,,,holdout,unit-a\n')
    truth.write_text('{}')
    with pytest.raises(ValueError, match='spans dev and holdout'):
        evaluate_photos(labels, truth)
