"""Check the exact vendored KWin MCP wheel consumed by the installer."""
import ast
import hashlib
import os
import re
import subprocess
import tempfile
import unittest
import venv
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "system" / "usr_bin__james-os-install-kwin-mcp"


class KWinBundleTests(unittest.TestCase):
    def test_installer_compares_versions_and_restores_environment_on_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            tool_root = temp / "tools"
            tool_env = tool_root / "kwin-mcp"
            commands = temp / "bin"
            commands.mkdir()
            venv.EnvBuilder(with_pip=False).create(tool_env)
            site = Path(
                subprocess.check_output(
                    [tool_env / "bin/python", "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
                    text=True,
                ).strip()
            )
            metadata = site / "kwin_mcp-0.7.1.dist-info"
            metadata.mkdir()
            for name in ("kwin-mcp", "kwin-mcp-cli"):
                installed = tool_env / "bin" / name
                installed.write_text("#!/bin/sh\nprintf 'previous launcher\\n'\n")
                installed.chmod(0o755)
                (commands / name).symlink_to(installed)

            fake_uv = commands / "uv"
            fake_uv.write_text(
                '#!/usr/bin/env bash\n'
                'case "$*" in\n'
                '  "tool dir") printf "%s\\n" "$TEST_TOOL_ROOT" ;;\n'
                '  "tool dir --bin") printf "%s\\n" "$TEST_TOOL_BIN" ;;\n'
                '  "tool install "*)\n'
                '    touch "$TEST_TOOL_ROOT/install-ran"\n'
                '    mkdir "$TEST_TOOL_ROOT/kwin-mcp"\n'
                '    rm "$TEST_TOOL_BIN/kwin-mcp" "$TEST_TOOL_BIN/kwin-mcp-cli"\n'
                '    ln -s "$TEST_TOOL_ROOT/kwin-mcp/partial" "$TEST_TOOL_BIN/kwin-mcp"\n'
                '    exit "${TEST_UV_STATUS:-0}" ;;\n'
                '  *) exit 99 ;;\n'
                'esac\n'
            )
            fake_uv.chmod(0o755)
            env = {
                **os.environ,
                "PATH": f"{commands}:{os.environ['PATH']}",
                "TEST_TOOL_ROOT": str(tool_root),
                "TEST_TOOL_BIN": str(commands),
                "XDG_STATE_HOME": str(temp / "state"),
            }

            def install(version, uv_status=0):
                (metadata / "METADATA").write_text(f"Name: kwin-mcp\nVersion: {version}\n")
                return subprocess.run(
                    ["bash", INSTALLER],
                    env={**env, "TEST_UV_STATUS": str(uv_status)},
                    capture_output=True,
                    text=True,
                )

            bundled_version = re.search(r"^version=(.+)$", INSTALLER.read_text(), re.M)[1]
            for version, accepted, expected in (
                ("0.7.1+mcp2.jamesos.10", True, "Keeping the newer"),
                (bundled_version, False, "differs from the verified wheel"),
                ("0.7.1.dev1", False, "Cannot safely order"),
            ):
                with self.subTest(version=version):
                    result = install(version)
                    self.assertEqual(result.returncode == 0, accepted)
                    self.assertIn(expected, result.stdout + result.stderr)
                    self.assertFalse((tool_root / "install-ran").exists())

            for uv_status in (0, 29):
                with self.subTest(uv_status=uv_status):
                    result = install("0.7.1+mcp2.jamesos.1", uv_status)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("Restored the previous tool state", result.stderr)
                    self.assertTrue((tool_root / "install-ran").exists())
                    self.assertIn("jamesos.1", (metadata / "METADATA").read_text())
                    for name in ("kwin-mcp", "kwin-mcp-cli"):
                        self.assertEqual((commands / name).resolve(), tool_env / "bin" / name)
                        self.assertEqual(
                            subprocess.check_output([commands / name], text=True).strip(),
                            "previous launcher",
                        )
                    self.assertEqual(list(tool_root.glob(".kwin-mcp-install.*")), [])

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

            def select_bundle(*args):
                return subprocess.run([command, *args], capture_output=True, text=True)

            def expect_bundle(directory):
                for args in ([], ["--default-live-session"], ["--agent"]):
                    with self.subTest(args=args, bundle=directory.name):
                        result = select_bundle(*args)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(
                            result.stdout.splitlines(),
                            [str(directory / "kwin-mcp" / pins["wheel"]), "-m", "kwin_mcp", *args],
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

    def test_portal_identity_matches_wheel_without_permission_keys(self):
        name = "io.github.jheinem1.KWinMCP.desktop"
        source = f"system/usr_share_applications__{name}"
        entry = (ROOT / source).read_bytes()
        (wheel,) = (ROOT / "system/kwin-mcp").glob("*.whl")
        with ZipFile(wheel) as archive:
            self.assertEqual(entry, archive.read(f"kwin_mcp/{name}"))
        self.assertIn(
            f"COPY --chmod=0644 {source} /usr/share/applications/{name}",
            (ROOT / "Containerfile").read_text().splitlines(),
        )
        lines = entry.decode().splitlines()
        self.assertEqual(lines[0], "[Desktop Entry]")
        self.assertCountEqual(
            [line.partition("=")[0] for line in lines[1:]],
            ["Type", "Name", "Comment", "Icon", "Exec", "NoDisplay", "Terminal"],
        )
        for field in ("Type=Application", "Name=KWin MCP", "NoDisplay=true", "Terminal=false",
                      "Exec=/usr/bin/env kwin-mcp --agent"):
            self.assertIn(field, lines)

    def test_pinned_wheel_and_tools(self):
        src = INSTALLER.read_text()
        pins = dict(re.findall(r"^(version|source_commit|wheel|sha256)=([^\n]+)$", src, re.M))
        bundle = ROOT / "system" / "kwin-mcp"
        wheel = bundle / pins["wheel"]
        self.assertEqual(list(bundle.glob("*.whl")), [wheel])
        self.assertRegex(pins["source_commit"], r"^[0-9a-f]{40}$")
        notes = (bundle / "README.md").read_text()
        for pin in ("version", "source_commit", "sha256"):
            self.assertIn(pins[pin], notes)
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
            agent = ast.parse(archive.read("kwin_mcp/agent_server.py"))
            tools = {
                node.name for node in agent.body if isinstance(node, ast.FunctionDef)
                and any(isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)
                        and d.func.attr == "tool" for d in node.decorator_list)
            }
            self.assertEqual(tools, {"desktop", "windows", "inspect_window", "act"})
            server = ast.parse(archive.read("kwin_mcp/server.py"))
            functions = {n.name for n in server.body if isinstance(n, ast.FunctionDef)}
            self.assertTrue(
                {"screenshot_window", "semantic_text", "window_semantic_action", "window_run_steps"}
                <= functions
            )
