from datetime import datetime, timezone
from pathlib import Path
from shutil import copytree

import pytest

from sitegate import project
from sitegate.schemas import Citation, FieldReading, ImageQuality, LocationEvidence, Observation, ObservationBundle


@pytest.fixture
def project_path(tmp_path):
    return copytree(Path(__file__).resolve().parents[1] / 'eval' / 'fictional_project', tmp_path / 'project')


@pytest.fixture
def records(project_path):
    return project.load(project_path)


@pytest.fixture
def bundle():
    def make(photo='unit.jpg', room='SITEGATE:R1', colocated=True, equipment=True, quality='usable', **changes):
        values = {'model': ('SRT3000XLI', None), 'manufacturer': ('Schneider Electric', None),
                  'serial': ('AX000123', None), 'voltage_v': ('230', 'V'), 'current_a': ('13.04', 'A'),
                  'power_kva': ('3000', 'VA'), 'power_kw': ('2700', 'W'), 'phase': ('1~', None),
                  'frequency_hz': ('50', 'Hz'), 'power_factor': ('0.9', None)}
        values.update(changes)
        frame = Observation(observation_id=photo, photo=photo, equipment_visible=equipment,
                            equipment_type='UPS' if equipment else None,
                            quality=ImageQuality(path=photo, width=1000, height=1000, sharpness=100,
                                                 glare_fraction=0, verdict=quality),
                            fields={name: FieldReading(name=name, value=pair[0] if pair else None,
                                                       unit=pair[1] if pair else None, legible=bool(pair),
                                                       agreement=1 if pair else 0, bbox=[100, 200, 300, 400])
                                    for name, pair in values.items()})
        locations = [LocationEvidence(room_id=room, method='qr', colocated=colocated,
                                      citation=Citation(kind='photo', source=photo, bbox=[400, 500, 600, 800]))] if room else []
        return ObservationBundle(bundle_id=photo, captured_at=datetime.now(timezone.utc), source_kind='photo',
                                 observations=[frame], location_evidence=locations)
    return make
