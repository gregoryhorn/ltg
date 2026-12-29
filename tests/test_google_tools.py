import subprocess
import unittest
from unittest.mock import patch


class GoogleTools(unittest.TestCase):
    def test_catalog(self):
        from ltg.google_tools import TOOLS
        self.assertEqual(set(TOOLS), {'google_gmail', 'google_calendar', 'google_drive', 'google_youtube'})
        for name, tool in TOOLS.items():
            self.assertEqual(name, tool['name'])
            self.assertEqual(tool['annotations']['readOnlyHint'], name == 'google_youtube')
            self.assertFalse(tool['inputSchema']['additionalProperties'])

    @patch('ltg.google_tools.subprocess.run')
    def test_native_actions(self, run):
        from ltg import google_tools as g
        for service, action, params in [('gmail', 'send_message', {'to':['a@example.org'], 'body':'first\nsecond'}),
                                        ('calendar', 'delete_event', {'eventId':'event'}),
                                        ('drive', 'share_file', {'fileId':'file', 'role':'reader','emailAddress':'a@example.org'})]:
            name='google_'+service
            self.assertTrue(g.call('hermes',name,dict(action=action,params=params,preview=True))['preview'])
            self.assertFalse(g.call('hermes',name,dict(action=action,params={**params,'oauth_token':'x'}))['ok'])
        self.assertFalse(g.call('hermes','google_drive',dict(action='create_file', params={'title':'x','filePath':'../x'}))['ok'])
        run.assert_not_called()
        run.return_value = subprocess.CompletedProcess([], 0, b'{}')
        g.call('hermes','google_gmail',dict(action='create_draft', params={'to':['a@example.org','b@example.org'],'subject':'--help'}))
        self.assertEqual(run.call_args.args[0][1:], ['gmail','create_draft','--to=a@example.org','--to=b@example.org','--subject=--help'])

    @patch('ltg.google_tools.subprocess.run')
    def test_bound_reads(self, run):
        from ltg import google_tools as g
        run.return_value = subprocess.CompletedProcess([], 0, b'{}')
        result = g.call('hermes', 'google_gmail', {'action': 'search', 'query': '--oauth_token=x'})
        self.assertEqual(result, {'ok': True, 'data': {}})
        argv = run.call_args.args[0]
        self.assertEqual(argv[1:], ['gmail', 'search_threads', '--query=--oauth_token=x', '--pageSize=5'])
        self.assertEqual(run.call_args.kwargs['env']['XDG_CONFIG_HOME'], str(g.CONFIG))
        self.assertNotIn('BWS_ACCESS_TOKEN', run.call_args.kwargs['env'])
        run.return_value.stdout = b'{"id":"7nT7JGZMbtM"}\n'
        result = g.call('codex', 'google_youtube', {'action': 'search', 'query': 'NASA', 'limit': 1})
        self.assertEqual(result['data'], [{'id': '7nT7JGZMbtM'}])
        self.assertEqual(run.call_args.args[0][-2:], ['--', 'ytsearch1:NASA'])

    @patch('ltg.google_tools.subprocess.run')
    def test_closed_routes(self, run):
        from ltg import google_tools as g
        for service, args in [('gmail', {'action': 'send'}), ('gmail', {'action': 'thread'}),
                              ('drive', {'action': 'read', 'id': '../secret'}),
                              ('drive', {'action': 'recent', 'limit': True}),
                              ('drive', {'action': 'recent', 'query': 'x'}),
                              ('calendar', {'action': 'events', 'start': '2026-01-01'}),
                              ('youtube', {'action': 'video', 'id': 'https://example.org'}),
                              ('youtube', {'action': 'search', 'query': 'x', 'command': 'id'})]:
            self.assertFalse(g.call('hermes', 'google_' + service, args)['ok'])
        run.assert_not_called()

    @patch('ltg.google_tools.subprocess.run')
    def test_errors_are_private(self, run):
        from ltg import google_tools as g
        for output in [b'private', b'{"isError":true,"content":"private"}']:
            run.return_value = subprocess.CompletedProcess([], 0, output)
            result = g.call('hermes', 'google_drive', {'action': 'recent'})
            self.assertFalse(result['ok'])
            self.assertNotIn('private', str(result))
