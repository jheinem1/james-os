"""Static guards for the default-off, isolated Periphery preview."""
import base64
import contextlib
import hashlib
import importlib.util
import io
import json
import re
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PREVIEW = ROOT / "system" / "periphery-preview"
SOURCE = PREVIEW / "source"
WRAPPER = ROOT / "system" / "usr_bin__james-os-periphery-preview"
CONTAINERFILE = ROOT / "Containerfile"
VERIFY = ROOT / "system" / "kinoite" / "verify-image.sh"
INSTALLER = PREVIEW / "install_preview.py"
ARCHIVE = PREVIEW / "periphery-preview-6.8.4-1.fc45.tar.gz"
BUILD_SCRIPT = ROOT / ".github" / "release" / "build-kinoite.sh"
CHANNEL = ROOT / ".github" / "release" / "kinoite-channel.sh"
WORKFLOW = ROOT / ".github" / "workflows" / "build.yml"
REPRODUCE_WORKFLOW = ROOT / ".github" / "workflows" / "periphery-preview.yml"
INSTALL_ROOT = "/usr/libexec/james-os/periphery-preview"
NAME = "periphery-preview-6.8.4-1.fc45"
ARCHIVE_SHA256 = "10261bd4bd187846bb44946197716c80b0ed58849b26d129cf251d5604c9b98a"
PLUGIN_SHA256 = "0dc4364db2020ab97438e229401666e38ad076ec7837c6005c1ed0d49618bf87"
FEDORA_45 = ("registry.fedoraproject.org/fedora:45@sha256:"
             "fb43adac0dba253d719715aa2fe34f7067c2cc90e6d259066f48a50849f28d6f")


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_installer():
    spec = importlib.util.spec_from_file_location("install_preview", INSTALLER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def files_under(root):
    return sorted(str(path.relative_to(root)) for path in Path(root).rglob("*") if not path.is_dir())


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

    def test_vendored_archive_is_the_qualified_build_of_the_vendored_source(self):
        installer = load_installer()
        self.assertEqual(sha256(ARCHIVE), ARCHIVE_SHA256)
        self.assertEqual(installer.ARCHIVE_SHA256, ARCHIVE_SHA256)
        self.assertEqual(installer.NAME, NAME)
        wrapper = WRAPPER.read_text()
        self.assertIn(f"sums_sha256={installer.SUMS_SHA256}\n", wrapper)
        with tarfile.open(ARCHIVE) as bundle:
            members = {member.name: member for member in bundle.getmembers()}
            self.assertEqual({name.split("/", 1)[0] for name in members}, {NAME})
            self.assertTrue(all(member.isfile() or member.isdir() for member in members.values()))
            self.assertEqual(hashlib.sha256(bundle.extractfile(f"{NAME}/SHA256SUMS").read()).hexdigest(),
                             installer.SUMS_SHA256)
            plugin = bundle.extractfile(f"{NAME}/native/build-6.8.4-1.fc45/plugins/kwin/effects/plugins/"
                                        "periphery_native.so").read()
            self.assertEqual(hashlib.sha256(plugin).hexdigest(), PLUGIN_SHA256)
            # Every source file in the archive is the vendored, reviewable source.
            for name in (PREVIEW / "SOURCE.sha256").read_text().splitlines():
                relative = name.split("  ", 1)[1]
                packaged = members.get(f"{NAME}/{relative}")
                if packaged is not None:
                    self.assertEqual(bundle.extractfile(packaged).read(), (SOURCE / relative).read_bytes(),
                                     relative)

    def test_source_rebuild_is_opt_in_and_pinned(self):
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
        reproduce = (PREVIEW / "Containerfile.reproduce").read_text()
        self.assertIn(f"FROM {FEDORA_45} AS build", reproduce)
        workflow = REPRODUCE_WORKFLOW.read_text()
        self.assertIn("paths:\n      - system/periphery-preview/**", workflow)
        self.assertIn("permissions:\n  contents: read", workflow)
        self.assertIn('cmp "$RUNNER_TEMP/periphery-out/$name" "system/periphery-preview/$name"', workflow)
        self.assertNotIn("Containerfile.reproduce", WORKFLOW.read_text())
        # The OS image never rebuilds the preview or downloads its toolchain.
        containerfile = CONTAINERFILE.read_text()
        self.assertNotIn("fedora:45", containerfile)
        self.assertNotIn("build-preview.sh", containerfile)
        self.assertNotIn("periphery-preview/source", containerfile)

    def test_image_installs_the_preview_only_through_the_checked_installer(self):
        containerfile = CONTAINERFILE.read_text()
        copies = [line for line in containerfile.splitlines()
                  if line.startswith("COPY") and "periphery" in line]
        self.assertEqual(copies, [
            "COPY system/periphery-preview/periphery-preview-6.8.4-1.fc45.tar.gz "
            "system/periphery-preview/install_preview.py \\",
            "COPY system/usr_bin__james-os-periphery-preview /tmp/periphery-preview/wrapper",
        ])
        self.assertIn("     system/periphery-preview/LICENSE /tmp/periphery-preview/\n", containerfile)
        self.assertIn("ARG PERIPHERY_PREVIEW=auto\nRUN ", containerfile)
        run = containerfile[containerfile.index("ARG PERIPHERY_PREVIEW=auto"):]
        install = run.index('python3 -I /tmp/periphery-preview/install_preview.py "$PERIPHERY_PREVIEW" '
                            "/tmp/periphery-preview && \\")
        # After every package change, and before the image checks.
        self.assertLess(run.index("bash /tmp/build.sh"), install)
        self.assertLess(install, run.index("bash /tmp/kinoite/verify-image.sh"))
        self.assertLess(run.index("bash /tmp/kinoite/verify-image.sh"), run.index("find /tmp -mindepth 1"))

    def test_verify_image_checks_both_the_included_and_omitted_preview(self):
        verify = VERIFY.read_text()
        self.assertIn("if [[ -e /usr/bin/james-os-periphery-preview ]]; then\n"
                      "  /usr/bin/james-os-periphery-preview --verify\n", verify)
        self.assertIn(f"periphery_root={INSTALL_ROOT}/{NAME}\n", verify)
        self.assertIn('[[ ${periphery_modules[*]} == "$periphery_root/native/build-6.8.4-1.fc45/plugins/kwin/'
                      'effects/plugins/periphery_native.so" ]]', verify)
        self.assertIn("elif find / -xdev -path /tmp -prune -o -iname '*periphery*' -print | grep .; then", verify)
        self.assertIn("periphery_config=()", verify)
        self.assertIn("periphery", verify[verify.index("periphery_config=()"):])

    def test_release_records_and_can_require_the_preview(self):
        build = BUILD_SCRIPT.read_text()
        self.assertIn("preview_mode=${PERIPHERY_PREVIEW:-auto}", build)
        self.assertIn('--build-arg "PERIPHERY_PREVIEW=$preview_mode"', build)
        self.assertIn('echo "PERIPHERY_PREVIEW_STATUS=$preview_status"', build)
        self.assertIn('if [[ "$preview_mode" == require && "$preview_status" != included ]]; then', build)
        channel = CHANNEL.read_text()
        self.assertIn("peripheryPreview:$preview}", channel)
        self.assertIn('($preview == "" or $p.predicate.peripheryPreview == $preview) and', channel)
        self.assertIn('($require != "true" or $p.predicate.peripheryPreview == "included")', channel)
        workflow = WORKFLOW.read_text()
        self.assertIn("PERIPHERY_PREVIEW: ${{ vars.PERIPHERY_PREVIEW_MODE || 'auto' }}", workflow)
        self.assertIn("      require_periphery_preview:\n", workflow)
        self.assertIn("REQUIRE_PERIPHERY_PREVIEW: ${{ inputs.require_periphery_preview }}", workflow)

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


@unittest.skipUnless(shutil.which("jq"), "jq is not installed")
class AttestationFilterTests(unittest.TestCase):
    """Runs the release job's attestation check on synthetic attestations."""

    DIGEST = "ab" * 32

    def check(self, predicate_preview, preview="", require="false"):
        channel = CHANNEL.read_text()
        program = re.search(r"--arg preview \"\$preview\" --arg require \"\$require_preview\" '(.*?)'",
                            channel, re.S).group(1)
        predicate = {"sourceRevision": "c0ffee", "baseDigest": "sha256:base", "version": "45.1",
                     "rpmInventorySha256": "cd" * 32}
        if predicate_preview is not None:
            predicate["peripheryPreview"] = predicate_preview
        statement = {"subject": [{"digest": {"sha256": self.DIGEST}}], "predicate": predicate}
        attestation = json.dumps([{"payload": base64.b64encode(json.dumps(statement).encode()).decode()}])
        result = subprocess.run(
            ["jq", "-se", "--arg", "d", self.DIGEST, "--arg", "sha", "c0ffee", "--arg", "base", "sha256:base",
             "--arg", "version", "45.1", "--arg", "preview", preview, "--arg", "require", require, program],
            input=attestation, capture_output=True, text=True, timeout=10)
        self.assertIn(result.returncode, (0, 1), result.stderr)
        return result.returncode == 0

    def test_candidate_must_match_the_recorded_status(self):
        self.assertTrue(self.check("included", preview="included"))
        self.assertTrue(self.check("omitted", preview="omitted"))
        self.assertFalse(self.check("omitted", preview="included"))
        self.assertFalse(self.check(None, preview="omitted"))

    def test_promotion_can_require_an_included_preview(self):
        self.assertTrue(self.check("included", require="true"))
        self.assertFalse(self.check("omitted", require="true"))
        self.assertFalse(self.check(None, require="true"))
        # Without the requirement, promotion accepts either result and older candidates.
        for status in ("included", "omitted", None):
            self.assertTrue(self.check(status))


class InstallerTests(unittest.TestCase):
    """install_preview.run with the runtime check and final verify injected."""

    @classmethod
    def setUpClass(cls):
        cls.installer = load_installer()

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.stage = Path(directory.name) / "stage"
        self.dest = Path(directory.name) / "root"
        self.stage.mkdir()
        self.dest.mkdir()
        shutil.copyfile(ARCHIVE, self.stage / ARCHIVE.name)
        shutil.copyfile(WRAPPER, self.stage / "wrapper")
        shutil.copyfile(PREVIEW / "LICENSE", self.stage / "LICENSE")
        self.verified = []

    def run_installer(self, mode, check):
        return self.installer.run(mode, self.stage, self.dest, check=check, verify=self.verified.append)

    def drift(self, native):
        self.assertTrue((native / "runtime_target.py").is_file())
        raise self.installer.Incompatible("Unexpected /usr/bin/python3.15 for KWin 6.8.4-1.fc45.")

    def test_compatible_image_gets_only_the_isolated_files(self):
        checked = []
        self.assertEqual(self.run_installer("auto", checked.append), "included")
        self.assertEqual(checked, [Path(checked[0]).parent / "native"])
        self.assertEqual(self.verified, [self.dest])
        files = files_under(self.dest)
        self.assertIn("usr/bin/james-os-periphery-preview", files)
        self.assertIn("usr/share/licenses/james-os-periphery-preview/LICENSE", files)
        installed = [name for name in files if name.startswith(INSTALL_ROOT[1:] + f"/{NAME}/")]
        self.assertEqual(len(installed) + 2, len(files))
        with tarfile.open(ARCHIVE) as bundle:
            self.assertEqual(sorted(f"{INSTALL_ROOT[1:]}/{member.name}" for member in bundle.getmembers()
                                    if member.isfile()), installed)
        self.assertEqual((self.dest / "usr/bin/james-os-periphery-preview").stat().st_mode & 0o7777, 0o755)
        self.assertEqual((self.dest / "usr/share/licenses/james-os-periphery-preview/LICENSE").stat().st_mode
                         & 0o7777, 0o644)

    def test_require_installs_a_compatible_image(self):
        self.assertEqual(self.run_installer("require", lambda native: None), "included")

    def test_auto_omits_every_file_on_classified_drift(self):
        status = self.run_installer("auto", self.drift)
        self.assertTrue(status.startswith("omitted (runtime differs"), status)
        self.assertIn("/usr/bin/python3.15", status)
        self.assertEqual(files_under(self.dest), [])
        self.assertEqual(self.verified, [])

    def test_require_fails_on_drift(self):
        with self.assertRaisesRegex(self.installer.IntegrityError, "PERIPHERY_PREVIEW=require"):
            self.run_installer("require", self.drift)
        self.assertEqual(files_under(self.dest), [])

    def test_omit_installs_nothing_and_checks_nothing(self):
        (self.stage / ARCHIVE.name).unlink()
        self.assertEqual(self.run_installer("omit", self.no_check), "omitted (PERIPHERY_PREVIEW=omit)")
        self.assertEqual(files_under(self.dest), [])

    def no_check(self, native):
        raise AssertionError("The runtime check must not run")

    def test_tampered_archive_fails_even_in_auto(self):
        data = bytearray((self.stage / ARCHIVE.name).read_bytes())
        data[len(data) // 2] ^= 0xFF
        (self.stage / ARCHIVE.name).write_bytes(data)
        for mode in ("auto", "require"):
            with self.assertRaisesRegex(self.installer.IntegrityError, "differs from the qualified archive"):
                self.run_installer(mode, self.drift)
        self.assertEqual(files_under(self.dest), [])

    def test_missing_archive_fails_in_auto(self):
        (self.stage / ARCHIVE.name).unlink()
        with self.assertRaises(FileNotFoundError):
            self.run_installer("auto", self.drift)

    def test_unexpected_check_errors_are_not_drift(self):
        for error in (PermissionError(13, "denied", "/usr/bin/kwin_wayland"),
                      FileNotFoundError(2, "missing", "/usr/bin/rpm"),
                      subprocess.TimeoutExpired(["rpm"], 10), ValueError("bad receipt line")):
            def check(native, error=error):
                raise error
            with self.subTest(error=type(error).__name__):
                with self.assertRaises(type(error)):
                    self.run_installer("auto", check)
                self.assertEqual(files_under(self.dest), [])

    def test_failed_final_verify_fails_the_build(self):
        def verify(dest):
            raise subprocess.CalledProcessError(1, ["james-os-periphery-preview", "--verify"])
        with self.assertRaises(subprocess.CalledProcessError):
            self.installer.run("auto", self.stage, self.dest, check=lambda native: None, verify=verify)

    def test_existing_targets_fail_instead_of_being_overwritten(self):
        for target in ("usr/libexec/james-os/periphery-preview", "usr/bin/james-os-periphery-preview",
                       "usr/share/licenses/james-os-periphery-preview"):
            with self.subTest(target=target), tempfile.TemporaryDirectory() as directory:
                dest = Path(directory)
                (dest / target).parent.mkdir(parents=True, exist_ok=True)
                (dest / target).symlink_to("/nonexistent")
                for mode in ("auto", "omit"):
                    with self.assertRaisesRegex(self.installer.IntegrityError, "already exist"):
                        self.installer.run(mode, self.stage, dest, check=self.drift, verify=self.verified.append)

    def test_unknown_mode_fails(self):
        with self.assertRaisesRegex(self.installer.IntegrityError, "Unknown Periphery preview mode"):
            self.run_installer("off", self.drift)

    def test_main_reports_failures_with_a_nonzero_status(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.assertEqual(self.installer.main(["install_preview.py", "auto"]), 2)
            (self.stage / ARCHIVE.name).write_bytes(b"not the archive")
            self.assertEqual(self.installer.main(["install_preview.py", "auto", str(self.stage)]), 1)
        self.assertIn("build failed: periphery-preview-6.8.4-1.fc45.tar.gz differs", stderr.getvalue())


class RuntimeClassificationTests(unittest.TestCase):
    """check_runtime treats only check_target's exact drift results as drift."""

    @classmethod
    def setUpClass(cls):
        cls.installer = load_installer()

    def native_raising(self, statement):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        native = Path(directory.name) / "native"
        (native / "deps/fedora45").mkdir(parents=True)
        (native / "deps/fedora45/runtime.sha256").write_text(
            "0" * 64 + " /usr/bin/python3.15\n" + "1" * 64 + " /usr/lib64/libSDL3.so.0\n")
        (native / "runtime_target.py").write_text(
            "from pathlib import Path\n"
            "RUNTIME = Path(__file__).parent / 'deps/fedora45/runtime.sha256'\n"
            "def check_target(*, build=False, gamescope=False):\n"
            "    assert gamescope and not build\n"
            f"    {statement}\n")
        return native

    def test_drift_results(self):
        for statement in (
                "raise RuntimeError('Private ABI requires kwin-6.8.4-1.fc45.x86_64. Found kwin-6.8.5-1.fc45.x86_64')",
                "raise RuntimeError('Unexpected /usr/bin/python3.15 for KWin 6.8.4-1.fc45. Rebuild and requalify.')",
                "raise FileNotFoundError(2, 'missing', '/usr/lib64/libSDL3.so.0')"):
            with self.subTest(statement=statement):
                with self.assertRaises(self.installer.Incompatible):
                    self.installer.check_runtime(self.native_raising(statement))

    def test_matching_runtime_passes(self):
        self.installer.check_runtime(self.native_raising("return None"))

    def test_other_errors_stay_fatal(self):
        for statement, error in (
                ("raise RuntimeError('Unexpected /etc/passwd for KWin 6.8.4-1.fc45. Rebuild and requalify.')",
                 RuntimeError),
                ("raise RuntimeError('Missing verified build')", RuntimeError),
                ("raise RecursionError('Private ABI requires')", RecursionError),
                ("raise FileNotFoundError(2, 'missing', '/usr/bin/rpm')", FileNotFoundError),
                ("raise PermissionError(13, 'denied', '/usr/bin/python3.15')", PermissionError),
                ("import subprocess; raise subprocess.TimeoutExpired(['rpm'], 10)", subprocess.TimeoutExpired),
                ("raise ValueError('not enough values to unpack')", ValueError)):
            with self.subTest(statement=statement):
                with self.assertRaises(error) as raised:
                    self.installer.check_runtime(self.native_raising(statement))
                self.assertNotIsInstance(raised.exception, self.installer.Incompatible)

    def test_vendored_check_target_raises_only_classified_drift_messages(self):
        target = (SOURCE / "native/runtime_target.py").read_text()
        body = target[target.index("def check_target"):target.index("def check_plugin")]
        self.assertEqual(body.count("raise "), 2)
        self.assertIn('raise RuntimeError("Private ABI requires "', body)
        self.assertIn('raise RuntimeError(f"Unexpected {filename} for KWin {KWIN}. Rebuild and requalify.")', body)


if __name__ == "__main__":
    unittest.main()
