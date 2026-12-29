"""Offline adapter tests; no installed models or credentials required."""
import json
import os
import tempfile
import time
import unittest
from unittest.mock import patch

from jsonschema import Draft202012Validator
from ltg import compute
from ltg.compute import request as original_request


class ComputeTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        env = patch.dict(os.environ, {
            'LTG_STATE_DIR': root.name,
            'LTG_OLLAMA_URL': 'http://ollama.invalid',
            'LTG_IMAGE_BASE_URL': 'https://images.invalid/v1/',
            'LTG_IMAGE_MODEL': 'remote',
            'LTG_LOCAL_IMAGE_BASE_URL': 'http://local.invalid/v1',
            'LTG_LOCAL_IMAGE_MODEL': 'local-art',
        }, clear=True)
        env.start()
        self.addCleanup(env.stop)
        mock = patch('ltg.compute.request')
        self.request = mock.start()
        self.addCleanup(mock.stop)

    def test_contract(self):
        self.assertEqual(set(compute.TOOLS), {'model-switcher', 'image_status', 'image_generate', 'image_job'})
        self.assertEqual(compute.GUIDES.keys(), compute.TOOLS.keys())
        for name, spec in compute.TOOLS.items():
            self.assertEqual(name, spec['name'])
            Draft202012Validator.check_schema(spec['inputSchema'])
            guide = compute.GUIDES[name]
            Draft202012Validator(spec['inputSchema']).validate(guide['example'])
            for key in ('setup', 'result', 'limits'):
                self.assertTrue(guide[key].strip())
            self.assertFalse(compute.call('a', name, {'url': 'http://other.invalid'})['ok'])
        self.request.assert_not_called()

    def model(self, action, **args):
        return compute.call('a', 'model-switcher', dict(action=action, **args))

    def test_switch_verifies_before_and_after(self):
        old, new = {'name': 'old:latest'}, {'name': 'new:latest'}
        self.request.side_effect = [{'models': [old, new]}, {'models': [old]},
                                    {'done': True}, {'models': []}, {'done': True}, {'models': [new]}]
        result = self.model('switch', model=new['name'])
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['loaded'], [new['name']])
        posts = [c.args[2] for c in self.request.call_args_list if len(c.args) > 2]
        self.assertEqual([(p['model'], p['keep_alive']) for p in posts],
                         [('old:latest', 0), ('new:latest', '5m')])

    def test_unknown_model_and_host_never_mutate(self):
        self.request.return_value = {'models': [{'name': 'exact:tag'}]}
        self.assertFalse(self.model('load', host='other', model='exact:tag')['ok'])
        self.assertFalse(self.model('unload')['ok'])
        self.request.assert_not_called()
        self.assertFalse(self.model('load', model='exact')['ok'])
        self.assertEqual(self.request.call_count, 1)
        self.assertEqual(self.request.call_args.args[1], '/api/tags')

    def poll(self, job):
        for _ in range(200):
            result = compute.call('a', 'image_job', {'job_id': job['job_id']})
            if result['status'] != 'running':
                return result
            time.sleep(.01)
        self.fail('worker did not finish')

    def test_local_job_and_owner_scope(self):
        self.request.return_value = {'data': [{'url': 'https://images.invalid/example.png'}]}
        args = {'prompt': 'A blue sail', 'aspect_ratio': 'square'}
        job = compute.call('a', 'image_generate', args)
        self.assertEqual(job['provider'], 'local')
        self.assertEqual(self.poll(job)['image'], 'https://images.invalid/example.png')
        self.assertFalse(compute.call('b', 'image_job', {'job_id': job['job_id']})['ok'])
        self.assertEqual(compute.call('a', 'image_generate', args)['job_id'], job['job_id'])
        self.request.assert_called_once()
        endpoint, path, body = self.request.call_args.args
        self.assertEqual(endpoint[0], 'http://local.invalid/v1')
        self.assertEqual(path, '/images/generations')
        self.assertEqual(body, {'model': 'local-art', 'prompt': args['prompt'], 'size': '1024x1024', 'n': 1})

    def test_explicit_route_and_uncertain_dispatch(self):
        self.request.side_effect = TimeoutError('sensitive detail')
        args = {'provider': 'openai', 'prompt': 'A red sail'}
        job = compute.call('a', 'image_generate', args)
        result = self.poll(job)
        self.assertEqual(result['status'], 'dispatch_unknown')
        self.assertNotIn('sensitive', json.dumps(result))
        self.assertEqual(compute.call('a', 'image_generate', args)['job_id'], job['job_id'])
        self.request.assert_called_once()
        self.assertEqual(self.request.call_args.args[0][0], 'https://images.invalid/v1')

    def test_loopback_png(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from threading import Thread

        png = ('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk'
               '+A8AAQUBAScY42YAAAAASUVORK5CYII=')
        received = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                received.append((self.path, body['model'], body['size']))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({'data': [{'b64_json': png}]}).encode())

        with HTTPServer(('127.0.0.1', 0), Handler) as server:
            os.environ['LTG_IMAGE_BASE_URL'] = f'http://127.0.0.1:{server.server_port}/v1/'
            server.timeout = 2
            worker = Thread(target=server.handle_request)
            worker.start()
            try:
                self.request.side_effect = original_request
                job = compute.call('a', 'image_generate', {'provider': 'openai', 'prompt': 'A sailboat'})
                self.assertEqual(self.poll(job)['png'], png)
            finally:
                worker.join()
        self.assertEqual(received, [('/v1/images/generations', 'remote', '1536x1024')])

    def test_unconfigured_never_falls_back(self):
        del os.environ['LTG_LOCAL_IMAGE_BASE_URL']
        self.assertFalse(compute.call('a', 'image_status', {'provider': 'local'})['ok'])
        self.request.assert_not_called()
