#!/usr/bin/python3
"""Preflight regressions. These tests never start a display or a bus."""
from pathlib import Path
import shutil
import subprocess
import tempfile
from unittest.mock import patch

from paths import NATIVE
import runtime_target as target


def check_drift(name, **options):
    real_run = subprocess.run

    def changed_rpm(*args, **kwargs):
        result = real_run(*args, **kwargs)
        lines = result.stdout.splitlines()
        assert name in lines, lines
        # Same upstream version with a different Fedora release.
        result.stdout = '\n'.join(line.replace('-1.fc45.', '-2.fc45.') if line == name else line
                                  for line in lines)
        return result

    with patch.object(target.subprocess, "run", changed_rpm):
        try:
            target.check_target(**options)
        except RuntimeError as error:
            assert name in str(error), error
        else:
            raise AssertionError(f"Allowed changed package {name}")
    print(f"PASS simulated RPM release drift rejected for {name}")


def check_launcher():
    # Test real launcher refusals in a disposable copy. Never replace the build.
    with tempfile.TemporaryDirectory() as tmp:
        native = Path(tmp)
        for name in ("run-preview.sh", "preview.py", "runtime_target.py", "private_bus_guard.py"):
            shutil.copy2(NATIVE / name, native)
        pins = native / target.RUNTIME.relative_to(NATIVE)
        pins.parent.mkdir(parents=True)
        shutil.copyfile(target.RUNTIME, pins)
        plugin = native / target.PLUGIN.relative_to(NATIVE)
        plugin.parent.mkdir(parents=True)
        shutil.copyfile(target.BUILD / "plugin.sha256", native / target.BUILD.name / "plugin.sha256")

        def reject(message):
            result = subprocess.run([str(native / "run-preview.sh"), "--auto-exit", "1"],
                                    capture_output=True, text=True, timeout=15, env={"PATH": "/usr/bin:/bin"})
            assert result.returncode == 1 and message in result.stderr, result
            assert "Session runtime" not in result.stdout
            print("PASS launcher stopped before session creation", message)

        reject("Missing verified build")
        plugin.write_bytes(target.PLUGIN.read_bytes() + b'changed')
        reject("Plugin differs")
        pins.write_text('0' * 64 + '  /usr/lib64/libkwin.so.6\n')
        reject("Unexpected /usr/lib64/libkwin.so.6")


if __name__ == "__main__":
    target.check_plugin()
    for package in ("kwin", "kwin-libs", "kwin-devel"):
        check_drift(f"{package}-{target.KWIN}.x86_64", build=True)
    check_drift("gamescope-3.16.31-1.fc45.x86_64", gamescope=True)
    check_launcher()
