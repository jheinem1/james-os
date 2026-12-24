from importlib.machinery import SourceFileLoader
from importlib.util import spec_from_loader, module_from_spec
from pathlib import Path
import unittest
import shutil
import subprocess
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
loader = SourceFileLoader('portal_health', str(ROOT / 'system/kinoite/document-portal-health.py'))
spec = spec_from_loader(loader.name, loader)
health = module_from_spec(spec)
loader.exec_module(health)

BASE = '20 1 0:1 / / rw - ext4 /dev/root rw\n'
MOUNT = '40 20 0:44 / /run/user/1000/doc rw - fuse.portal portal rw\n'


class PortalHealthTest(unittest.TestCase):
    def test_exact_mount(self):
        self.assertEqual(health.mount_health(BASE + MOUNT, 1000), health.HEALTHY)
        self.assertEqual(health.mount_health(BASE + MOUNT, 1001), health.MISSING)
        self.assertEqual(health.mount_health(BASE, 1000), health.MISSING)

    def test_parent_sibling_or_subdirectory_is_not_the_mount(self):
        for path in ('/run/user/1000', '/run/user/1000/docs', '/run/user/1000/doc/by-app'):
            with self.subTest(path=path):
                other = MOUNT.replace('/run/user/1000/doc', path)
                self.assertEqual(health.mount_health(BASE + other, 1000), health.MISSING)

    def test_missing_mount_even_when_directory_exists(self):
        with patch.object(health.os, 'getuid', return_value=1000), \
                patch.object(health, 'active', return_value=True), \
                patch.object(health.Path, 'read_text', return_value=BASE), \
                patch.object(health.Path, 'exists', return_value=True) as exists:
            self.assertEqual(health.probe(), health.MISSING)
            exists.assert_not_called()

    def test_propagation_and_invalid_entries(self):
        shared = MOUNT.replace(' - ', ' shared:42 master:1 - ')
        self.assertEqual(health.mount_health(BASE + shared, 1000), health.HEALTHY)
        for entry in (MOUNT.replace('fuse.portal', 'fuse.other'), MOUNT.split(' portal ')[0],
                      MOUNT + MOUNT.replace('fuse.portal', 'tmpfs')):
            self.assertEqual(health.mount_health(BASE + entry, 1000), health.UNKNOWN)

    def test_ambiguous_mounts_and_parse_failure(self):
        self.assertEqual(health.mount_health(BASE + MOUNT.replace('fuse.portal', 'tmpfs'), 1000), health.UNKNOWN)
        self.assertEqual(health.mount_health(BASE + MOUNT + MOUNT, 1000), health.UNKNOWN)
        self.assertEqual(health.mount_health('bad data', 1000), health.UNKNOWN)
        self.assertEqual(health.mount_health('', 1000), health.UNKNOWN)

    def test_no_warning_for_healthy_or_transient(self):
        for states in ([health.HEALTHY], [health.UNKNOWN], [health.MISSING, health.HEALTHY], [health.MISSING, health.UNKNOWN]):
            with patch.object(health, 'probe', side_effect=states), patch.object(health.time, 'sleep'), patch('builtins.print') as log:
                health.main()
                log.assert_not_called()

    def test_persistent_missing_warns_without_repair(self):
        with patch.object(health, 'probe', side_effect=[health.MISSING, health.MISSING]), patch.object(health.time, 'sleep'), patch('builtins.print') as log, patch.object(health.subprocess, 'run') as run:
            health.main()
            log.assert_called_once()
            run.assert_not_called()

    def test_inactive_session_does_not_probe_mountinfo(self):
        with patch.object(health.os, 'getuid', return_value=1000), patch.object(health, 'active', return_value=False), patch.object(health.Path, 'read_text') as read:
            self.assertEqual(health.probe(), health.UNKNOWN)
            read.assert_not_called()

    def test_image_includes_update_and_timer(self):
        root = ROOT / 'system/kinoite'
        self.assertIn('upgrade xdg-desktop-portal', (root / 'install-packages.sh').read_text())
        self.assertIn("'%{VERSION}' xdg-desktop-portal.x86_64", (root / 'verify-image.sh').read_text())
        for suffix in ('service', 'timer'):
            self.assertIn(f'system/kinoite/document-portal-health.{suffix}', (ROOT / 'Containerfile').read_text())
        self.assertIn('graphical-session.target.wants/document-portal-health.timer', (ROOT / 'build.sh').read_text())

    @unittest.skipUnless(shutil.which('rpm'), 'requires the RPM version comparator')
    def test_rpm_version_floor(self):
        script = (ROOT / 'system/kinoite/verify-image.sh').read_text()
        check = next(line for line in script.splitlines() if line.startswith('[[ $(rpm --eval "%{expr:'))
        for version, expected in [('1.22.1', 1), ('1.22.2~rc1', 1), ('1.22.2', 0), ('1.22.10', 0)]:
            with self.subTest(version=version):
                result = subprocess.run(['bash', '-c', 'portal_version=$1\n' + check, 'test', version])
                self.assertEqual(result.returncode, expected)
