"""Check the exact vendored KWin MCP wheel consumed by the installer."""
import ast
import hashlib
import re
import subprocess
import unittest
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "system" / "usr_bin__james-os-install-kwin-mcp"


class KWinBundleTests(unittest.TestCase):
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
        with ZipFile(wheel) as archive:
            self.assertIsNone(archive.testzip())
            metadata = next(p for p in archive.namelist() if p.endswith(".dist-info/METADATA"))
            self.assertIn(f'Version: {pins["version"]}\n', archive.read(metadata).decode())
            server = ast.parse(archive.read("kwin_mcp/server.py"))
            functions = {n.name for n in server.body if isinstance(n, ast.FunctionDef)}
            self.assertTrue(
                {"screenshot_window", "window_semantic_action", "window_run_steps"} <= functions
            )
