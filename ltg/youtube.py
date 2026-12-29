"""Private YouTube uploads using an operator-provided authorized-user binding."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile

from jsonschema import Draft202012Validator

NAME = 'google_youtube_upload'
SCOPES = ('https://www.googleapis.com/auth/youtube.upload',
          'https://www.googleapis.com/auth/youtube.readonly')
SCHEMA = {
    'type': 'object', 'additionalProperties': False, 'required': ['action'],
    'properties': {
        'action': {'enum': ['ready', 'upload', 'status']},
        'file': {'type': 'string', 'maxLength': 255,
                 'pattern': r'^[^./\\\x00-\x1f][^/\\\x00-\x1f]*\.[mM][pP]4$'},
        'title': {'type': 'string', 'maxLength': 100, 'pattern': r'\S'},
        'description': {'type': 'string', 'maxLength': 5000},
        'synthetic_media': {'type': 'boolean', 'default': False},
        'privacy': {'const': 'private', 'default': 'private'},
        'job_id': {'type': 'string', 'pattern': '^[a-f0-9]{64}$', 'maxLength': 64},
    },
    'oneOf': [
        {'properties': {'action': {'const': 'ready'}}, 'maxProperties': 1},
        {'properties': {'action': {'const': 'upload'}, 'job_id': False}, 'required': ['file', 'title']},
        {'properties': {'action': {'const': 'status'}}, 'required': ['job_id'], 'maxProperties': 2},
    ],
}
VALIDATOR = Draft202012Validator(SCHEMA)
TOOLS = {NAME: {'name': NAME, 'inputSchema': SCHEMA, 'description': (
    'Check ready, upload a selected MP4 basename privately to the configured YouTube channel, '
    'or check status by job_id. Set synthetic_media for realistic altered content. Never resend uncertain jobs.')}}
GUIDES = {NAME: {
    'setup': ('Install the youtube extra and ffprobe. Enable YouTube Data API v3 and authorize '
              'youtube.upload and youtube.readonly. Set LTG_YOUTUBE_TOKEN_FILE to an owner-only '
              'Google authorized-user JSON file, LTG_YOUTUBE_CHANNEL_ID to the exact channel ID '
              'and LTG_YOUTUBE_UPLOAD_DIR to a dedicated folder. Use absolute paths. Run ready first.'),
    'example': {'action': 'upload', 'file': 'clip.mp4', 'title': 'Draft clip', 'privacy': 'private'},
    'result': ('Uploads wait for a receipt and check the video ID, channel and privacy. Use action '
               'status with job_id to recheck processing. If uncertain, check YouTube Studio before retrying.'),
    'limits': ('Private, not made for kids, no subscriber notifications. One insert per channel and '
               'file content while receipts remain under LTG_STATE_DIR (default ~/.local/state/ltg). '
               'Use a trusted local folder; no links, subdirectories or automatic OAuth sign-in.'),
}}


def _connect():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaIoBaseUpload

    token = Path(os.environ['LTG_YOUTUBE_TOKEN_FILE'])
    if not token.is_absolute() or token.is_symlink() or not token.is_file():
        raise ValueError
    if os.name == 'posix' and token.stat().st_mode & 0o077:
        raise ValueError
    credentials = Credentials.from_authorized_user_file(str(token), scopes=SCOPES)
    credentials.refresh(Request())
    if not set(SCOPES).issubset(credentials.granted_scopes or ()):
        raise ValueError
    return build('youtube', 'v3', credentials=credentials, cache_discovery=False), MediaIoBaseUpload


def _snapshot(folder, filename, target):
    source = folder / filename
    if (source.parent != folder or source.suffix.lower() != '.mp4' or ':' in filename
            or source.is_symlink() or not source.is_file()):
        raise ValueError
    digest = hashlib.sha256()
    if os.open in os.supports_dir_fd:
        directory = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fd = os.open(filename, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=directory)
        finally:
            os.close(directory)
    else:
        fd = os.open(source, os.O_RDONLY | getattr(os, 'O_BINARY', 0))
    with os.fdopen(fd, 'rb') as stream, target.open('xb') as output:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError
        header = stream.read(12)
        if header[4:8] != b'ftyp' or header[8:12] == b'qt  ':
            raise ValueError
        stream.seek(0)
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
            output.write(chunk)
    probe = subprocess.run(['ffprobe', '-v', 'error', '-protocol_whitelist', 'file', '-f', 'mov',
                            '-select_streams', 'V:0', '-show_entries', 'stream=codec_type',
                            '-of', 'csv=p=0', str(target)], capture_output=True, timeout=60, check=True)
    if probe.stdout.strip() != b'video':
        raise ValueError
    return digest.digest()


def _verify(api, channel, job, key):
    video_id = (job / 'receipt').read_text(encoding='ascii')
    if not re.fullmatch(r'[a-zA-Z0-9_-]{11}', video_id):
        raise ValueError
    video, = api.videos().list(part='snippet,status', id=video_id).execute()['items']
    state = video['status']['uploadStatus']
    if (video['id'] != video_id or video['snippet']['channelId'] != channel
            or video['status']['privacyStatus'] != 'private'
            or state not in ('uploaded', 'processed', 'failed', 'rejected', 'deleted')):
        raise ValueError
    return dict(ok=state in ('uploaded', 'processed'), verified=True, privacy='private',
                job_id=key, state=state, upload_status=state, video_id=video_id, channel_id=channel)


def _run(owner, channel, args, video=None, digest=None):
    api, media_upload = _connect()
    with api:
        mine = api.channels().list(part='id', mine=True).execute()
        if mine.get('nextPageToken') or [item['id'] for item in mine['items']] != [channel]:
            return dict(ok=False, error='OAuth must identify only the configured YouTube channel.')
        if args['action'] == 'ready':
            return dict(ok=True, channel_id=channel, upload_scope=True, privacy='private', folder_ready=True)

        root = Path(os.environ.get('LTG_STATE_DIR', Path.home() / '.local/state/ltg'))
        key = args.get('job_id') or hashlib.sha256(channel.encode() + digest).hexdigest()
        job = root / 'youtube-jobs' / channel / key
        claim = hashlib.sha256(owner.encode()).hexdigest()
        new = False
        if video is not None:
            # Atomic across processes. Even a lost response must not trigger another insert.
            try:
                job.mkdir(mode=0o700, parents=True)
            except FileExistsError:
                pass
            else:
                (job / 'owner').write_text(claim, encoding='ascii')
                new = True
        if (job / 'owner').read_text(encoding='ascii') != claim:
            raise ValueError
        try:
            if new:
                body = {'snippet': {'title': args['title'], 'description': args.get('description', '')},
                        'status': {'privacyStatus': 'private', 'selfDeclaredMadeForKids': False,
                                   'containsSyntheticMedia': args.get('synthetic_media', False)}}
                with video.open('rb') as stream:
                    media = media_upload(stream, mimetype='video/mp4', chunksize=8 * 1024 * 1024, resumable=True)
                    result = api.videos().insert(part='snippet,status', body=body, media_body=media,
                                                 notifySubscribers=False).execute()
                    (job / 'receipt').write_text(result['id'], encoding='ascii')
            return _verify(api, channel, job, key)
        except Exception:
            return dict(ok=False, state='uncertain', job_id=key, error='Check YouTube Studio. Do not resend.')


def call(owner, name, args):
    if not isinstance(owner, str) or not owner.strip() or name != NAME or not VALIDATOR.is_valid(args):
        return dict(ok=False, error='Invalid owner, tool or arguments.')
    try:
        channel = os.environ['LTG_YOUTUBE_CHANNEL_ID']
        if not re.fullmatch(r'UC[A-Za-z0-9_-]{22}', channel):
            raise ValueError
        if args['action'] == 'status':
            return _run(owner, channel, args)
        folder = Path(os.environ['LTG_YOUTUBE_UPLOAD_DIR'])
        if (not folder.is_absolute() or folder.is_symlink() or not folder.is_dir()
                or not os.access(folder, os.R_OK | os.X_OK)):
            raise ValueError
        if not shutil.which('ffprobe'):
            return dict(ok=False, error='Install ffprobe to validate MP4 video.')
        if args['action'] == 'ready':
            return _run(owner, channel, args)
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / 'video.mp4'
            digest = _snapshot(folder, args['file'], video)
            return _run(owner, channel, args, video, digest)
    except ImportError:
        return dict(ok=False, error='Install the youtube extra.')
    except Exception:
        # SDK exceptions may contain OAuth, request or filesystem details.
        return dict(ok=False, error='Check YouTube configuration, OAuth grant, MP4, ffprobe or job ownership.')
