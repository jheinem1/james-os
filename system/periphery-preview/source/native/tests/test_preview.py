#!/usr/bin/python3
"""Lifecycle regression test. Launch previews ONLY inside an outer virtual KWin."""
import argparse
import glob
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from paths import NATIVE, RESULTS
from runtime_target import PLUGIN, PLUGIN_PATH, check_plugin, check_target

packages = glob.glob(str(Path.home() / ".local/share/uv/tools/kwin-mcp/lib/python*/site-packages"))
if packages:
    sys.path.append(packages[0])
from kwin_mcp.input import InputBackend
from kwin_mcp.session import Session, SessionConfig

LAUNCHER = NATIVE / "run-preview.sh"
EFFECT = "periphery_native"


def effect(bus, method, *args):
    assert bus.startswith("unix:") and bus != os.environ.get("DBUS_SESSION_BUS_ADDRESS")
    return subprocess.check_output(
        ["/usr/bin/qdbus-qt6", "--bus", bus, "org.kde.KWin", "/Effects",
         "org.kde.kwin.Effects." + method, *args], text=True, timeout=5).strip()


def verify_refusal(bus, runtime):
    # Same plugin path and test flag as the preview, but no verified marker.
    assert EFFECT in effect(bus, "listOfEffects").splitlines()
    assert effect(bus, "isEffectLoaded", EFFECT) == "false"
    assert effect(bus, "loadEffect", EFFECT) == "false"
    marker = runtime / ".periphery-private-bus"
    marker.write_text("unix:path=/unrelated-test-bus")
    marker.chmod(0o600)
    try:
        assert effect(bus, "loadEffect", EFFECT) == "false"
        assert effect(bus, "isEffectLoaded", EFFECT) == "false"
    finally:
        marker.unlink()
    print("PASS outer virtual compositor refused missing and mismatched bus markers", flush=True)


def wait_until(check, timeout=35):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(.05)
    raise AssertionError("Timed out waiting for test condition")


def process_running(pid):
    try:
        # A reparented, already-dead zombie does not count as a surviving client.
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except FileNotFoundError:
        return False


def observe_counter(bus, folder, phase, size, scale):
    """Measure the counter from outside the launcher, even after the effect is gone."""
    from kwin_mcp.screenshot import capture_output_dbus
    from PIL import Image

    def area(image, start, end):
        # Only Controls has this green pushbutton. Allow for antialiasing,
        # cursor hover and the white lettering in its center.
        colors = image.crop((start, 0, end, image.height)).getcolors(65536)
        assert colors is not None
        return sum(count for count, color in colors
                   if any(max(abs(a - b) for a, b in zip(color, rgb)) < 6
                          for rgb in ((36, 109, 90), (52, 134, 111))))

    def matches():
        path = folder / f"{phase}.png"
        capture_output_dbus(bus, "Virtual-0", path)
        with Image.open(path) as shot:
            assert shot.size == (1800, 1200)
            image = shot.convert("RGB")
        edge, center = area(image, 0, 500), area(image, 500, 1300)
        visible, stale = (edge, center) if phase == "scaled" else (center, edge)
        expected = size[0] * size[1] * scale ** 2
        (folder / f"{phase}.json").write_text(json.dumps({
            "buttonSize": size, "scale": scale, "edgePixels": edge, "centerPixels": center,
        }, indent=2))
        return .55 * expected < visible < 1.1 * expected and stale < 50

    wait_until(matches, timeout=6)


def exercise_gamescope(info, inner, ready, environment):
    """Render into the actual launcher, observed from the outer virtual output."""
    from gamescope_e2e import build_probe, exercise_input, game_command, wait
    from kwin_mcp.screenshot import capture_output_dbus
    from PIL import Image

    check_target(gamescope=True)
    assert (inner / ".periphery-private-bus").read_text() == ready["bus"]
    assert (inner / ready["socket"]).is_socket()
    env = dict(environment, WAYLAND_DISPLAY=ready["socket"])
    env.pop("QT_PLUGIN_PATH", None)
    RESULTS.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="preview-gamescope-", dir=RESULTS))
    client = build_probe(out)

    def state():
        return json.loads((inner / "state.json").read_text())

    def mapped():
        s = state()
        return (s["suspendReason"] == "fullscreen" and not s["intercepting"]
                and s["pointerConstrained"] == grab and "paint" in events.read_text()
                and any(w["pid"] == game.pid and w["fullscreen"] and w["active"]
                        and w["title"] == "Periphery Input Probe" for w in s["windows"]))

    original = {w["id"]: w["pid"] for w in state()["windows"]}
    pointer = InputBackend(ready["bus"])
    try:
        for grab in (False, True):
            folder = out / ("grab" if grab else "free")
            folder.mkdir()
            events = folder / "client.events"
            with (folder / "gamescope.log").open("wb") as log:
                game = subprocess.Popen(game_command(client, events, grab), env=env,
                                        stdout=log, stderr=subprocess.STDOUT)
                try:
                    wait(mapped, "fullscreen Gamescope inside run-preview.sh", 20)
                    (folder / "state.json").write_text(json.dumps(state(), indent=2))
                    shot = folder / "outer.png"

                    def rendered():
                        capture_output_dbus(info.dbus_address, "Virtual-0", shot)
                        with Image.open(shot) as image:
                            return image.size == (1800, 1200) and image.getpixel((780, 550))[:3] == (40, 121, 150)

                    wait(rendered, "inner client pixels on outer compositor")
                    motion = exercise_input(pointer, events, grab, 800, 500)
                    pointer.keyboard_key("escape")
                    assert game.wait(timeout=10) == 0
                    assert events.read_text().splitlines()[-1] == "held 0"
                finally:
                    if game.poll() is None:
                        game.terminate()
                        try:
                            game.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            game.kill()
                            game.wait(timeout=5)
            wait(lambda: state()["intercepting"] and not state()["suspended"]
                 and {w["id"]: w["pid"] for w in state()["windows"]} == original,
                 "original four launcher windows after Gamescope")
            print(f"PASS launcher Gamescope fullscreen grab={grab}, input {motion}, exit 0, resumed", flush=True)
    finally:
        pointer.close()


def run_case(session, info, runtime, mode):
    command = [str(LAUNCHER)]
    if mode == "auto-exit":
        command += ["--auto-exit", "2"]
    app = session.launch_app(command)
    try:
        check_case(app, session, info, runtime, mode)
    finally:
        if app.process.poll() is None:
            app.process.terminate()
            app.process.wait(timeout=20)


def check_case(app, session, info, runtime, mode):
    state = {}

    def ready():
        log = app.log_path.read_text()
        assert app.process.poll() is None, log
        if "Session runtime: " not in log:
            return False
        inner = Path(log.split("Session runtime: ", 1)[1].splitlines()[0])
        ready_path = inner / "ready.json"
        if not ready_path.exists():
            return False
        state.update(inner=inner, ready=json.loads(ready_path.read_text()))
        return True

    wait_until(ready)
    inner, ready_state = state["inner"], state["ready"]
    assert str(inner).startswith("/tmp/periphery-native-preview-")
    assert ready_state["bus"] != info.dbus_address
    environment = dict(part.split("=", 1) for part in
                       Path(f'/proc/{ready_state["kwin_pid"]}/environ').read_text().split("\0") if part)
    for key in ("HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME"):
        assert environment[key].startswith(str(inner) + "/"), (key, environment[key])
    assert environment["XDG_RUNTIME_DIR"] == str(inner)
    assert environment["DBUS_SESSION_BUS_ADDRESS"] == ready_state["bus"]
    assert environment["PERIPHERY_NATIVE_TEST"] == "1"
    assert environment["QT_PLUGIN_PATH"] == PLUGIN_PATH
    assert "LD_LIBRARY_PATH" not in environment and "PYTHONPATH" not in environment
    maps = Path(f'/proc/{ready_state["kwin_pid"]}/maps').read_text().splitlines()
    assert {line.split(maxsplit=5)[-1] for line in maps if "periphery_native.so" in line} == {str(PLUGIN)}
    command = Path(f'/proc/{ready_state["kwin_pid"]}/cmdline').read_text().split("\0")
    assert "--replace" not in command
    assert command[command.index("--wayland-display") + 1] == str(runtime / info.wayland_socket)
    state = json.loads((inner / "state.json").read_text())
    assert state["backend"] == "KWin::Wayland::WaylandBackend"
    assert len(state["windows"]) == 4 and state["intercepting"]
    assert any(w.get("representation") == "media" for w in state["windows"])
    assert effect(ready_state["bus"], "isEffectLoaded", EFFECT) == "true"
    assert {p.name for p in (inner / "clients").glob("*.json")} == {
        "notes.json", "controls.json", "reference.json", "media.json"}
    if mode == "gamescope":
        exercise_gamescope(info, inner, ready_state, environment)
        app.process.terminate()
    elif mode == "independent-unload":
        # This process is independent of the launcher. Prove a working native
        # click after unloading, before asking the launcher to remove anything.
        bus = ready_state["bus"]
        controls = next(w for w in state["windows"] if w["title"].endswith("Controls"))
        path = inner / "clients/controls.json"
        client = json.loads(path.read_text())
        x, y, width, height = client["controls"]["counter"]
        RESULTS.mkdir(parents=True, exist_ok=True)
        out = Path(tempfile.mkdtemp(prefix="preview-unload-", dir=RESULTS))
        def current():
            windows = json.loads((inner / "state.json").read_text())["windows"]
            return next(w for w in windows if w["id"] == controls["id"])

        pointer = InputBackend(bus)
        try:
            pointer.mouse_button_down(round(controls["titlebarX"] + 160),
                                      round(controls["titlebarY"] + 12))
            try:
                wait_until(lambda: current()["dragging"], 5)
                pointer.mouse_move(100, 500)
                wait_until(lambda: current()["scale"] < .3, 5)
            finally:
                pointer.mouse_button_up()
            wait_until(lambda: not current()["dragging"], 5)
            small = current()
            observe_counter(info.dbus_address, out, "scaled", (width, height), small["scale"])
            pointer.mouse_click(round(small["x"] + (small["bufferOffsetX"] + x + width / 2) * small["scale"]),
                                round(small["y"] + (small["bufferOffsetY"] + y + height / 2) * small["scale"]))
            wait_until(lambda: json.loads(path.read_text())["clicks"] == client["clicks"] + 1, 5)
            effect(bus, "unloadEffect", EFFECT)
            assert effect(bus, "isEffectLoaded", EFFECT) == "false"
            assert effect(info.dbus_address, "isEffectLoaded", EFFECT) == "false"
            observe_counter(info.dbus_address, out, "unloaded", (width, height), 1)
            pointer.mouse_click(round(controls["originalX"] + controls["bufferOffsetX"] + x + width / 2),
                                round(controls["originalY"] + controls["bufferOffsetY"] + y + height / 2))
            wait_until(lambda: json.loads(path.read_text())["clicks"] == client["clicks"] + 2, 5)
            print(f"Controls PID {controls['pid']}, {small['scale']:.1%} then native, "
                  f"clicks {client['clicks']} -> {client['clicks'] + 2}", flush=True)
        finally:
            pointer.close()
        assert all(process_running(pid) for pid in [ready_state["kwin_pid"], *ready_state["app_pids"]])
        app.process.terminate()
    elif mode == "close-window":
        # The outer compositor has only this test's nested preview window.
        script = runtime / "close-preview.js"
        script.write_text("workspace.windowList().forEach(function(w) { w.closeWindow(); });")
        base = ["/usr/bin/qdbus-qt6", "--bus", info.dbus_address, "org.kde.KWin"]
        sid = subprocess.check_output(base + ["/Scripting", "org.kde.kwin.Scripting.loadScript",
                                             str(script), "close-preview"], text=True).strip()
        try:
            subprocess.run(base + [f"/Scripting/Script{sid}", "org.kde.kwin.Script.run"], check=True)
        finally:
            subprocess.run(base + ["/Scripting", "org.kde.kwin.Scripting.unloadScript", "close-preview"],
                           check=True, stdout=subprocess.DEVNULL)
    elif mode == "terminate-launcher":
        app.process.terminate()
    wait_until(lambda: app.process.poll() is not None)
    assert app.process.returncode == 0, app.log_path.read_text()
    assert not inner.exists(), f"Temporary preview directory survived: {inner}"
    pids = [ready_state["kwin_pid"], *ready_state["app_pids"]]
    wait_until(lambda: not any(process_running(pid) for pid in pids), timeout=5)
    assert session.is_running, "The outer compositor must be unaffected"
    print(f"PASS {mode}: effect ready, isolated bus/home/socket, clean client/compositor/temp teardown", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gamescope", action="store_true", help="also run the private Gamescope input probe")
    args = parser.parse_args()
    previous_runtime = os.environ.get("XDG_RUNTIME_DIR")
    check_plugin()
    with tempfile.TemporaryDirectory(prefix="periphery-native-outer-", dir="/tmp") as temp:
        runtime = Path(temp)
        os.environ["XDG_RUNTIME_DIR"] = temp
        session = Session()
        try:
            info = session.start(SessionConfig(screen_width=1800, screen_height=1200, isolate_home=True,
                                               extra_env={"QT_PLUGIN_PATH": PLUGIN_PATH,
                                                          "PERIPHERY_NATIVE_TEST": "1"}))
            verify_refusal(info.dbus_address, runtime)
            for mode in ("auto-exit", "independent-unload", "close-window", "terminate-launcher"):
                run_case(session, info, runtime, mode)
            if args.gamescope:
                run_case(session, info, runtime, "gamescope")
        finally:
            session.stop()
            if previous_runtime is None:
                os.environ.pop("XDG_RUNTIME_DIR", None)
            else:
                os.environ["XDG_RUNTIME_DIR"] = previous_runtime


if __name__ == "__main__":
    main()
