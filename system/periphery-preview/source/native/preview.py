#!/usr/bin/python3
"""Preview the native effect in a disposable, windowed KWin compositor.

The parent owns the temporary directory and the whole private process group.
Only the private child talks to KWin, always over its explicit private bus.
Nothing is installed, and the existing desktop compositor is never replaced.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from private_bus_guard import establish_private_bus_marker
from runtime_target import PLUGIN_PATH, check_plugin, python_bindings

ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / "native"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--auto-exit", type=float, metavar="SECONDS",
                        help="close the preview after SECONDS of ready time (for tests)")
    parser.add_argument("--session-child", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.auto_exit is not None and not 0 < args.auto_exit < 86400:
        parser.error("--auto-exit must be greater than zero and less than 86400")
    return args


def parent_socket() -> Path:
    display = os.environ.get("WAYLAND_DISPLAY")
    if not display:
        raise RuntimeError("Run this from a terminal in a Wayland desktop session.")
    path = Path(display)
    if not path.is_absolute():
        runtime = os.environ.get("XDG_RUNTIME_DIR")
        if not runtime:
            raise RuntimeError("The desktop XDG_RUNTIME_DIR is not set.")
        path = Path(runtime) / path
    path = path.resolve(strict=True)
    details = path.stat()
    if not stat.S_ISSOCK(details.st_mode) or details.st_uid != os.getuid():
        raise RuntimeError(f"Not a Wayland socket owned by this user: {path}")
    return path


def check_dependencies() -> None:
    for program in ("rpm", "dbus-run-session", "kwin_wayland", "qdbus-qt6", "ffmpeg"):
        if not shutil.which(program, path="/usr/bin:/bin"):
            raise RuntimeError(f"Missing {program}; nothing was installed or started.")
    check_plugin()
    try:
        subprocess.run([sys.executable, "-sP", "-c",
                        "import PySide6.QtWidgets, PySide6.QtDBus, PySide6.QtMultimediaWidgets"],
                       env={"PATH": "/usr/bin:/bin", **python_bindings()},
                       check=True, timeout=10, capture_output=True)
    except subprocess.CalledProcessError as error:
        raise RuntimeError("The isolated preview needs Fedora 45 python3-pyside6. "
                           "See native/deps/fedora45. No session started.") from error


def stop_processes(processes: list[subprocess.Popen]) -> None:
    for process in reversed(processes):
        if process.poll() is None:
            process.terminate()
    for process in reversed(processes):
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=3)


def run_private_session(config_path: Path) -> int:
    config = json.loads(config_path.read_text())
    runtime = config_path.parent.resolve()
    bus = os.environ.get("DBUS_SESSION_BUS_ADDRESS", "")
    # Fail closed if someone calls the internal entry point in the host session.
    if (not str(runtime).startswith("/tmp/periphery-native-preview-")
            or os.environ.get("XDG_RUNTIME_DIR") != str(runtime)
            or runtime.stat().st_uid != os.getuid()
            or stat.S_IMODE(runtime.stat().st_mode) != 0o700
            or not bus or bus == config["parent_bus"]
            or os.environ.get("PERIPHERY_NATIVE_TEST") != "1"):
        raise RuntimeError("The effect may only run in the launcher's private session.")
    establish_private_bus_marker(runtime, bus, forbidden_addresses=(config["parent_bus"],))
    # A tiny private-bus acknowledgment proves all windows were mapped before
    # effect loading, without relying on compositor logging or fixed sleeps.
    from PySide6.QtCore import ClassInfo, QCoreApplication, QObject, Slot
    from PySide6.QtDBus import QDBusConnection

    # Do not propagate the extracted bindings to the compositor or bus tools.
    for name in ("LD_LIBRARY_PATH", "PYTHONPATH"):
        os.environ.pop(name, None)
    qt_app = QCoreApplication([])

    @ClassInfo(**{"D-Bus Interface": "org.periphery.Preview"})
    class LayoutAcknowledgment(QObject):
        ready = False

        @Slot(str)
        def layoutReady(self, value):
            self.ready = value == "ready"

    acknowledgment = LayoutAcknowledgment()
    connection = QDBusConnection.sessionBus()
    if not (connection.registerService("org.periphery.Preview")
            and connection.registerObject("/Preview", acknowledgment, QDBusConnection.ExportAllSlots)):
        raise RuntimeError("Could not register the private layout acknowledgment.")
    (runtime / "controller.pid").write_text(str(os.getpid()))
    socket_name = config["socket"]
    processes: list[subprocess.Popen] = []
    log_files = []

    def launch(command: list[str], name: str, env=None):
        log = (runtime / f"{name}.log").open("w")
        log_files.append(log)
        if command[0] == sys.executable:
            env = dict(os.environ, **python_bindings())
        process = subprocess.Popen(command, env=env, stdout=log, stderr=log)
        processes.append(process)
        return process

    def dbus(path: str, method: str, *arguments: str) -> str:
        return subprocess.check_output(
            ["/usr/bin/qdbus-qt6", "--bus", bus, "org.kde.KWin", path, method, *arguments],
            text=True, timeout=5, stderr=subprocess.STDOUT).strip()

    def wait_for(check, description: str, timeout: float = 15):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            qt_app.processEvents()
            if any(process.poll() is not None for process in processes):
                raise RuntimeError(f"A preview process exited while waiting for {description}.")
            try:
                if check():
                    return
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
            time.sleep(.1)
        raise RuntimeError(f"Timed out waiting for {description}.")

    def run_script(code: str) -> None:
        script = runtime / "layout.js"
        script.write_text(code)
        name = "periphery-preview-layout"
        script_id = dbus("/Scripting", "org.kde.kwin.Scripting.loadScript", str(script), name)
        try:
            dbus(f"/Scripting/Script{script_id}", "org.kde.kwin.Script.run")
        finally:
            dbus("/Scripting", "org.kde.kwin.Scripting.unloadScript", name)

    def stop_on_signal(signum, frame):
        raise KeyboardInterrupt

    for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(signum, stop_on_signal)
    try:
        kwin_env = os.environ.copy()
        kwin_env.pop("WAYLAND_DISPLAY", None)
        kwin_env.pop("QT_QPA_PLATFORM", None)
        kwin = launch([
            "kwin_wayland", "--wayland-display", config["parent_socket"],
            "--socket", socket_name, "--width", "1600", "--height", "1000",
            "--no-lockscreen", "--no-global-shortcuts", "--no-kactivities",
        ], "kwin", kwin_env)
        wait_for(lambda: (runtime / socket_name).is_socket()
                 and dbus("/Compositor", "org.kde.kwin.Compositing.active") == "true",
                 "active nested KWin compositing")
        launch([sys.executable, str(NATIVE / "tests/background.py"),
                "--state", str(runtime / "state.json")], "background")
        for kind in ("notes", "controls", "reference"):
            launch([sys.executable, str(ROOT / "src/demo_client.py"), "--kind", kind,
                    "--context", "native", "--state-dir", str(runtime / "clients")], kind)
        launch([sys.executable, str(NATIVE / "tests/demo_media_player.py"),
                "--state", str(runtime / "clients/media.json")], "media")
        wait_for(lambda: all((runtime / "clients" / f"{kind}.json").exists()
                            for kind in ("notes", "controls", "reference", "media")), "demo clients")
        # All five windows must exist before loading the native effect. Retry only
        # this private script until KWin has observed every client mapping.
        layout = """
var ws = workspace.windowList(); var count = 0; var controls;
for (var i = 0; i < ws.length; ++i) {
    var w = ws[i], r = w.frameGeometry;
    if (w.caption.indexOf('Native Background') >= 0) { w.keepBelow = true; count++; }
    else if (w.caption.indexOf('Periphery · Notes') >= 0) {
        w.frameGeometry = {x:475, y:200, width:r.width, height:r.height}; count++;
    } else if (w.caption.indexOf('Periphery · Controls') >= 0) {
        w.frameGeometry = {x:530, y:270, width:r.width, height:r.height}; controls=w; count++;
    } else if (w.caption.indexOf('Periphery · Reference') >= 0) {
        w.frameGeometry = {x:1150, y:200, width:r.width, height:r.height}; count++;
    } else if (w.caption.indexOf('Periphery · Media Player') >= 0) {
        w.frameGeometry = {x:1100, y:580, width:r.width, height:r.height}; count++;
    }
}
if (count === 5) {
    if (controls) workspace.activeWindow = controls;
    callDBus('org.periphery.Preview', '/Preview', 'org.periphery.Preview', 'layoutReady', 'ready');
}
"""
        def position_windows():
            if not acknowledgment.ready:
                run_script(layout)
                qt_app.processEvents()
            return acknowledgment.ready
        wait_for(position_windows, "all five existing windows and their layout")
        check_plugin()
        if dbus("/Effects", "org.kde.kwin.Effects.loadEffect", "periphery_native") != "true":
            raise RuntimeError("KWin refused to load the native effect.")
        def effect_ready():
            state = json.loads((runtime / "state.json").read_text())
            return len(state["windows"]) == 4 and any(w.get("representation") == "media" for w in state["windows"])
        wait_for(effect_ready, "four existing client windows and the compact media control")
        # Session-local information makes automated lifecycle tests possible.
        ready = runtime / "ready.tmp"
        ready.write_text(json.dumps({
            "kwin_pid": kwin.pid, "app_pids": [p.pid for p in processes[1:]],
            "bus": bus, "socket": socket_name,
        }))
        ready.replace(runtime / "ready.json")
        print("Ready. Drag native titlebars left or right, interact while small, and drag back.\n"
              "Small windows keep usable drag bars. Far-edge icons drag from anywhere or click to restore.\n"
              "Click the compact media control to play/pause its silent demo, or drag it inward.\n"
              "Close the nested KWin window or press Ctrl+C here to exit.", flush=True)
        deadline = (time.monotonic() + config["auto_exit"]
                    if config["auto_exit"] is not None else None)
        while kwin.poll() is None:
            if deadline is not None and time.monotonic() >= deadline:
                return 0
            time.sleep(.15)
        return 0 if kwin.returncode == 0 else 1
    except KeyboardInterrupt:
        return 0
    finally:
        for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(signum, signal.SIG_IGN)
        # Restore any intercepted input before normal teardown if KWin is alive.
        if processes and processes[0].poll() is None:
            try:
                dbus("/Effects", "org.kde.kwin.Effects.unloadEffect", "periphery_native")
            except subprocess.SubprocessError:
                pass
        stop_processes(processes[1:])
        stop_processes(processes[:1])
        for log in log_files:
            log.close()


def run_preview(args: argparse.Namespace) -> int:
    check_dependencies()
    display = parent_socket()
    process = None
    interrupted = False
    with tempfile.TemporaryDirectory(prefix="periphery-native-preview-", dir="/tmp") as temp:
        runtime = Path(temp)
        home = runtime / "home"
        for directory in (home / ".config", home / ".cache", home / ".local/share",
                          home / ".local/state", runtime / "clients"):
            directory.mkdir(parents=True, exist_ok=True)
        (home / ".config/kwinrc").write_text(
            "[Plugins]\nblurEnabled=false\ncontrastEnabled=false\n"
            "[Windows]\nPlacement=Centered\n")
        socket_name = "periphery-preview-wayland"
        config = runtime / "session.json"
        config.write_text(json.dumps({"parent_socket": str(display), "socket": socket_name,
                                      "parent_bus": os.environ.get("DBUS_SESSION_BUS_ADDRESS", ""),
                                      "auto_exit": args.auto_exit}))
        # Do not inherit the host bus, display, configuration, Qt plugins, or credentials.
        env = {key: value for key, value in os.environ.items()
               if key in {"USER", "LOGNAME", "LANG", "LANGUAGE", "TZ"} or key.startswith("LC_")}
        env.update({
            "PATH": "/usr/bin:/bin", "HOME": str(home), "XDG_RUNTIME_DIR": str(runtime),
            "XDG_CONFIG_HOME": str(home / ".config"), "XDG_CACHE_HOME": str(home / ".cache"),
            "XDG_DATA_HOME": str(home / ".local/share"), "XDG_STATE_HOME": str(home / ".local/state"),
            "XDG_CONFIG_DIRS": "/etc/xdg", "XDG_DATA_DIRS": "/usr/local/share:/usr/share",
            "XDG_SESSION_TYPE": "wayland", "XDG_CURRENT_DESKTOP": "KDE",
            "KDE_FULL_SESSION": "true", "KDE_SESSION_VERSION": "6",
            "WAYLAND_DISPLAY": socket_name, "QT_QPA_PLATFORM": "wayland",
            "QT_PLUGIN_PATH": PLUGIN_PATH,
            "QT_ACCESSIBILITY": "0", "QT_LINUX_ACCESSIBILITY_ALWAYS_ON": "0", "NO_AT_BRIDGE": "1",
            "ATSPI_DBUS_IMPLEMENTATION": "dbus-daemon",
            "PERIPHERY_NATIVE_TEST": "1", "PERIPHERY_NATIVE_STATE": str(runtime / "state.json"),
        })
        print("Opening an isolated native KWin preview. Your desktop settings are unchanged.\n"
              f"Session runtime: {runtime}", flush=True)
        def interrupt(signum, frame):
            nonlocal interrupted
            interrupted = True
        old_handlers = {s: signal.signal(s, interrupt)
                        for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
        result = 1
        session_log = (runtime / "session.log").open("w")
        try:
            process = subprocess.Popen(
                ["/usr/bin/dbus-run-session", "--", "/usr/bin/env",
                 *(f"{key}={value}" for key, value in python_bindings().items()),
                 sys.executable, str(Path(__file__).resolve()),
                 "--session-child", str(config)], env=env, stderr=session_log, start_new_session=True)
            while process.poll() is None and not interrupted:
                time.sleep(.15)
            result = 0 if interrupted else process.returncode
            if interrupted:
                # Let the private controller stop clients before their compositor.
                try:
                    controller = int((runtime / "controller.pid").read_text())
                    if os.getpgid(controller) == process.pid:
                        os.kill(controller, signal.SIGTERM)
                        process.wait(timeout=8)
                except (OSError, ValueError, subprocess.TimeoutExpired):
                    pass
        finally:
            if process is not None:
                # The launcher created this session/group; never use pkill or the host PID.
                for sig, timeout in ((signal.SIGTERM, 5), (signal.SIGKILL, 2)):
                    try:
                        os.killpg(process.pid, sig)
                    except ProcessLookupError:
                        break
                    deadline = time.monotonic() + timeout
                    while time.monotonic() < deadline:
                        process.poll()
                        try:
                            os.killpg(process.pid, 0)
                        except ProcessLookupError:
                            break
                        time.sleep(.05)
                process.wait(timeout=3)
            session_log.close()
            for sig, handler in old_handlers.items():
                signal.signal(sig, handler)
            if result:
                for log in runtime.glob("*.log"):
                    print(f"\n--- {log.name} ---\n{log.read_text(errors='replace')[-5000:]}",
                          file=sys.stderr)
    print("Preview closed. Its applications and temporary files have been removed.", flush=True)
    return result


def main() -> int:
    args = parse_args()
    try:
        return run_private_session(args.session_child) if args.session_child else run_preview(args)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(f"Native preview: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
