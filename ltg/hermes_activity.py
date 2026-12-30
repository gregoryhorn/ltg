"""Apply the bundled LTG activity integration to a Hermes source checkout."""
from importlib.resources import files
from pathlib import Path
import subprocess


TOOL_DIR = 'apps/desktop/src/components/assistant-ui/tool/'
COMPONENTS = ('ltg-activity-card.tsx', 'ltg-activity-model.ts')


def patch_contents():
    data = files('ltg').joinpath('hermes_activity_assets')
    chunks = [data.joinpath('desktop.patch').read_bytes()]
    for name in COMPONENTS:
        path = TOOL_DIR + name
        lines = data.joinpath(name).read_bytes().splitlines(keepends=True)
        if not lines or not lines[-1].endswith(b'\n'):
            raise ValueError(f'Invalid bundled source: {name}')
        chunks.append((f'diff --git a/{path} b/{path}\nnew file mode 100644\n'
                       f'--- /dev/null\n+++ b/{path}\n@@ -0,0 +1,{len(lines)} @@\n').encode())
        chunks.extend(b'+' + line for line in lines)
    return b''.join(chunks)


def apply(checkout, *, check=False, revert=False):
    root = Path(checkout).expanduser().resolve()
    if not root.is_dir() or not (root / (TOOL_DIR + 'fallback.tsx')).is_file():
        raise ValueError('Give the root of a compatible Hermes Agent source checkout.')
    try:
        base = ['git', '-C', str(root)]
        revision = subprocess.run(base + ['rev-parse', '--show-toplevel'], capture_output=True, check=False)
        if revision.returncode or Path(revision.stdout.decode().rstrip()).resolve() != root:
            raise ValueError('Give the root of a Hermes Agent Git checkout.')
        options = ['--reverse'] if revert else []
        if check:
            options.append('--check')
        outcome = subprocess.run(base + ['apply', *options, '-'], input=patch_contents(), capture_output=True,
                                 check=False)
    except FileNotFoundError as error:
        raise ValueError('Git is required to apply the Hermes source integration.') from error
    if outcome.returncode:
        detail = outcome.stderr.decode(errors='replace').strip()
        raise ValueError(f'Hermes source integration did not apply. Check the supported version and local changes.\n{detail}')
    if check:
        print('Hermes source integration can be ' + ('reverted.' if revert else 'applied.'))
    else:
        print('Hermes source integration ' + ('reverted.' if revert else 'applied.') + ' Rebuild the client to use this change.')
