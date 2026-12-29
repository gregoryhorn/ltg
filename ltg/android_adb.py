"""Local Android platform-tools adapter. Never pairs, connects or resets devices."""
import hashlib
import os
import platform
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path


def local_host():
    return {'Darwin': 'macos'}.get(platform.system(), platform.system().lower())


class Problem(Exception):
    pass


def require(condition, reason):
    if not condition:
        raise Problem(reason)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def run(cmd, data=b'', timeout=12):
    try:
        result = subprocess.run(cmd, input=data, capture_output=True, timeout=timeout,
                                env={k: v for k, v in os.environ.items() if k.upper() in {
                                    'HOME', 'PATH', 'USERPROFILE', 'SYSTEMROOT', 'TEMP', 'TMP',
                                    'TMPDIR', 'JAVA_HOME', 'ANDROID_USER_HOME', 'ADB_VENDOR_KEYS'}})
    except (OSError, subprocess.TimeoutExpired):
        raise Problem('host_or_transport_unavailable') from None
    require(not result.returncode, 'native_command_failed')
    require(len(result.stdout) <= 5_000_000, 'response_too_large')
    return result.stdout


def adb(host, *args, **kwargs):
    require(all(re.fullmatch(r'[a-zA-Z0-9_./:-]+', x) for x in args), 'invalid_native_argument')
    require(host == local_host(), 'host_unavailable')
    return run(['adb', *args], **kwargs)


@dataclass(frozen=True)
class Route:
    host: str
    serial: str
    tid: str
    transport: str
    state: str
    epoch: str

    def execute(self, *args, **kwargs):
        return adb(self.host, '-t', self.tid, *args, **kwargs)

    def shell(self, *args, **kwargs):
        return self.execute('shell', *args, **kwargs).decode(errors='replace').strip()

    def identity(self):
        if self.transport == 'emulator':
            reply = adb(self.host, '-s', self.serial, 'emu', 'avd', 'name').decode().splitlines()
            require(reply and reply[1:] in ([], ['OK']) and re.fullmatch(r'[\w.-]+', reply[0]), 'identity_unavailable')
            name = reply[0]
            return f'{self.host}:{name}'
        serial = self.shell('getprop', 'ro.serialno')
        require(serial and serial.lower() != 'unknown', 'identity_unavailable')
        return digest(serial)

    def verify(self, cfg):
        require(self in routes(self.host) and self.identity() == cfg['identity'], 'reattach_required')
        require(self.shell('am', 'get-current-user') == str(cfg['user']), 'wrong_user')

    def kind(self):
        features = self.shell('pm', 'list', 'features').splitlines()
        if 'feature:android.software.leanback' in features:
            return 'tv'
        require('feature:android.hardware.touchscreen' in features, 'unsupported_device')
        return 'phone'


def linux_epoch():
    addresses = {f'{addr}:{5037:04X}' for addr in ('0100007F', '00000000')}
    with open('/proc/net/tcp') as table:
        next(table)
        listeners = [row[9] for line in table if (row := line.split())[1] in addresses and row[3] == '0A']
    return listeners[0] if len(listeners) == 1 and listeners[0] != '0' else None


def server_epoch(host):
    # Transport IDs can be recycled after a server restart.
    if host == 'linux':
        try:
            return linux_epoch()
        except OSError:
            raise Problem('adb_server_unavailable') from None
    if host == 'windows':
        script = (
            '$p = Get-NetTCPConnection -LocalPort 5037 -State Listen -ErrorAction SilentlyContinue; '
            'if ($p) { Get-Process -Id $p.OwningProcess | Where-Object ProcessName -eq adb | '
            'ForEach-Object { "$($_.Id)-$($_.StartTime.Ticks)" } }'
        )
        value = run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script]).strip()
        return value.decode() if re.fullmatch(rb'\d+-\d+', value) else None
    if host == 'macos':
        try:
            value = run(['lsof', '-nP', '-a', '-c', 'adb', '-iTCP:5037', '-sTCP:LISTEN', '-Fp']).strip()
        except Problem:
            return None
        if re.fullmatch(rb'p\d+', value):
            return value.decode() + run(['ps', '-p', value[1:].decode(), '-o', 'lstart=']).decode().strip()
        return None
    raise Problem('host_unavailable')


def inventory(host):
    before = server_epoch(host)
    out = adb(host, 'devices', '-l')
    after = server_epoch(host)
    if before is None and after is not None:  # ADB just started its server: take a fresh inventory.
        before, out = after, adb(host, 'devices', '-l')
        after = server_epoch(host)
    require(after is not None and before == after, 'adb_server_unavailable')
    return after, out.decode(errors='replace').splitlines()


USB_ROOT = Path('/sys/bus/usb/devices')


def linux_usb_issue(identity):
    # USB descriptors are diagnostic hints only, never evidence for binding.
    try:
        ports = list(USB_ROOT.iterdir())
    except OSError:
        return 'linux_usb_inventory_unavailable_check_sysfs'
    unreadable = False
    for port in ports:
        if ':' in port.name or port.name.startswith('usb'):
            continue
        try:
            serial = (port/'serial').read_text().strip()
        except FileNotFoundError:
            continue
        except (OSError, UnicodeError):
            unreadable = True
            continue
        if serial and digest(serial) == identity:
            return 'linux_usb_visible_check_adb_status'
    if unreadable:
        return 'linux_usb_inventory_unavailable_check_sysfs'
    return 'linux_usb_serial_not_visible_check_cable_or_port'


def rediscover_usb(previous, cfg):
    require((previous.host, previous.transport) == ('linux', 'usb'), 'reattach_required')
    candidates = [r for r in routes('linux', previous.epoch)
                  if r.transport == 'usb' and r.serial == previous.serial]
    if not candidates:
        raise Problem(linux_usb_issue(cfg['identity']))
    require(len(candidates) == 1, 'ambiguous_usb_route')
    route = candidates[0]
    require(route.state == 'device', route.state)
    require(route.tid != previous.tid, 'reattach_required')
    route.verify(cfg)
    require(route.kind() == cfg['kind'], 'wrong_device_kind')
    return route


def routes(host, expected_epoch=None):
    found = []
    epoch, lines = inventory(host)
    require(expected_epoch is None or epoch == expected_epoch, 'reattach_required')
    for line in lines:
        match = re.match(r'(\S+)\s+(device|offline|unauthorized)\b.*\btransport_id:(\d+)', line)
        if not match:
            continue
        serial, state, tid = match.groups()
        if re.fullmatch(r'emulator-\d+', serial):
            kind = 'emulator'
        elif ':' in serial or '_adb-tls-connect' in serial:
            kind = 'network'
        else:
            kind = 'usb'
        found.append(Route(host, serial, tid, kind, state, epoch))
    return sorted(found, key=lambda r: (r.transport == 'network', r.serial.endswith(':5555')))


def discover(config, host='auto', transport='auto'):
    matches, issues = {}, {}
    h = local_host()
    if host not in ('auto', h):
        return {}, {host: 'host_unavailable'}
    try:
        candidates = routes(h)
    except Problem as exc:
        return {}, {h: str(exc)}
    for r in candidates:
        if transport not in ('auto', r.transport):
            continue
        if r.state != 'device':
            issues[h] = r.state
            continue
        try:
            identity = r.identity()
        except Problem as exc:
            issues[h] = str(exc)
            continue
        for alias, cfg in config.items():
            if identity == cfg['identity'] and h in cfg.get('hosts', [h]):
                matches.setdefault(alias, {}).setdefault((h, r.transport), r)
    return matches, issues


def artifact(app, package, ref):
    spec = app.get('artifacts', {}).get(ref)
    require(spec, 'artifact_not_allowed')
    path = Path(spec['path'])
    require(0 < path.stat().st_size <= 512 * 1024**2, 'apk_size')
    with tempfile.TemporaryDirectory() as folder:
        staged = Path(folder) / 'install.apk'
        data = path.read_bytes()
        staged.write_bytes(data)
        cert = run(['apksigner', 'verify', '--print-certs', staged], timeout=45).decode()
        require(re.findall(r'certificate SHA-256 digest: (\w+)', cert) == [spec['signer']], 'wrong_signer')
        info = run(['aapt', 'dump', 'badging', staged]).decode(errors='replace')
        match = re.search(r"package: name='([^']+)' versionCode='(\d+)'", info)
        require(match and match[1] == package, 'wrong_package')
        return data, match[2]
