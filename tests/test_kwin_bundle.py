"""Check the exact vendored KWin MCP wheel consumed by the installer."""
import ast
import hashlib
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "system" / "usr_bin__james-os-install-kwin-mcp"


class KWinBundleTests(unittest.TestCase):
    def test_temporary_launcher_handoff_and_rollback(self):
        source = INSTALLER.read_text()
        pins = dict(re.findall(r"^(version|source_commit|wheel|sha256)=([^\n]+)$", source, re.M))
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            local = root / "local"
            image = root / "image"
            for directory in (local, image):
                (directory / "kwin-mcp").mkdir(parents=True)
                (directory / "kwin-mcp" / pins["wheel"]).write_bytes(
                    (ROOT / "system" / "kwin-mcp" / pins["wheel"]).read_bytes()
                )
                (directory / "installer").write_text(source)
                (directory / "installer").chmod(0o755)

            interpreter = root / "python"
            interpreter.write_text('#!/bin/sh\nprintf "%s\\n" "$PYTHONPATH" "$@"\n')
            interpreter.chmod(0o755)
            (local / "python-path").write_text(f"{interpreter}\n")
            launcher = local / "user-launcher"
            launcher.write_text(
                (ROOT / "system" / "kwin-mcp" / "user-launcher")
                .read_text()
                .replace("/usr/bin/james-os-install-kwin-mcp", str(image / "installer"))
            )
            launcher.chmod(0o755)
            command = root / "kwin-mcp"
            command.symlink_to(launcher)

            def select_bundle():
                return subprocess.run(
                    [command, "--default-live-session"], capture_output=True, text=True
                )

            def expect_bundle(directory):
                result = select_bundle()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(
                    result.stdout.splitlines(),
                    [
                        str(directory / "kwin-mcp" / pins["wheel"]),
                        "-m",
                        "kwin_mcp",
                        "--default-live-session",
                    ],
                )

            installed = image / "installer"
            old = pins["version"].rsplit(".", 1)[0] + ".1"
            new = pins["version"].rsplit(".", 1)[0] + ".10"
            installed.write_text(source.replace(f'version={pins["version"]}', f"version={old}"))
            expect_bundle(local)
            installed.write_text(source)
            expect_bundle(image)
            installed.write_text(source.replace(f'version={pins["version"]}', f"version={new}"))
            expect_bundle(image)
            installed.write_text(source.replace(pins["source_commit"], "f" * 40))
            self.assertIn("different source commits", select_bundle().stderr)
            self.assertNotEqual(select_bundle().returncode, 0)
            installed.write_text(source)
            (image / "kwin-mcp" / pins["wheel"]).write_bytes(b"broken")
            result = select_bundle()
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("invalid bundled KWin MCP wheel", result.stderr)
            installed.write_text(source.replace(f'version={pins["version"]}', f"version={old}"))
            expect_bundle(local)

    def test_pinned_wheel_and_tools(self):
        src = INSTALLER.read_text()
        pins = dict(re.findall(r"^(version|source_commit|wheel|sha256)=([^\n]+)$", src, re.M))
        bundle = ROOT / "system" / "kwin-mcp"
        wheel = bundle / pins["wheel"]
        self.assertEqual(hashlib.sha256(wheel.read_bytes()).hexdigest(), pins["sha256"])
        self.assertTrue((bundle / "LICENSE").is_file())
        self.assertIn(
            f'{pins["version"]} (jheinem1/kwin-mcp-mcp2 @ {pins["source_commit"]})',
            subprocess.check_output(["bash", str(INSTALLER), "--version"], text=True),
        )
        self.assertEqual(
            Path(subprocess.check_output(["bash", str(INSTALLER), "--verified-wheel"], text=True).strip()),
            wheel,
        )
        with ZipFile(wheel) as archive:
            self.assertIsNone(archive.testzip())
            metadata = next(p for p in archive.namelist() if p.endswith(".dist-info/METADATA"))
            self.assertIn(f'Version: {pins["version"]}\n', archive.read(metadata).decode())
            server = ast.parse(archive.read("kwin_mcp/server.py"))
            functions = {n.name for n in server.body if isinstance(n, ast.FunctionDef)}
            self.assertTrue(
                {"screenshot_window", "semantic_text", "window_semantic_action", "window_run_steps"}
                <= functions
            )
