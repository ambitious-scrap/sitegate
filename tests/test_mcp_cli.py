import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
import qrcode
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from sitegate import perception, quality
from sitegate.schemas import RunMeta


@pytest.fixture
def replay(tmp_path, monkeypatch, project_path):
    cache = tmp_path / 'cache'
    photos = tmp_path / 'photos'
    photos.mkdir()
    settings = {'SITEGATE_PROJECT': str(project_path), 'SITEGATE_STATE': str(tmp_path / 'state'),
                'SITEGATE_PHOTO_DIRS': str(photos), 'SITEGATE_CACHE': str(cache), 'SITEGATE_MODEL': perception.MODEL}
    monkeypatch.delenv('SITEGATE_MODE', raising=False)
    monkeypatch.setattr(perception, 'CACHE_DIR', cache)

    def write_frame(name, serial):
        path = photos / name
        rng = np.random.default_rng(7 if serial else 9)
        img = rng.integers(55, 200, (700, 1000, 3), dtype=np.uint8)
        qr = qrcode.QRCode(box_size=5, border=4)
        qr.add_data('SITEGATE:R2')
        tag = np.asarray(qr.make_image().convert('RGB'))
        img[20:20+tag.shape[0], 20:20+tag.shape[1]] = tag
        cv2.imwrite(str(path), img)
        img = quality.load(path)
        values = {'manufacturer': ('Schneider Electric', None), 'model': ('SRT3000XLI', None),
                  'voltage_v': ('230', 'V'), 'phase': ('1', None), 'power_kva': ('3', 'kVA'), 'power_kw': ('2.7', 'kW')}
        if serial:
            values['serial'] = (serial, None)
        transcript = {'single_equipment_visible': True, 'equipment_type': 'UPS', 'fields': [
            {'name': field, 'value': value, 'unit': unit, 'legible': True, 'box_2d': [400, 400, 500, 650]}
            for field, (value, unit) in values.items()]}
        for view, frame in [('original', img), ('clahe', quality.clahe(img))]:
            perception._cached_read(view, quality.encode_jpeg(frame), RunMeta(),
                                    lambda: SimpleNamespace(read=lambda *_: transcript))
        return str(path)

    first, second = write_frame('unreadable.png', None), write_frame('retake.png', 'AX000123')
    settings['SITEGATE_MODE'] = 'replay'
    return settings, first, second


def test_mcp_can_retake_hold_and_revalidate(replay, project_path):
    env, first, second = replay

    async def run():
        params = StdioServerParameters(command=sys.executable, args=['-m', 'sitegate.server'], env=env)
        async with stdio_client(params) as (read, write), ClientSession(read, write) as client:
            await client.initialize()

            async def call(name, args=None):
                response = await client.call_tool(name, args, read_timeout_seconds=5)
                assert not response.is_error, response.content
                data = response.structured_content
                return data.get('result', data) if data is not None else json.loads(response.content[0].text)

            initial = await call('inspect_equipment', {'photo_paths': [first]})
            assert initial['decision'] == 'MORE_EVIDENCE_REQUIRED'
            evidence = await call('get_next_evidence', {'decision_id': initial['decision_id']})
            assert evidence[0]['kind'] == 'serial_closeup'
            result = await call('add_evidence', {'decision_id': initial['decision_id'], 'photo_paths': [second]})
            assert result['decision'] == 'HOLD_ADVISED' and result['asset']['asset_id'] == 'A'
            assert result['meta']['llm_calls'] == 0 and result['meta']['models'] == [perception.MODEL]
            room = next(row for row in result['checks'] if row['obligation']['check'] == 'assigned_room')
            assert room['evidence'][0]['source'] == second
            assert Path(room['evidence'][0]['crop_path']).is_file()
            assert (await call('get_decision_record', {'decision_id': initial['decision_id']}))['decision'] == 'MORE_EVIDENCE_REQUIRED'
            report = await call('assess_impact', {'asset_id': 'A', 'delay_days': 4})
            assert report['project_finish_slip_days'] == 2
            path = project_path / 'equipment_register.csv'
            path.write_text(path.read_text().replace(',R1,L1,', ',R2,L1,'))
            revalidated = await call('revalidate_decisions')
            assert {item['decision_id'] for item in revalidated} == {initial['decision_id'], result['decision_id']}

    asyncio.run(run())


def test_cli_runs_replay_and_exports_real_room_tags(replay, tmp_path):
    env, _, photo = replay

    def cli(*args):
        run = subprocess.run([sys.executable, '-m', 'sitegate.cli', *args], env={**os.environ, **env},
                             capture_output=True, text=True, timeout=5, check=True)
        return json.loads(run.stdout)

    result = cli('inspect', photo, '--gate', 'receiving')
    assert result['decision'] == 'HOLD_ADVISED' and result['meta']['est_cost_usd'] == 0
    tags = cli('tags', '--out', str(tmp_path / 'tags'))
    assert {quality.decode_qr(quality.load(path))[0]['text'] for path in tags['tags']} == {'SITEGATE:R1', 'SITEGATE:R2'}


def test_web_upload_replay_shows_crops_and_blocks_without_consent(replay, monkeypatch):
    import re
    from fastapi.testclient import TestClient
    from sitegate.web import app

    env, first, second = replay
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    with TestClient(app, base_url='http://localhost') as browser:
        token = re.search(r'name="token" value="([^"]+)"', browser.get('/').text)[1]
        form = {'token': token, 'gate': 'pre_installation'}
        with open(first, 'rb') as payload:
            refused = browser.post('/inspect', data=form, files={'photos': ('fixture.png', payload, 'image/png')})
        assert refused.status_code == 400 and 'Confirm the photos contain no people' in refused.text
        form['equipment_only'] = 'yes'
        with open(first, 'rb') as payload:
            initial = browser.post('/inspect', data=form, files={'photos': ('fixture.png', payload, 'image/png')})
        assert initial.status_code == 200 and 'More evidence required' in initial.text
        form['decision_id'] = initial.url.path.rsplit('/', 1)[-1]
        with open(second, 'rb') as payload:
            result = browser.post('/inspect', data=form, files={'photos': ('retake.png', payload, 'image/png')})
        assert result.status_code == 200 and 'Hold advised' in result.text
        assert result.text.index('Equipment is in its assigned room') < result.text.index('Serial matches the register')
        assert 'No new vision calls in this run' in result.text
        assert 'equipment_register.csv' in result.text and 'Schedule impact' in result.text
        image_url = re.search(r'<img[^>]+src="([^"]+)"', result.text)[1]
        crop = browser.get(image_url)
        assert crop.status_code == 200 and crop.headers['content-type'] == 'image/jpeg' and crop.content[:2] == b'\xff\xd8'

        from google.genai.errors import ClientError

        def reject_for_billing(*_):
            raise ClientError(402, {'error': {'message': 'fixture billing rejection'}}, None)

        monkeypatch.setenv('SITEGATE_MODE', 'live')
        monkeypatch.setattr(perception, 'CACHE_DIR', Path(env['SITEGATE_CACHE']) / 'uncached')
        monkeypatch.setattr(perception, 'GeminiReader', lambda: SimpleNamespace(read=reject_for_billing))
        with open(second, 'rb') as payload:
            failed = browser.post('/inspect', data=form, files={'photos': ('retake.png', payload, 'image/png')})
        assert failed.status_code == 502 and 'prepaid credits are depleted' in failed.text
        assert 'More evidence required' in failed.text
        assert f'name="decision_id" value="{form["decision_id"]}"' in failed.text
