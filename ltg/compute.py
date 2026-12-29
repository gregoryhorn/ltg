"""Portable Ollama and OpenAI-compatible image adapters. See GUIDES for configuration."""
import http.client
import json
import os
import threading
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator

from . import compute_images


def _spec(name, description, required=(), **properties):
    schema = dict(type='object', properties=properties, required=list(required), additionalProperties=False)
    return dict(name=name, description=description, inputSchema=schema)


_PROVIDER = dict(type='string', enum=['auto', 'local', 'qwen', 'openai'], default='auto')
TOOLS = {spec['name']: spec for spec in (
    _spec('model-switcher', 'List or inspect Ollama models. Change residency only on explicit request with an exact listed ID. Switch may interrupt work.',
          ('action',), host=dict(type='string', pattern='^[a-z][a-z0-9_]{0,31}$', default='local'),
          action=dict(type='string', enum=['list', 'status', 'verify', 'load', 'switch', 'unload']),
          model=dict(type='string', minLength=1, maxLength=256)),
    _spec('image_status', 'Check image route configuration without generating an image.', provider=_PROVIDER),
    _spec('image_generate', 'Queue one image. Auto prefers configured local generation. Poll image_job; never repeat an uncertain submission.',
          ('prompt',), provider=_PROVIDER, prompt=dict(type='string', minLength=3, maxLength=8000, pattern=r'\S'),
          aspect_ratio=dict(type='string', enum=list(compute_images.SIZES), default='landscape')),
    _spec('image_job', 'Read your image generation job and retrieve its output.', ('job_id',),
          job_id=dict(type='string', pattern='^[a-f0-9]{32}$', maxLength=32)),
)}
TOOLS['model-switcher']['inputSchema'].update({
    'if': {'properties': {'action': {'enum': ['list', 'status']}}},
    'then': {'not': {'required': ['model']}}, 'else': {'required': ['model']},
})

_IMAGE_SETUP = ('Set LTG_IMAGE_BASE_URL (include /v1), LTG_IMAGE_MODEL and optional LTG_IMAGE_API_KEY '
                'for an OpenAI-compatible endpoint. For local generation use LTG_LOCAL_IMAGE_BASE_URL, '
                'LTG_LOCAL_IMAGE_MODEL and optional LTG_LOCAL_IMAGE_API_KEY. Use HTTPS outside loopback. '
                'Auto selects local if configured, otherwise openai. qwen aliases the local endpoint.')
GUIDES = {
    'model-switcher': dict(
        setup='Set LTG_OLLAMA_URL to the Ollama root (default http://127.0.0.1:11434), optionally LTG_OLLAMA_API_KEY. For host lab use LTG_OLLAMA_LAB_URL and optional LTG_OLLAMA_LAB_API_KEY.',
        example={'action': 'list', 'host': 'local'},
        result='List returns models with IDs. Status returns loaded IDs; verify checks residency. Mutations recheck status.',
        limits='Installed IDs only. Load requests five minutes of residency. Switch unloads a single prior model first and refuses ambiguous targets. A failed switch can leave no model loaded. Check status before retrying.'),
    'image_status': dict(setup=_IMAGE_SETUP, example={'provider': 'auto'},
                         result='Selected provider and model, or a configuration error.',
                         limits='Configuration only; does not probe service availability or GPU load.'),
    'image_generate': dict(setup=_IMAGE_SETUP, example={'prompt': 'A sailboat in mist', 'aspect_ratio': 'square'},
                           result='Job ID to pass to image_job. Identical requests by the same owner reuse a job for 24 hours.',
                           limits='One POST to /images/generations; no fallback or retries. Sizes: square 1024x1024, landscape 1536x1024, portrait 1024x1536. Keep the gateway running while queued.'),
    'image_job': dict(setup='Use the same owner and job_id returned by image_generate. Set LTG_STATE_DIR for private SQLite storage (default ~/.local/state/ltg).',
                      example={'job_id': '0' * 32}, result='Running, completed with a PNG (png, base64) or image URL, or an error.',
                      limits='Jobs expire after 24 hours and are pruned on submission. URLs may expire sooner. Response limit 32 MiB. Do not resubmit if dispatch_unknown.'),
}


def endpoint(prefix, default=''):
    url = os.getenv(prefix + '_BASE_URL' if prefix.endswith('_IMAGE') else prefix + '_URL', default).rstrip('/')
    parts = urlsplit(url)
    if (parts.scheme not in ('http', 'https') or not parts.hostname or parts.username is not None
            or parts.query or parts.fragment or parts.port == 0 or not url.isprintable()):
        raise ValueError('Invalid endpoint')
    return url, os.getenv(prefix + '_API_KEY')


def request(target, path, payload=None):
    """Only operator-configured destinations. Never follow redirects or retry a POST."""
    url, key = target
    parts = urlsplit(url)
    connection = http.client.HTTPSConnection if parts.scheme == 'https' else http.client.HTTPConnection
    conn = connection(parts.hostname, parts.port, timeout=420 if payload else 10)
    headers = {'Accept': 'application/json'}
    if key:
        headers['Authorization'] = 'Bearer ' + key
    try:
        if payload is None:
            conn.request('GET', parts.path + path, headers=headers)
        else:
            headers['Content-Type'] = 'application/json'
            conn.request('POST', parts.path + path, json.dumps(payload), headers)
        response = conn.getresponse()
        if response.status != 200:
            raise OSError('Endpoint failed')
        limit = 32 * 1024 * 1024
        raw = response.read(limit + 1)
        if len(raw) > limit:
            raise ValueError('Response too large')
        data = json.loads(raw)
        if not isinstance(data, dict) or 'error' in data:
            raise ValueError('Invalid response')
        return data
    finally:
        conn.close()


_CHANGE = threading.Lock()


def _models(host, action, model=None):
    if host == 'local':
        target = endpoint('LTG_OLLAMA', 'http://127.0.0.1:11434')
    else:
        target = endpoint('LTG_OLLAMA_' + host.upper())

    def ids(path):
        rows = request(target, path)['models']
        if not isinstance(rows, list):
            raise ValueError
        names = [row['name'] for row in rows]
        if not all(isinstance(n, str) and n.isprintable() and n.strip() == n and n for n in names):
            raise ValueError
        return names

    def change(name, duration):
        body = dict(model=name, stream=False, keep_alive=duration)
        if request(target, '/api/generate', body).get('done') is not True:
            raise ValueError
        return ids('/api/ps')

    if action == 'status':
        return dict(ok=True, loaded=ids('/api/ps'))
    installed = ids('/api/tags')
    if action == 'list':
        return dict(ok=True, models=[dict(id=n, name=n, installed=True) for n in installed])
    if model not in installed:
        return dict(ok=False, error='Unknown installed model. Use list.')
    if action == 'verify':
        loaded = ids('/api/ps')
        return dict(ok=model in loaded, ready=model in loaded, model=model, loaded=loaded)
    if not _CHANGE.acquire(blocking=False):
        return dict(ok=False, error='Another model change is running. Check status.')
    try:
        loaded = ids('/api/ps')
        if action == 'switch' and loaded and loaded != [model]:
            if len(loaded) != 1 or loaded[0] not in installed:
                return dict(ok=False, loaded=loaded, error='Cannot isolate the current model.')
            loaded = change(loaded[0], 0)
            if loaded:
                return dict(ok=False, loaded=loaded, error='Unload not confirmed. Check status.')
        want_loaded = action != 'unload'
        changed = (model in loaded) != want_loaded
        if changed:
            loaded = change(model, '5m' if want_loaded else 0)
        if (model in loaded) != want_loaded or (action == 'switch' and loaded != [model]):
            return dict(ok=False, error='Model change not confirmed. Check status.', loaded=loaded)
        return dict(ok=True, changed=changed, model=model, loaded=loaded)
    finally:
        _CHANGE.release()


def call(owner, name, args):
    if not isinstance(name, str) or name not in TOOLS or not Draft202012Validator(TOOLS[name]['inputSchema']).is_valid(args):
        return dict(ok=False, error='invalid_arguments')
    if name == 'model-switcher':
        host, action = args.get('host', 'local'), args['action']
        try:
            result = _models(host, action, args.get('model'))
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, RecursionError):
            result = dict(ok=False, error='Check Ollama configuration and status before retrying.')
        return dict(result, host=host, action=action)
    if not isinstance(owner, str) or not owner.strip():
        return dict(ok=False, error='Missing job owner.')
    return compute_images.dispatch(owner, name, args, endpoint, request)
