"""Owner-scoped image jobs. Reserve before dispatch, even across gateway restarts."""
import base64
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import threading
import time
from urllib.parse import urlsplit
import uuid

SIZES = {'square': '1024x1024', 'landscape': '1536x1024', 'portrait': '1024x1536'}
_DAY = 86400


def _route(provider, endpoint):
    if provider == 'auto':
        provider = 'local' if any(os.getenv('LTG_LOCAL_IMAGE_' + field) for field in ('BASE_URL', 'MODEL')) else 'openai'
    prefix = 'LTG_IMAGE' if provider == 'openai' else 'LTG_LOCAL_IMAGE'
    target = endpoint(prefix)
    model = os.getenv(prefix + '_MODEL', '').strip()
    if not model:
        raise ValueError
    return dict(ok=True, provider=provider, model=model), target


def _db(path):
    db = sqlite3.connect(path, isolation_level=None)
    try:
        db.execute('CREATE TABLE IF NOT EXISTS jobs (owner TEXT, key TEXT, jid TEXT UNIQUE, '
                   'created REAL, result TEXT, PRIMARY KEY(owner,key))')
        return db
    except sqlite3.Error:
        db.close()
        raise


def _lookup(db, owner, *, key=None, jid=None):
    now = time.time()
    row = db.execute('SELECT created,result FROM jobs WHERE owner=? AND (key=? OR jid=?) AND created>?',
                     (owner, key, jid, now - _DAY)).fetchone()
    if not row:
        return None
    created, raw = row
    job = json.loads(raw)
    if job['status'] == 'running' and now - created > 450:
        job.update(ok=False, status='dispatch_unknown', error='Outcome unknown. Do not resubmit.')
    return job


def _output(reply):
    item = reply['data'][0]
    if 'b64_json' in item:
        encoded = item['b64_json']
        if not base64.b64decode(encoded, validate=True).startswith(b'\x89PNG\r\n\x1a\n'):
            raise ValueError
        return dict(png=encoded)
    image = item['url']
    parts = urlsplit(image)
    if parts.scheme not in ('http', 'https') or not parts.hostname or parts.username is not None or not image.isprintable():
        raise ValueError
    return dict(image=image)


def _generate(path, job, request, target, body):
    try:
        reply = request(target, '/images/generations', body)
        result = dict(job, status='completed', **_output(reply))
    except Exception:
        # Provider errors may include prompts or credentials. Never repeat a POST.
        result = dict(job, ok=False, status='dispatch_unknown', error='Outcome unknown. Do not resubmit.')
    try:
        with closing(_db(path)) as db:
            db.execute('UPDATE jobs SET result=? WHERE jid=?', (json.dumps(result), job['job_id']))
    except sqlite3.Error:
        pass  # The original reservation will age into dispatch_unknown.


def dispatch(owner, name, args, endpoint, request):
    provider = args.get('provider', 'auto')
    if name != 'image_job':
        try:
            route, target = _route(provider, endpoint)
        except ValueError:
            return dict(ok=False, status='unavailable', error='Configure the selected image base URL and model.')
        if name == 'image_status':
            return dict(route, status='configured')
    try:
        directory = Path(os.getenv('LTG_STATE_DIR') or Path.home() / '.local/state/ltg').expanduser()
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = directory / 'image-jobs.sqlite3'
        with closing(_db(path)) as db:
            if name == 'image_job':
                return _lookup(db, owner, jid=args['job_id']) or dict(
                    ok=False, status='not_found', error='Unknown or expired job.')
            size = SIZES[args.get('aspect_ratio', 'landscape')]
            body = dict(prompt=args['prompt'], model=route['model'], size=size, n=1)
            # Deduplicate auto even if the configured route changes mid-job.
            key = hashlib.sha256(json.dumps([provider, args['prompt'], size]).encode()).hexdigest()
            job = dict(route, status='running', job_id=uuid.uuid4().hex)
            now = time.time()
            db.execute('DELETE FROM jobs WHERE created<=?', (now - _DAY,))
            inserted = db.execute('INSERT OR IGNORE INTO jobs VALUES (?,?,?,?,?)',
                                  (owner, key, job['job_id'], now, json.dumps(job)))
            if not inserted.rowcount:
                return _lookup(db, owner, key=key) or dict(ok=False, error='Job unavailable. Do not resubmit.')
        threading.Thread(target=_generate, args=(path, job, request, target, body), daemon=True).start()
        return dict(job, status='queued')
    except (OSError, sqlite3.Error, RuntimeError, ValueError):
        return dict(ok=False, error='Image job storage or worker unavailable. Check LTG_STATE_DIR before retrying.')
