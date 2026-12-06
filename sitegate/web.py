"""Local-only browser interface for equipment inspection and cited evidence."""
from __future__ import annotations

import re
import os
import secrets
import shutil
import tempfile
from pathlib import Path

from anyio.to_thread import run_sync
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from google.genai.errors import APIError
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import engine
from .ledger import Ledger, state_root

WEB = Path(__file__).with_name('web_assets')
TOKEN = secrets.token_urlsafe()
MAX_FILES = 4
MAX_BYTES = 12 * 1024 * 1024
IMAGE_SUFFIXES = {'.jpg', '.jpeg', '.png', '.webp'}
DECISION_ID = re.compile(r'[a-f0-9]{32}')
CROP_NAME = re.compile(r'[a-f0-9]{24}\.jpg')
LABELS = {'READY_FOR_REVIEW': 'Ready for review', 'MORE_EVIDENCE_REQUIRED': 'More evidence required',
          'HOLD_ADVISED': 'Hold advised'}
CHECK_ORDER = {'FAIL': 0, 'UNKNOWN': 1, 'PASS': 2}

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost', '[::1]'])
app.mount('/assets', StaticFiles(directory=WEB / 'static'), name='assets')
views = Jinja2Templates(directory=WEB / 'templates')
views.env.filters['filename'] = lambda value: Path(value).name


@app.middleware('http')
async def local_headers(request: Request, call_next):
    length = request.headers.get('content-length', '')
    if request.method == 'POST' and length.isdecimal() and int(length) > MAX_FILES * MAX_BYTES + 65536:
        response = page(request, error='Choose up to four photos of 12 MB or less each.', status=413)
    else:
        response = await call_next(request)
    response.headers['Content-Security-Policy'] = (
        "default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'; "
        "form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


def page(request, *, record=None, error=None, status=200):
    checks = sorted(record.checks, key=lambda check: CHECK_ORDER[check.status.value]) if record else ()
    return views.TemplateResponse(request, 'inspection.html', {
        'record': record, 'error': error, 'token': TOKEN, 'labels': LABELS,
        'checks': checks, 'replay': os.environ.get('SITEGATE_MODE') == 'replay',
        'confidence_pct': int(record.confidence * 1000) / 10 if record else None,
    }, status_code=status)


@app.get('/', response_class=HTMLResponse)
async def index(request: Request):
    return page(request)


@app.get('/decision/{decision_id}', response_class=HTMLResponse)
async def report(request: Request, decision_id: str):
    if DECISION_ID.fullmatch(decision_id):
        try:
            record = await run_sync(Ledger().get, decision_id)
        except ValueError:
            pass
        else:
            return page(request, record=record)
    return page(request, error='That decision was not found in this project.', status=404)


@app.post('/inspect', response_class=HTMLResponse)
async def upload(request: Request):
    decision_id = None
    try:
        async with request.form(max_files=MAX_FILES, max_fields=4) as form:
            token = form.get('token')
            if not isinstance(token, str) or not token.isascii() or not secrets.compare_digest(token, TOKEN):
                return page(request, error='Reload the page before uploading photos.', status=403)
            if form.get('equipment_only') != 'yes':
                return page(request, error='Confirm the photos contain no people or confidential data.', status=400)
            gate = form.get('gate')
            decision_id = form.get('decision_id')
            files = form.getlist('photos')
            if gate not in ('pre_installation', 'receiving') or (decision_id and
                    (not isinstance(decision_id, str) or not DECISION_ID.fullmatch(decision_id))):
                return page(request, error='Select a valid inspection or start a new one.', status=400)
            if not files or any(not _valid_upload(file) for file in files):
                return await retry_page(request, decision_id,
                                        'Choose up to four JPG, PNG, or WebP photos, each 12 MB or less.', 400)
            result = await run_sync(_inspect_uploads, files, gate, decision_id)
    except HTTPException as error:
        return page(request, error='Invalid upload. Choose up to four photos.', status=error.status_code)
    except APIError as error:
        if error.code == 402:
            return await retry_page(request, decision_id,
                                    'Gemini rejected the request because prepaid credits are depleted. Fund the configured project or use a funded key, then select the photos again.', 502)
        return await retry_page(request, decision_id,
                                'Gemini could not read these photos. Check the quota and model configuration, then select the photos again.', 502)
    except (OSError, ValueError, RuntimeError) as error:
        return await retry_page(request, decision_id, str(error), 400)
    return RedirectResponse(request.url_for('report', decision_id=result.decision_id), status_code=303)


async def retry_page(request: Request, decision_id: str | None, error: str, status: int):
    record = None
    if decision_id:
        try:
            record = await run_sync(Ledger().get, decision_id)
        except ValueError:
            pass
    return page(request, record=record, error=error, status=status)


def _valid_upload(file):
    return (isinstance(file, UploadFile) and file.filename and file.size is not None
            and 0 < file.size <= MAX_BYTES and Path(file.filename).suffix.lower() in IMAGE_SUFFIXES)


def _inspect_uploads(files, gate, decision_id):
    parent = state_root() / 'uploads'
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=parent))
    try:
        paths = []
        for index, file in enumerate(files, 1):
            path = folder / f'photo-{index}{Path(file.filename).suffix.lower()}'
            with path.open('wb') as output:
                shutil.copyfileobj(file.file, output)
            paths.append(str(path))
        return engine.add_evidence(decision_id, paths) if decision_id else engine.inspect(paths, gate)
    except (OSError, ValueError, RuntimeError, APIError):
        shutil.rmtree(folder)
        raise


@app.get('/crops/{decision_id}/{filename}')
async def crop(decision_id: str, filename: str):
    if not (DECISION_ID.fullmatch(decision_id) and CROP_NAME.fullmatch(filename)):
        raise HTTPException(status_code=404)
    try:
        await run_sync(Ledger().get, decision_id)
    except ValueError as error:
        raise HTTPException(status_code=404) from error
    path = state_root() / 'crops' / decision_id / filename
    if not path.is_file():
        raise HTTPException(status_code=404)
    return FileResponse(path, media_type='image/jpeg')
