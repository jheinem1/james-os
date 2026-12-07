import configparser
from pathlib import Path
import shlex
import unittest


ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / 'system/kinoite'


class SystemUpdateLauncherTest(unittest.TestCase):
    def test_shortcut_opens_discover_updates(self):
        parser = configparser.ConfigParser(interpolation=None)
        parser.read(DESKTOP / 'system-update.desktop')
        entry = parser['Desktop Entry']
        self.assertEqual(shlex.split(entry['Exec']), ['/usr/bin/plasma-discover', '--mode', 'update'])
        self.assertEqual(entry['Terminal'], 'false')
        self.assertEqual(parser['Desktop Action Rollback']['Exec'], '/usr/libexec/james-os-rollback')

    def test_rollback_shortcut_calls_native_helper(self):
        parser = configparser.ConfigParser(interpolation=None)
        parser.read(DESKTOP / 'system-rollback.desktop')
        self.assertEqual(parser['Desktop Entry']['Exec'], '/usr/libexec/james-os-rollback')
        content = (DESKTOP / 'rollback').read_text()
        self.assertIn('/usr/bin/rpm-ostree rollback', content)
        self.assertNotIn(' reboot', content)

    def test_image_preserves_desktop_id_and_installs_rollback(self):
        containerfile = (ROOT / 'Containerfile').read_text()
        for name in ('system-update.desktop', 'system-rollback.desktop'):
            self.assertIn(f'system/kinoite/{name} /usr/share/applications/{name}', containerfile)
        self.assertIn('system/kinoite/rollback /usr/libexec/james-os-rollback', containerfile)


if __name__ == '__main__':
    unittest.main()
