"""Check the VeriMark libfprint build inputs without building libfprint."""
import importlib.util
from pathlib import Path
import re
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
COMPONENT = REPO / 'system/verimark-libfprint'

spec = importlib.util.spec_from_file_location('register_driver', COMPONENT / 'register-driver.py')
register_driver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(register_driver)

OUTER = """project('libfprint')
drivers = get_option('drivers').split(',')

drivers_info = {
    'synaptics': {},
    'uru4000': { 'helper': ['openssl'] },
}
"""
INNER = """driver_sources = {
    'synaptics' :
        files('drivers/synaptics/synaptics.c'),
}
"""


class RegisterDriverTest(unittest.TestCase):
    def make_tree(self, outer=OUTER):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / 'meson.build').write_text(outer)
        (root / 'libfprint').mkdir()
        (root / 'libfprint/meson.build').write_text(INNER)
        driver = root / 'libfprint/drivers/validity-0088'
        driver.mkdir(parents=True)
        for name in ('validity.c', 'validity-sift.c', 'validity.h'):
            (driver / name).write_text('')
        return root

    def test_registers_sources_and_openssl_helper(self):
        root = self.make_tree()
        self.assertEqual(register_driver.register(root), 2)
        inner = (root / 'libfprint/meson.build').read_text()
        self.assertIn("'validity_0088' : files(", inner)
        self.assertIn("'drivers/validity-0088/validity-sift.c'", inner)
        self.assertIn("'drivers/validity-0088/validity.c'", inner)
        self.assertNotIn('validity.h', inner)
        self.assertIn("'synaptics' :", inner)
        outer = (root / 'meson.build').read_text()
        self.assertIn("'validity_0088': { 'helper': ['openssl'] },", outer)
        # Not marked optional, so -Ddrivers=all and default keep it.
        self.assertNotIn("'optional'", outer.split('drivers_info')[1].split('\n')[1])

    def test_refuses_to_register_twice(self):
        root = self.make_tree()
        register_driver.register(root)
        with self.assertRaises(SystemExit):
            register_driver.register(root)

    def test_fails_on_unknown_meson_layout(self):
        root = self.make_tree(outer="driver_helper_mapping = {\n}\n")
        with self.assertRaises(SystemExit):
            register_driver.register(root)


class ImageWiringTest(unittest.TestCase):
    def test_driver_commit_is_pinned(self):
        pin = (COMPONENT / 'pin.env').read_text()
        self.assertRegex(pin, re.compile(r'^DRIVER_COMMIT=[0-9a-f]{40}$', re.M))

    def test_containerfile_builds_installs_and_verifies(self):
        containerfile = (REPO / 'Containerfile').read_text()
        self.assertIn('AS verimark-libfprint', containerfile)
        self.assertIn('bash /tmp/verimark-libfprint/build.sh /out', containerfile)
        self.assertIn('COPY --from=verimark-libfprint /out/usr/lib64/libfprint-2.so.2.0.0 '
                      '/usr/lib64/libfprint-2.so.2.0.0', containerfile)
        final = containerfile.split('AS verimark-libfprint', 1)[1]
        verify = final.index('bash /tmp/verimark-libfprint-verify')
        self.assertLess(final.index('/tmp/build.sh &&'), verify)
        self.assertLess(verify, final.index('bootc container lint'))

    def test_builds_fedora_driver_set(self):
        build = (COMPONENT / 'build.sh').read_text()
        self.assertIn('-Ddrivers=all', build)
        self.assertIn("rpm -q --queryformat '%{VERSION}' libfprint", build)

    def test_daemon_uses_fedora_payload_and_separate_rpm_identity(self):
        pin = (COMPONENT / 'pin.env').read_text()
        spec = (COMPONENT / 'fprintd.spec').read_text()
        nvr = re.search(r'^FPRINTD_NVR=(.*)$', pin, re.M)[1]
        for arch in ('src', 'x86_64'):
            self.assertIn(f'fprintd-{nvr}.{arch}.rpm', spec)
        for kind in ('SRC', 'STOCK'):
            self.assertRegex(pin, re.compile(rf'^FPRINTD_{kind}_SHA256=[0-9a-f]{{64}}$', re.M))
        self.assertIn('fprintd = ' + nvr, spec)
        self.assertIn('-Dpam=false', spec)
        self.assertNotIn('%package pam', spec)
        self.assertIn('%meson_build src/fprintd', spec)
        self.assertNotRegex(spec, r'(?m)^%(pre|post)(un)?\b')
        containerfile = (REPO / 'Containerfile').read_text()
        self.assertIn('AS fprintd-artifacts', containerfile)
        self.assertNotIn('/usr/libexec/fprintd', containerfile)
        self.assertIn('bash /component/install-rpm.sh /rpms', containerfile)

    def test_preview_adds_only_the_verified_package_to_the_pinned_parent(self):
        preview = (COMPONENT / 'Containerfile.preview').read_text()
        self.assertEqual(preview.count('FROM '), 1)
        digest = re.search(r'@sha256:([0-9a-f]{64})$', preview, re.M)[1]
        self.assertIn(f'org.opencontainers.image.base.digest="sha256:{digest}"', preview)
        self.assertIn('--network=none', preview)
        self.assertIn('sha256sum -c', preview)
        self.assertIn('bash /component/install-rpm.sh /rpms', preview)
        self.assertNotIn('COPY ', preview)
        install = (COMPONENT / 'install-rpm.sh').read_text()
        self.assertIn('rpm -U --test', install)
        self.assertIn('rpm -V --nomtime fprintd fprintd-pam', install)
        self.assertNotIn('--nosignature', install)
        self.assertNotIn('--nodeps', install)
        self.assertIn('cmp "$work/keys" "$work/after"', install)


if __name__ == '__main__':
    unittest.main()
