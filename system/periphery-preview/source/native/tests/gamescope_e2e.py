#!/usr/bin/python3
"""Real Gamescope, EIS and a private XWayland client inside virtual KWin only."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from PIL import Image
from paths import RESULTS
from runtime_target import PLUGIN, check_target, sha256


def wait(predicate, description, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            result = predicate()
            if result:
                return result
        except (FileNotFoundError, json.JSONDecodeError, StopIteration):
            pass
        time.sleep(.04)
    raise AssertionError(f"Timed out waiting for {description}")


def build_probe(out):
    client = out / "input-probe"
    subprocess.run(["/usr/bin/g++", "-std=c++20", "-Wall", "-Wextra",
                    str(Path(__file__).with_name("gamescope_client.cpp")),
                    "-lX11", "-lXi", "-o", str(client)], check=True)
    return client


def game_command(client, events_file, force_grab, start_windowed=False):
    command = ['/usr/bin/gamescope', '--backend', 'wayland', '-w', '800', '-h', '450',
               '-W', '800', '-H', '450', '-r', '60']
    if not start_windowed:
        command.append('-f')
    if force_grab:
        command.append('--force-grab-cursor')
    command += ['--', str(client), str(events_file)]
    return command


def exercise_input(pointer, events_file, force_grab, x, y):
    """Check the inner client's event stream, independently of EIS delivery."""
    from kwin_mcp.input import MouseButton

    def events():
        return events_file.read_text().splitlines()

    pointer.mouse_move(x, y)
    time.sleep(.2)
    start = len(events())
    pointer.mouse_button_down(button=MouseButton.LEFT)
    pointer.mouse_button_up(button=MouseButton.LEFT)
    pointer.mouse_button_down(button=MouseButton.RIGHT)
    try:
        pointer.keyboard_key('w')
        wait(lambda: 'w 0' in events()[start:], "W release")
        after_key = len(events())
        pointer.mouse_move_relative(31, 13)
        wait(lambda: any(e.startswith('motion ') for e in events()[after_key:]),
             "client motion with right held")
    finally:
        pointer.mouse_button_up(button=MouseButton.RIGHT)
    wait(lambda: 'button 3 0' in events()[start:], "right release")
    received = events()[start:]
    sequence = [v for v in received if v.startswith(('button ', 'w '))]
    assert sequence == ['button 1 1', 'button 1 0', 'button 3 1', 'w 1', 'w 0', 'button 3 0'], received
    during_press = received[received.index('w 0') + 1:received.index('button 3 0')]
    motion = [v for v in during_press if v.startswith(('motion ', 'raw '))]
    assert any(v.startswith('motion ') for v in motion), received
    if force_grab:
        assert 'raw 31 13' in motion, received
    return motion


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force-grab", action="store_true")
    parser.add_argument("--outputs", type=int, choices=(1, 2), default=1)
    parser.add_argument("--dual-4k", action="store_true", help="use two 3840x2160 outputs at scale 2")
    parser.add_argument("--start-windowed", action="store_true")
    args = parser.parse_args()
    if args.dual_4k and args.outputs != 2:
        parser.error("--dual-4k needs --outputs 2")
    width, height, scale = (1920, 1080, 2) if args.dual_4k else (1600, 1000, 1)
    check_target(gamescope=True)
    label = (f"{args.outputs}-{'grab' if args.force_grab else 'free'}"
             f"-{'windowed' if args.start_windowed else 'fullscreen'}")
    if args.dual_4k:
        label += "-4k"
    root = RESULTS / 'gamescope'
    root.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix=label + '-', dir=root))
    print("Evidence", out, flush=True)
    client = build_probe(out)
    os.environ.update(PERIPHERY_ARTIFACT_DIR=str(out), PERIPHERY_TEST_OUTPUTS=str(args.outputs),
                      PERIPHERY_NATIVE_MULTI_OUTPUT=str(args.outputs - 1),
                      PERIPHERY_TEST_DUAL_4K=str(int(args.dual_4k)))
    import driver
    from kwin_mcp.screenshot import capture_output_dbus
    engine = driver.engine
    events_file = out / 'client.events'
    report = {"plugin": sha256(PLUGIN), "gamescope": sha256(Path("/usr/bin/gamescope")),
              "outputs": args.outputs, "forceGrab": args.force_grab, "scale": scale,
              "logicalSize": [width, height],
              "startWindowed": args.start_windowed, "checks": [], "passed": False}
    game = None

    def state():
        return json.loads((out / 'state.json').read_text())

    def window(pid):
        return next(w for w in state()['windows'] if w['pid'] == pid)

    def events():
        return events_file.read_text().splitlines()

    def record(name, **data):
        report["checks"].append(dict(test=name, **data))
        print("PASS", name, data, flush=True)

    def effect(method, *params):
        return driver.dbus('/Effects', 'org.kde.kwin.Effects.' + method, *params)

    def activate(pid):
        driver.script(f"workspace.windowList().forEach(w=>{{if(w.pid=={pid})workspace.activeWindow=w;}});")
        wait(lambda: window(pid)['active'], f"activation of PID {pid}")

    def fullscreen(enabled):
        driver.script(f"workspace.windowList().forEach(w=>{{if(w.pid=={game.pid})w.fullScreen={json.dumps(enabled)};}});")
        wait(lambda: window(game.pid)['fullscreen'] == enabled, f"fullscreen {enabled}")

    def active_game():
        return window(game.pid)

    def native_fullscreen():
        s = state()
        return (s['suspended'] and s['suspendReason'] == 'fullscreen' and not s['intercepting']
                and active_game()['fullscreen'] and active_game()['active']
                and s['pointerConstrained'] == args.force_grab)

    def verify_input(stage, x, y):
        motion = exercise_input(engine._input, events_file, args.force_grab, x, y)
        record(stage + " left, held right, W, motion, balanced releases", motion=motion)

    def check_windowed():
        reason = 'pointer-constraint' if args.force_grab else ''
        wait(lambda: state()['suspendReason'] == reason and state()['intercepting'] != args.force_grab
             and state()['suspended'] == args.force_grab and active_game()['active']
             and not active_game()['fullscreen'] and state()['pointerConstrained'] == args.force_grab,
             "windowed handoff")
        f = active_game()
        assert f['pointerConstraint'] == args.force_grab, f
        if args.start_windowed:
            # Gamescope's -W/-H are pixels, while KWin gives us logical
            # coordinates and includes the title bar in the frame height.
            assert [f['bufferWidth'] * scale, f['bufferHeight'] * scale] == [800, 450], f
        record("windowed pointer policy", reason=reason, native=args.force_grab,
               size=[f['width'], f['height']], buffer=[f['bufferWidth'], f['bufferHeight']])
        x = f['originalX'] + f['width'] / 2 if args.force_grab else f['x'] + f['width'] * f['scale'] / 2
        y = f['originalY'] + f['height'] / 2 if args.force_grab else f['y'] + f['height'] * f['scale'] / 2
        verify_input("windowed", round(x), round(y))

    try:
        initial = driver.setup()
        assert initial['load'] == 'true', initial
        wait(lambda: state()['intercepting'] and len(state()['windows']) == 3, "initial layout")
        before = state()
        assert before["backend"] == "KWin::VirtualBackend"
        controls = next(w for w in before['windows'] if w['title'].endswith('Controls'))
        original = {w["id"]: w["pid"] for w in before["windows"]}
        center = width // 2 + (args.outputs - 1) * width
        engine.mouse_move(x=center, y=height // 2)
        if args.outputs == 2:
            activate(next(w['pid'] for w in before['windows'] if w['title'].endswith('Reference')))
        command = game_command(client, events_file, args.force_grab, args.start_windowed)
        report["command"] = command
        game = engine._session.launch_app(command, extra_env={'PERIPHERY_NATIVE_TEST': '1'})
        wait(lambda: 'paint' in events() and active_game()['title'] == 'Periphery Input Probe',
             "owned XWayland client mapped in Gamescope", timeout=20)
        if args.start_windowed:
            check_windowed()
            fullscreen(True)
        wait(native_fullscreen, "Gamescope native fullscreen handoff")
        f = active_game()
        assert [f["originalX"], f["originalY"], f["width"], f["height"]] == [center - width // 2, 0, width, height], f
        time.sleep(.3)
        shot = out / 'fullscreen.png'
        output = f'Virtual-{args.outputs - 1}'
        capture_output_dbus(engine._session.info.dbus_address, output, shot)
        with Image.open(shot) as image:
            assert image.size == (width * scale, height * scale), image.size
            pixel = image.getpixel((image.width * 2 // 5, image.height * 2 // 5))[:3]
        assert all(abs(a - b) < 14 for a, b in zip(pixel, (40, 121, 150))), pixel
        record("native fullscreen and rendered Gamescope client", pid=game.pid, client=events()[0],
               output=output, outputX=f["originalX"], pixel=pixel, constrained=state()['pointerConstrained'])
        verify_input("fullscreen", center, height // 2)

        if not args.start_windowed:
            fullscreen(False)
            check_windowed()
            fullscreen(True)
            wait(native_fullscreen, "fullscreen re-entry")
        engine.mouse_move(x=center, y=height // 2)
        start = len(events())
        engine.mouse_button_down(button="right")
        wait(lambda: "button 3 1" in events()[start:], "client button down before focus change")
        activate(controls["pid"])
        switched = state()
        assert switched["suspended"] and not switched["intercepting"] and switched["physicalButtons"]
        engine.mouse_button_up(button="right")
        wait(lambda: "button 3 0" in events()[start:] and state()["physicalButtons"] == 0,
             "release across focus switch")
        activate(game.pid)
        assert [e for e in events()[start:] if e.startswith("button ")] == ["button 3 1", "button 3 0"]
        record("held right across focus switch returns balanced", events=events()[start:])
        wait(native_fullscreen, "restored native fullscreen")
        for transition in ('unload', 'reload'):
            start = len(events())
            engine.mouse_button_down(button="right")
            wait(lambda: 'button 3 1' in events()[start:], f"right press before {transition}")
            if transition == 'unload':
                effect('unloadEffect', 'periphery_native')
                assert 'periphery_native' not in effect('loadedEffects').splitlines()
                (out / 'state.json').unlink()
            else:
                assert effect('loadEffect', 'periphery_native') == 'true'
                wait(native_fullscreen, "reload in native fullscreen")
            engine.mouse_button_up(button="right")
            wait(lambda: 'button 3 0' in events()[start:], f"native right release after {transition}")
            assert [e for e in events()[start:] if e.startswith("button ")] == ["button 3 1", "button 3 0"]
            record(f"{transition} during native right press preserves client release")
        engine.keyboard_key(key='escape')
        assert game.process.wait(timeout=10) == 0
        assert events()[-1] == 'held 0'
        wait(lambda: len(state()['windows']) == 3 and state()['intercepting'] and not state()['suspended'],
             "effect resume after Gamescope close")
        resumed = state()
        assert {w['id']: w['pid'] for w in resumed['windows']} == original
        assert not any(resumed[key] for key in ('physicalButtons', 'forwardedButtons', 'suppressedButtons'))
        activate(controls["pid"])
        f = window(controls['pid'])
        counter_path = out / 'clients/controls.json'
        control = json.loads(counter_path.read_text())
        x, y, width, height = control['controls']['counter']
        engine.mouse_click(x=round(f['x'] + (f['bufferOffsetX'] + x + width / 2) * f['scale']),
                           y=round(f['y'] + (f['bufferOffsetY'] + y + height / 2) * f['scale']))
        wait(lambda: json.loads(counter_path.read_text())['clicks'] == control['clicks'] + 1,
             "transformed Controls click")
        record("clean client and Gamescope exit, same apps and resumed click", exit=game.process.returncode)
        effect('unloadEffect', 'periphery_native')
        assert 'periphery_native' not in effect('loadedEffects').splitlines()
        assert engine._session.is_running
        record("unloaded with KWin alive")
        report["passed"] = True
    finally:
        if game:
            if game.process.poll() is None:
                game.process.terminate()
                try:
                    game.process.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    game.process.kill()
                    game.process.wait(timeout=4)
            shutil.copyfile(game.log_path, out / 'gamescope.log')
        driver.teardown()
        (out / 'results.json').write_text(json.dumps(report, indent=2) + '\n')


if __name__ == '__main__':
    main()
