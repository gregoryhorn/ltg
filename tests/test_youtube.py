import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, Mock, patch

from jsonschema import Draft202012Validator

from ltg import youtube as yt


class YouTubeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.folder = root / 'inbox'
        self.folder.mkdir()
        self.state = root / 'state'
        self.channel = 'UC' + 'a' * 22
        self.enterContext(patch.dict(os.environ, {
            'LTG_YOUTUBE_CHANNEL_ID': self.channel,
            'LTG_YOUTUBE_TOKEN_FILE': str(root / 'token.json'),
            'LTG_YOUTUBE_UPLOAD_DIR': str(self.folder),
            'LTG_STATE_DIR': str(self.state),
        }))
        self.api = MagicMock()
        self.connect = self.enterContext(patch.object(yt, '_connect', return_value=(self.api, Mock())))
        self.channels = self.api.channels().list().execute
        self.channels.return_value = {'items': [{'id': self.channel}]}
        self.insert = self.api.videos().insert
        self.video = 'V1234567890'
        self.insert.return_value.execute.return_value = {'id': self.video}
        self.record = {'id': self.video, 'snippet': {'channelId': self.channel},
                       'status': {'privacyStatus': 'private', 'uploadStatus': 'processed'}}
        self.lookup = self.api.videos().list().execute
        self.lookup.return_value = {'items': [self.record]}
        self.clip = self.folder / 'clip.mp4'

    def make_video(self):
        if not all(map(shutil.which, ('ffmpeg', 'ffprobe'))):
            self.skipTest('requires ffmpeg and ffprobe')
        subprocess.run(['ffmpeg', '-loglevel', 'error', '-f', 'lavfi', '-i',
                        'color=size=32x32', '-frames:v', '1', '-c:v', 'mpeg4', str(self.clip)], check=True)

    def invoke(self, action='upload', owner='tester', **kwargs):
        args = {'file': 'clip.mp4', 'title': 'Clip'} if action == 'upload' else {}
        return yt.call(owner, 'google_youtube_upload', dict(args, action=action, **kwargs))

    def test_guide_and_readiness(self):
        self.assertEqual(yt.TOOLS.keys(), yt.GUIDES.keys())
        guide = yt.GUIDES[yt.NAME]
        for key in ('setup', 'result', 'limits'):
            self.assertTrue(guide[key].strip())
        Draft202012Validator(yt.TOOLS[yt.NAME]['inputSchema']).validate(guide['example'])
        with patch.object(shutil, 'which', return_value='ffprobe'):
            self.assertTrue(self.invoke('ready')['ok'])
        with patch.object(shutil, 'which', return_value=None):
            self.assertFalse(self.invoke('ready')['ok'])
        self.assertFalse(self.state.exists())
        self.insert.assert_not_called()

    def test_private_upload_and_owner_scoped_status(self):
        self.make_video()
        result = self.invoke(synthetic_media=True)
        self.assertTrue(result['verified'])
        self.assertEqual(result['video_id'], self.video)
        request = self.insert.call_args.kwargs
        self.assertFalse(request['notifySubscribers'])
        self.assertEqual(request['body']['status']['privacyStatus'], 'private')
        self.assertTrue(request['body']['status']['containsSyntheticMedia'])
        job = result['job_id']
        self.assertFalse(self.invoke('status', owner='other', job_id=job)['ok'])
        self.record['status']['privacyStatus'] = 'public'
        self.assertEqual(self.invoke('status', job_id=job)['state'], 'uncertain')
        self.insert.assert_called_once()

    def test_no_replay_after_timeout(self):
        self.make_video()
        self.insert.return_value.execute.side_effect = TimeoutError('sensitive')
        first = self.invoke()
        self.assertEqual(first['state'], 'uncertain')
        self.assertNotIn('sensitive', str(first))
        shutil.copyfile(self.clip, self.folder / 'copy.mp4')
        self.assertEqual(self.invoke(file='copy.mp4')['job_id'], first['job_id'])
        self.assertFalse(self.invoke(owner='other')['ok'])
        self.insert.assert_called_once()

    def test_channel_must_be_configured_and_match_unambiguously(self):
        self.make_video()
        for items in ([], [{'id': 'other'}], [{'id': self.channel}, {'id': 'other'}]):
            self.channels.return_value = {'items': items}
            self.assertFalse(self.invoke()['ok'])
        del os.environ['LTG_YOUTUBE_CHANNEL_ID']
        self.assertFalse(self.invoke('ready')['ok'])
        self.insert.assert_not_called()

    def test_scope_and_arguments(self):
        self.clip.write_bytes(b'not a video')
        (self.folder / 'link.mp4').symlink_to(self.clip)
        for file in ('../clip.mp4', str(self.clip), 'link.mp4', 'bad.mov', 'missing.mp4', 'clip.mp4'):
            self.assertFalse(self.invoke(file=file)['ok'])
        for args in ({'privacy': 'public'}, {'privacy': 'unlisted'}, {'token': 'x'}, {'owner': ''}):
            self.assertFalse(self.invoke(**args)['ok'])
        self.connect.assert_not_called()
