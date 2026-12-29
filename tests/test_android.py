"""Android safety regressions. The fake ADB boundary never touches a live device."""
import os
import json

from jsonschema import Draft202012Validator
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ltg import android, android_adb as adb

APP = 'org.ltg.fixture'
BUTTON = APP + ':id/button'
DETAIL = APP + ':id/detail'
REGISTRY = {
    target: {'identity': adb.digest(serial), 'kind': 'phone', 'user': 0,
             'apps': {APP: {'activity': '.Main', 'input': True}}}
    for target, serial in [('phone', 'PHONE'), ('other', 'OTHER')]
}


class AndroidTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root/'android.json').write_text(json.dumps(REGISTRY))
        self.enterContext(patch.multiple(android, SESSIONS={}, LOCKS={}))
        self.enterContext(patch.dict(os.environ, LTG_ANDROID_CONFIG=str(root/'android.json')))
        self.enterContext(patch.object(adb, 'local_host', return_value='linux'))
        (root/'usb').mkdir()
        self.enterContext(patch.object(adb, 'USB_ROOT', root/'usb'))
        self.enterContext(patch.object(adb, 'inventory', side_effect=self.inventory))
        self.enterContext(patch.object(adb, 'adb', side_effect=self.native))
        self.enterContext(patch.object(android.time, 'sleep'))
        self.routes = {'linux': {'1': ('PHONE', 'PHONE'), '2': ('OTHER', 'OTHER')}, 'windows': {}}
        self.epoch = 'first'
        self.readback = BUTTON
        self.inputs = []
        self.lose_reply = False

    def inventory(self, host):
        return self.epoch, [f'{serial} device product:fixture transport_id:{tid}'
                            for tid, (serial, _) in self.routes[host].items()]

    def native(self, host, *args, **kwargs):
        flag, tid, mode, *cmd = args
        assert flag == '-t'
        physical = self.routes[host][tid][1]
        if mode == 'exec-out':
            return (f'<hierarchy><node package="{APP}" resource-id="{self.readback}" text="private" '
                    'bounds="[0,0][100,100]" enabled="true" clickable="true" focused="true"/></hierarchy>').encode()
        assert mode == 'shell'
        if cmd[0] == 'input':
            self.inputs.append((host, physical, tuple(cmd)))
            self.readback = DETAIL
            if self.lose_reply:
                raise adb.Problem('host_or_transport_unavailable')
            return b''
        return {
            ('getprop', 'ro.serialno'): physical.encode(),
            ('am', 'get-current-user'): b'0',
            ('pm', 'list', 'features'): b'feature:android.hardware.touchscreen',
            ('dumpsys', 'window', 'displays'): f'mCurrentFocus=Window{{12 u0 {APP}/.Main}} cur=100x100 mRotation=0'.encode(),
            ('dumpsys', 'activity', 'activities'): f'topResumedActivity=ActivityRecord{{34 u0 {APP}/.Main}}'.encode(),
            ('dumpsys', 'power'): b'mWakefulness=Awake',
        }[tuple(cmd)]

    def call(self, tool, owner='owner', **kwargs):
        return android.call(owner, 'android_'+tool, kwargs)

    def open(self, **kwargs):
        return self.call('open', target='phone', app=APP, **kwargs)

    def tap(self, r, req='tap-1', owner='owner'):
        snap = self.call('inspect', owner=owner, session=r['session'], want=['ui'])
        self.assertEqual(snap['nodes'][0]['id'], BUTTON)
        self.assertNotIn('private', json.dumps(snap))
        return dict(session=r['session'], snapshot=snap['snapshot'], requestId=req,
                    action={'type': 'tap', 'ref': 'n0'}, expect={'visible': DETAIL})

    def test_usb_filter_and_same_phone_reattach_with_other_still_on_usb(self):
        opened = self.open(host='linux', transport='usb')
        self.assertEqual(opened['transport'], 'usb')
        old = self.tap(opened)
        del self.routes['linux']['1']
        self.routes['linux']['3'] = ('fixture.invalid:41000', 'PHONE')
        self.assertEqual(self.open(host='linux', transport='usb')['reason'], 'linux_usb_serial_not_visible_check_cable_or_port')
        self.assertEqual(self.call('act', **old)['reason'], 'reattach_required')
        self.assertEqual([], self.inputs)
        reopened = self.open(host='linux', transport='network')
        self.assertEqual(reopened['transport'], 'network')
        self.assertTrue(self.call('act', **self.tap(reopened, 'tap-2'))['ok'])
        self.assertEqual(self.inputs, [('linux', 'PHONE', ('input', 'tap', '50', '50'))])

    def test_usb_inspect_recovers_only_same_phone_after_cable_change(self):
        old = self.tap(self.open(host='linux', transport='usb'))
        del self.routes['linux']['1']
        self.routes['linux']['6'] = ('PHONE', 'OTHER')
        self.routes['linux']['3'] = ('fixture.invalid:41000', 'PHONE')
        def inspect():
            return self.call('inspect', session=old['session'])
        self.assertEqual(inspect()['reason'], 'reattach_required')
        del self.routes['linux']['6']
        self.assertEqual(inspect()['reason'], 'linux_usb_serial_not_visible_check_cable_or_port')
        port = adb.USB_ROOT/'1-4'
        port.mkdir()
        (port/'serial').write_text('PHONE\n')
        listing = self.call('devices', host='linux', transport='usb')
        self.assertEqual(listing['devices'][0]['issue'], 'linux_usb_visible_check_adb_status')
        self.assertEqual(inspect()['reason'], 'linux_usb_visible_check_adb_status')
        self.routes['linux']['4'] = ('PHONE', 'PHONE')
        self.routes['linux']['5'] = ('PHONE', 'PHONE')
        self.assertEqual(inspect()['reason'], 'ambiguous_usb_route')
        del self.routes['linux']['5']
        recovered = inspect()
        self.assertTrue(recovered['reattached'])
        session = android.SESSIONS[old['session']]
        self.assertEqual(session['snapshot'][3], android.fingerprint(android.observe(session, [])))
        self.assertEqual(session['route'].tid, '4')
        self.assertEqual(self.call('act', **old)['reason'], 'stale_snapshot')
        self.assertEqual(self.inputs, [])

    def test_usb_action_does_not_follow_new_transport(self):
        old = self.tap(self.open(host='linux', transport='usb'))
        self.routes['linux']['5'] = self.routes['linux'].pop('1')
        result = self.call('act', **old)
        self.assertEqual(result['status'], 'not_dispatched')
        self.assertTrue(self.call('inspect', session=old['session'])['reattached'])
        self.assertEqual(self.call('act', **old), result)
        self.assertEqual(self.inputs, [])

    def test_recycled_transport_id_after_server_restart_needs_new_session(self):
        pending = self.tap(self.open(host='linux'))
        self.epoch = 'second'
        self.assertEqual(self.call('act', **pending)['reason'], 'reattach_required')
        self.assertEqual(self.call('inspect', session=pending['session'])['reason'], 'reattach_required')
        self.assertEqual([], self.inputs)

    def test_verified_receipt_is_idempotent_and_other_snapshots_are_stale(self):
        first = self.tap(self.open(host='linux'))
        parallel = self.tap(self.open(host='linux', owner='peer'), req='peer-1', owner='peer')
        verified = self.call('act', **first)
        self.assertEqual(verified['status'], 'verified')
        self.assertEqual(self.call('act', **first), verified)
        self.assertEqual(self.call('act', **dict(first, expect={'foreground': True}))['reason'], 'request_id_reused')
        self.assertEqual(self.call('act', owner='peer', **parallel)['reason'], 'stale_snapshot')
        self.assertEqual(self.call('operation', target='phone', requestId=first['requestId']), verified)
        self.assertEqual(self.call('operation', owner='peer', target='phone', requestId=first['requestId'])['reason'], 'receipt_not_found')
        self.assertEqual(len(self.inputs), 1)

    def test_lost_reply_does_not_replay(self):
        args = self.tap(self.open(host='linux'))
        self.lose_reply = True
        receipt = self.call('act', **args)
        self.assertEqual(receipt['status'], 'dispatch_uncertain')
        self.assertEqual(self.call('act', **args), receipt)
        self.assertEqual(len(self.inputs), 1)

    def test_guides_and_schemas(self):
        self.assertEqual(set(android.TOOLS), set(android.GUIDES))
        for name, spec in android.TOOLS.items():
            self.assertEqual(spec['name'], name)
            self.assertTrue(spec['description'].strip())
            guide = android.GUIDES[name]
            for key in ('setup', 'result', 'limits'):
                self.assertTrue(guide[key].strip())
            Draft202012Validator.check_schema(spec['inputSchema'])
            Draft202012Validator(spec['inputSchema']).validate(guide['example'])

    def test_unconfigured_and_invalid_requests_do_not_probe_devices(self):
        os.environ.pop('LTG_ANDROID_CONFIG')
        self.assertEqual(self.call('devices')['reason'], 'android_not_configured')
        self.assertEqual(self.call('devices', command='shell')['reason'], 'invalid_arguments')
        adb.inventory.assert_not_called()

    def test_no_remote_hosts_or_implicit_connections(self):
        self.assertFalse(self.open(host='windows')['ok'])
        self.assertFalse(self.open(transport='network')['ok'])
        adb.inventory.assert_called_once_with('linux')
        adb.adb.assert_not_called()

    def test_avd_identity_accepts_console_with_or_without_terminator(self):
        route = adb.Route('linux', 'emulator-5554', '1', 'emulator', 'device', 'first')
        with patch.object(adb, 'adb', side_effect=[b'fixture_phone\n', b'fixture_phone\r\nOK\r\n', b'KO: no emulator\n']):
            self.assertEqual(route.identity(), 'linux:fixture_phone')
            self.assertEqual(route.identity(), 'linux:fixture_phone')
            with self.assertRaisesRegex(adb.Problem, 'identity_unavailable'):
                route.identity()


if __name__ == '__main__':
    unittest.main()