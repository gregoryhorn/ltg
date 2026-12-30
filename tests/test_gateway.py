import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import aiohttp
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from ltg.cli import catalog, invoke, select
from ltg import web
from ltg.reference import render


class Gateway(unittest.IsolatedAsyncioTestCase):
    async def test_extract_reports_fixable_setup_and_source_errors(self):
        enabled = select(catalog(), 'web-extract')
        args = {'url': 'https://docs.python.org/3/library/pathlib.html'}
        for failure, message in [(ImportError(), 'extract extra'), (TimeoutError(), 'in time'),
                                 (aiohttp.ClientResponseError(None, (), status=404), 'HTTP error')]:
            with self.subTest(failure=type(failure).__name__), patch.object(web, 'extract', side_effect=failure):
                result = await invoke(enabled, 'web-extract', args)
                self.assertFalse(result['ok'])
                self.assertIn(message, result['error'])
                if isinstance(failure, aiohttp.ClientResponseError):
                    self.assertEqual(result['status'], 404)

    def test_individual_tools_and_guides(self):
        entries = catalog()
        manual = render(entries)
        for name in entries:
            self.assertEqual(list(select(entries, name)), [name])
            self.assertIn('## ' + name + '\n', manual)
        with self.assertRaises(ValueError):
            select(entries, 'gateway_status,typo')

    async def test_stdio(self):
        with tempfile.TemporaryDirectory() as tmp:
            for config, expected in [('', []), ('gateway_status', ['gateway_status']),
                                     ('@core', ['gateway_status', 'gateway_usage'])]:
                server = StdioServerParameters(command=sys.executable, args=['-m','ltg.cli','serve'],
                    env={'LTG_STATE':tmp, 'LTG_ENABLE':config})
                async with stdio_client(server) as pipes, ClientSession(*pipes) as client:
                    await client.initialize()
                    self.assertEqual(sorted(t.name for t in (await client.list_tools()).tools), expected)
                    self.assertTrue((await client.call_tool('google_drive', {'action':'recent'})).isError)
                    result = await client.call_tool('gateway_status', {})
                    self.assertEqual(result.isError, not expected)
                    if expected:
                        self.assertEqual(json.loads(result.content[0].text)['enabled'], expected)
                    if 'gateway_usage' not in expected:
                        self.assertFalse((Path(tmp) / 'usage.db').exists())
                    else:
                        self.assertTrue((await client.call_tool('gateway_status', {'bad':1})).isError)
                        stats = await client.call_tool('gateway_usage', {})
                        self.assertEqual(json.loads(stats.content[0].text)['usage'][0]['failures'], 1)
