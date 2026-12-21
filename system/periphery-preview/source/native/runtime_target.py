"""Exact private ABI shared by the build, disposable launcher and test driver."""
from hashlib import file_digest
from pathlib import Path
import subprocess

NATIVE = Path(__file__).resolve().parent
KWIN = "6.8.4-1.fc45"
BUILD = NATIVE / f"build-{KWIN}"
PLUGIN = BUILD / "plugins/kwin/effects/plugins/periphery_native.so"
PLUGIN_PATH = f"{BUILD}/plugins:/usr/lib64/qt6/plugins"
RUNTIME = NATIVE / "deps/fedora45/runtime.sha256"


def python_bindings():
    """Only for the private controller and its Python fixtures, never KWin."""
    prefix = BUILD / "bindings/usr"
    if not prefix.is_dir():
        return {}
    return {"PYTHONPATH": str(prefix / "lib/python3.15/site-packages"),
            "LD_LIBRARY_PATH": str(prefix / "lib64"),
            "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1"}


def sha256(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def check_target(*, build=False, gamescope=False):
    """Reject drift even when CMake sees the same upstream version."""
    packages = {"kwin": KWIN, "kwin-common": KWIN, "kwin-libs": KWIN,
                "qt6-qtbase": "6.11.2-3.fc45", "qt6-qtdeclarative": "6.11.2-3.fc45"}
    if build:
        packages.update({"kwin-devel": KWIN, "qt6-qtbase-devel": packages["qt6-qtbase"],
                         "qt6-qtdeclarative-devel": packages["qt6-qtdeclarative"]})
    if gamescope:
        packages["gamescope"] = "3.16.31-1.fc45"
    expected = {f"{name}-{version}.x86_64" for name, version in packages.items()}
    installed = subprocess.run(
        ["/usr/bin/rpm", "-q", "--qf", "%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}\\n",
         *(name + ".x86_64" for name in packages)],
        capture_output=True, text=True, timeout=10)
    actual = set(installed.stdout.splitlines())
    if installed.returncode or actual != expected:
        raise RuntimeError("Private ABI requires " + ", ".join(sorted(expected - actual or expected))
                           + ". Found " + ", ".join(sorted(actual - expected)))
    for line in RUNTIME.read_text().splitlines():
        expected_hash, filename = line.split()
        if not gamescope and (filename == "/usr/bin/gamescope" or filename.startswith("/usr/lib64/libSDL")):
            continue
        if sha256(Path(filename)) != expected_hash:
            raise RuntimeError(f"Unexpected {filename} for KWin {KWIN}. Rebuild and requalify.")


def check_plugin():
    check_target()
    if not PLUGIN.is_file() or not (BUILD / "plugin.sha256").is_file():
        raise RuntimeError(f"Missing verified build in {BUILD}. See native/deps/fedora45.")
    if sha256(PLUGIN) != (BUILD / "plugin.sha256").read_text().strip():
        raise RuntimeError(f"Plugin differs from the verified build in {BUILD}.")


if __name__ == "__main__":
    try:
        check_target(build=True)
        print(BUILD)
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        raise SystemExit(f"{error}\nUse the isolated Fedora 45 toolchain in native/deps/fedora45.")
