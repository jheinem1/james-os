"""Static guards for the default-off, isolated Periphery preview."""
import hashlib
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PREVIEW = ROOT / "system" / "periphery-preview"
SOURCE = PREVIEW / "source"
WRAPPER = ROOT / "system" / "usr_bin__james-os-periphery-preview"
CONTAINERFILE = ROOT / "Containerfile"
VERIFY = ROOT / "system" / "kinoite" / "verify-image.sh"
INSTALL_ROOT = "/usr/libexec/james-os/periphery-preview"
NAME = "periphery-preview-6.8.4-1.fc45"
ARCHIVE_SHA256 = "10261bd4bd187846bb44946197716c80b0ed58849b26d129cf251d5604c9b98a"
PLUGIN_SHA256 = "0dc4364db2020ab97438e229401666e38ad076ec7837c6005c1ed0d49618bf87"
FEDORA_45 = ("registry.fedoraproject.org/fedora:45@sha256:"
             "fb43adac0dba253d719715aa2fe34f7067c2cc90e6d259066f48a50849f28d6f")


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class PeripheryPreviewTests(unittest.TestCase):
    def test_vendored_source_matches_the_qualified_manifest(self):
        manifest = {}
        for line in (PREVIEW / "SOURCE.sha256").read_text().splitlines():
            digest, name = line.split("  ", 1)
            manifest[name] = digest
        actual = {str(path.relative_to(SOURCE)): sha256(path)
                  for path in SOURCE.rglob("*") if path.is_file()}
        self.assertEqual(actual, manifest)
        self.assertEqual(len(manifest), 34)
        self.assertFalse(any("build-" in name or "__pycache__" in name for name in manifest))

    def test_plugin_is_disabled_by_default_and_pinned_to_one_kwin_abi(self):
        metadata = json.loads((SOURCE / "native/src/metadata.json").read_text())
        self.assertEqual(metadata["KPlugin"]["Id"], "periphery_native")
        self.assertIs(metadata["KPlugin"]["EnabledByDefault"], False)
        self.assertIs(metadata["org.kde.kwin.effect"]["enabledByDefault"], False)
        cmake = (SOURCE / "native/CMakeLists.txt").read_text()
        self.assertIn("find_package(KWin 6.8.4 EXACT REQUIRED)", cmake)
        self.assertIn("find_package(Qt6 6.11.2 EXACT REQUIRED", cmake)
        self.assertIn("no install target", cmake)
        self.assertIn('KWIN = "6.8.4-1.fc45"', (SOURCE / "native/runtime_target.py").read_text())
        effect = (SOURCE / "native/src/periphery_native.cpp").read_text()
        # Only the private test flag on a virtual or nested backend may load it. DRM is refused.
        self.assertIn('backend->inherits("KWin::VirtualBackend")', effect)
        self.assertIn('backend->inherits("KWin::Wayland::WaylandBackend")', effect)
        self.assertNotIn("DrmBackend", effect)
        self.assertIn("return PeripheryNativeEffect::supported();", effect)
        self.assertIn("org.kde.kwin.EffectPluginFactory6.8.4", (SOURCE / "native/build.sh").read_text())

    def test_builder_reproduces_the_qualified_bytes(self):
        build = (PREVIEW / "build-preview.sh").read_text()
        self.assertIn(f"archive_sha256={ARCHIVE_SHA256}", build)
        self.assertIn(f"plugin_sha256={PLUGIN_SHA256}", build)
        self.assertIn("runuser -u probe", build)
        deps = (SOURCE / "native/deps/fedora45/Containerfile").read_text()
        self.assertIn(f"FROM {FEDORA_45}", deps)
        for pin in ("846912c73a910dab32da8ef0c0d68cb89d11ff514f598d2d1dd96d04d58b2425",
                    "7a4c1af525180bad6feb928966818931b386ed046ca54c695eb2b0caec1882ec"):
            self.assertIn(pin, deps)
            self.assertIn(pin, build)
        containerfile = CONTAINERFILE.read_text()
        self.assertIn(f"FROM {FEDORA_45} AS periphery-preview", containerfile)
        self.assertIn(f"COPY --from=periphery-preview /out {INSTALL_ROOT}\n", containerfile)
        copies = [line for line in containerfile.splitlines()
                  if line.startswith("COPY") and "periphery" in line]
        self.assertEqual(len(copies), 5, copies)
        for line in copies:
            self.assertNotRegex(line, r"qt6/plugins|kwin/effects|/etc/|autostart|applications")

    def test_entry_point_checks_receipts_and_never_touches_the_desktop(self):
        wrapper = WRAPPER.read_text()
        self.assertTrue(WRAPPER.stat().st_mode & 0o111)
        self.assertIn(f"root={INSTALL_ROOT}/$name", wrapper)
        self.assertIn(f"name={NAME}", wrapper)
        self.assertRegex(wrapper, r"sums_sha256=[0-9a-f]{64}\n")
        self.assertIn('exec "$root/native/run-preview.sh" "$@"', wrapper)
        for forbidden in ("--replace", "kwriteconfig", "QT_PLUGIN_PATH", "loadEffect",
                          "reconfigure", "systemctl", "sudo "):
            self.assertNotIn(forbidden, wrapper)
        launcher = (SOURCE / "native/preview.py").read_text()
        self.assertIn('"--wayland-display"', launcher)
        self.assertNotIn('"--replace"', launcher)
        verify = VERIFY.read_text()
        self.assertIn("/usr/bin/james-os-periphery-preview --verify", verify)
        self.assertIn(f"{INSTALL_ROOT}/{NAME}/native/build-6.8.4-1.fc45/plugins/kwin/effects/plugins/"
                      "periphery_native.so ]]", verify)

    def test_entry_point_refuses_missing_files_before_starting_anything(self):
        with tempfile.TemporaryDirectory() as directory:
            wrapper = Path(directory) / "preview"
            text = WRAPPER.read_text().replace(f"root={INSTALL_ROOT}/$name", f"root={directory}/missing")
            wrapper.write_text(text)
            wrapper.chmod(0o755)
            version = subprocess.run([wrapper, "--version"], capture_output=True, text=True, timeout=10)
            self.assertEqual(version.returncode, 0)
            self.assertIn("KWin 6.8.4-1.fc45 only", version.stdout)
            for args in ([], ["--verify"]):
                result = subprocess.run([wrapper, *args], capture_output=True, text=True, timeout=10,
                                        env={"PATH": "/usr/bin:/bin", "WAYLAND_DISPLAY": "unused"})
                self.assertEqual(result.returncode, 1, result)
                self.assertIn("differ from their build receipt. Nothing was started.", result.stderr)
            usage = subprocess.run([wrapper, "--verify", "extra"], capture_output=True, text=True, timeout=10)
            self.assertEqual(usage.returncode, 2)


if __name__ == "__main__":
    unittest.main()
