from pathlib import Path
import subprocess
import tempfile
import unittest

from ltg.hermes_activity import COMPONENTS, TOOL_DIR, apply, patch_contents


class HermesActivityTests(unittest.TestCase):
    def test_package_includes_renderer_sources(self):
        bundle = patch_contents()
        for name in (*COMPONENTS, 'fallback.tsx'):
            self.assertIn(f'+++ b/{TOOL_DIR}{name}\n'.encode(), bundle)

    def test_conflicting_source_is_not_changed(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            subprocess.run(['git', 'init', '-q', str(root)], check=True)
            fallback = root / TOOL_DIR / 'fallback.tsx'
            fallback.parent.mkdir(parents=True)
            fallback.write_text('local edit\n')
            with self.assertRaisesRegex(ValueError, 'did not apply'):
                apply(root)
            self.assertEqual(fallback.read_text(), 'local edit\n')
            self.assertEqual(sorted(p.name for p in fallback.parent.iterdir()), ['fallback.tsx'])
