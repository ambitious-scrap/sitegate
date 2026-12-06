from datetime import datetime, timezone

import cv2
import numpy as np
import pytest
from pydantic import ValidationError

from sitegate import perception, quality
from sitegate.schemas import ObservationBundle, RunMeta


def read(value='240', unit='V', box=None):
    return {'fields': [{'name': 'voltage_v', 'value': value, 'unit': unit, 'legible': True, 'box_2d': box}]}


def test_crop_box_uses_original_coordinates():
    result = perception._vote([read(), {}, read(box=[10, 20, 700, 750])], (100, 200, 300, 400), (1000, 1000))['voltage_v']
    assert result.legible and result.value == '240'
    assert result.bbox == [102, 204, 240, 350]


@pytest.mark.parametrize('dissent', [read('220'), read(unit='kV')])
def test_majority_cannot_override_conflicting_reading(dissent):
    first = read(box=[10, 20, 700, 750])
    reading = perception._vote([first, first, dissent], None, (1000, 1000))['voltage_v']
    assert reading.value is None and not reading.legible


def test_tag_only_image_is_not_colocated(tmp_path, monkeypatch):
    import qrcode

    photo = tmp_path / 'tag.png'
    qrcode.make('ROOM:R1').save(photo)
    monkeypatch.setattr(perception, '_cached_read', lambda *_: {})
    bundle = perception.read_photo(photo, 'frame', RunMeta())
    assert bundle.location_evidence[0].room_id == 'R1'
    assert not bundle.location_evidence[0].colocated


def test_unprefixed_qr_is_not_location_evidence(tmp_path, monkeypatch):
    import qrcode

    photo = tmp_path / 'bare.png'
    qrcode.make('R1').save(photo)
    monkeypatch.setattr(perception, '_cached_read', lambda *_: {'single_equipment_visible': True})
    assert not perception.read_photo(photo, 'bare', RunMeta()).location_evidence


def test_replay_never_calls_provider(tmp_path, monkeypatch):
    monkeypatch.setenv('SITEGATE_MODE', 'replay')
    monkeypatch.setattr(perception, 'CACHE_DIR', tmp_path)
    with pytest.raises(RuntimeError, match='no cached read'):
        perception._cached_read('original', b'no-cache', RunMeta(), lambda: pytest.fail('provider called'))


def test_optics_localizes_glare_and_refuses_invalid_crop():
    image = np.zeros((600, 900, 3), dtype=np.uint8)
    image[:200, -270:] = 255
    assert quality.assess_image(image, 'optics').glare_side == 'upper-right'
    with pytest.raises(ValueError, match='invalid normalized'):
        quality.crop_box(image, [500, 500, 100, 100])


def test_unsupported_bundle_kind_rejected():
    with pytest.raises(ValidationError):
        ObservationBundle(bundle_id='x', captured_at=datetime.now(timezone.utc), source_kind='unsupported')
