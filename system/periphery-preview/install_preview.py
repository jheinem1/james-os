#!/usr/bin/python3
"""Install the prebuilt, default-off Periphery preview, or omit it cleanly.

Usage: install_preview.py auto|require|omit STAGE

auto     Install when this image matches the qualified runtime exactly.
         Omit everything when the preview's own exact check reports drift.
require  Install, or fail the image build.
omit     Install nothing.

Integrity and isolation failures are never treated as drift. They always fail.
"""
from __future__ import annotations

import hashlib
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

NAME = "periphery-preview-6.8.4-1.fc45"
ARCHIVE = f"{NAME}.tar.gz"
ARCHIVE_SHA256 = "10261bd4bd187846bb44946197716c80b0ed58849b26d129cf251d5604c9b98a"
SUMS_SHA256 = "1f333363652a9795141b30fe813e22fbea183525cf7ed5b553e59ef02b1acf12"
ROOT = Path("usr/libexec/james-os/periphery-preview")
WRAPPER = Path("usr/bin/james-os-periphery-preview")
LICENSE = Path("usr/share/licenses/james-os-periphery-preview/LICENSE")
MODES = ("auto", "require", "omit")


class Incompatible(Exception):
    """This image is not the runtime the preview was qualified for."""


class IntegrityError(Exception):
    """The vendored preview or the install target is not as expected."""


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def extract(archive: Path, work: Path) -> Path:
    if sha256(archive) != ARCHIVE_SHA256:
        raise IntegrityError(f"{archive.name} differs from the qualified archive")
    with tarfile.open(archive) as bundle:
        if {member.name.split("/", 1)[0] for member in bundle.getmembers()} != {NAME}:
            raise IntegrityError("Unexpected top-level entries in the preview archive")
        bundle.extractall(work, filter="data")
    tree = work / NAME
    sums = tree / "SHA256SUMS"
    if sha256(sums) != SUMS_SHA256:
        raise IntegrityError("The preview receipt differs from the qualified receipt")
    expected = {}
    for line in sums.read_text().splitlines():
        digest, name = line.split("  ", 1)
        expected[os.path.normpath(name)] = digest
    actual = {}
    for path in tree.rglob("*"):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise IntegrityError(f"Unexpected file type in the preview: {path.relative_to(tree)}")
        if path.is_file() and path != sums:
            actual[os.path.normpath(str(path.relative_to(tree)))] = sha256(path)
    if actual != expected:
        raise IntegrityError("Preview files differ from their receipt")
    return tree


def check_runtime(native: Path) -> None:
    """Run the preview's own exact runtime check and classify only its drift results."""
    spec = importlib.util.spec_from_file_location("periphery_runtime_target", native / "runtime_target.py")
    target = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(target)
    pinned = {line.split()[1] for line in target.RUNTIME.read_text().splitlines()}
    try:
        target.check_target(gamescope=True)
    except FileNotFoundError as error:
        if error.filename in pinned:
            raise Incompatible(f"Missing pinned runtime file {error.filename}") from error
        raise
    except RuntimeError as error:
        if type(error) is RuntimeError and is_drift(str(error), pinned):
            raise Incompatible(str(error)) from error
        raise


def is_drift(message: str, pinned: set[str]) -> bool:
    """Only the two drift results of runtime_target.check_target count as drift."""
    if message.startswith("Private ABI requires "):
        return True
    suffix = " for KWin 6.8.4-1.fc45. Rebuild and requalify."
    return (message.startswith("Unexpected ") and message.endswith(suffix)
            and message[len("Unexpected "):-len(suffix)] in pinned)


def verify_installed(dest: Path) -> None:
    subprocess.run([str(dest / WRAPPER), "--verify"], check=True, timeout=120)


def run(mode: str, stage: Path, dest: Path = Path("/"),
        check=check_runtime, verify=verify_installed) -> str:
    if mode not in MODES:
        raise IntegrityError(f"Unknown Periphery preview mode {mode!r}. Use {', '.join(MODES)}.")
    targets = [dest / ROOT, dest / WRAPPER, dest / LICENSE.parent]
    if any(path.exists() or path.is_symlink() for path in targets):
        raise IntegrityError("Periphery preview files already exist in the image")
    if mode == "omit":
        return "omitted (PERIPHERY_PREVIEW=omit)"
    with tempfile.TemporaryDirectory(prefix="periphery-preview-") as temp:
        tree = extract(stage / ARCHIVE, Path(temp))
        try:
            check(tree / "native")
        except Incompatible as drift:
            if mode == "require":
                raise IntegrityError(f"PERIPHERY_PREVIEW=require, but this image differs: {drift}") from drift
            return f"omitted (runtime differs from the qualified KWin 6.8.4-1.fc45 target): {drift}"
        (dest / ROOT).mkdir(mode=0o755, parents=True)
        shutil.copytree(tree, dest / ROOT / NAME, symlinks=False)
    (dest / WRAPPER).parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(stage / "wrapper", dest / WRAPPER)
    (dest / WRAPPER).chmod(0o755)
    (dest / LICENSE.parent).mkdir(mode=0o755, parents=True)
    shutil.copyfile(stage / "LICENSE", dest / LICENSE)
    (dest / LICENSE).chmod(0o644)
    verify(dest)
    return "included"


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        status = run(argv[1], Path(argv[2]))
    except (IntegrityError, OSError, ValueError, tarfile.TarError,
            subprocess.SubprocessError) as error:
        print(f"Periphery preview: build failed: {error}", file=sys.stderr)
        return 1
    print(f"Periphery preview: {status}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
