"""Regression tests for opt-in KVM recovery; no real mode changes."""
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

path = Path(__file__).resolve().parents[1] / "system/usr_libexec__james-os-kvm-mode-pulse"
loader = SourceFileLoader("pulse", str(path))
spec = spec_from_loader(loader.name, loader)
pulse = module_from_spec(spec)
loader.exec_module(pulse)

LEFT, RIGHT = "a" * 64, "b" * 64
PAIR = {LEFT: "DP-3", RIGHT: "DP-2"}
LOW = [3840, 2160, 59997]


def output(index, *, enabled=True, refresh="high"):
    settings = {
        "enabled": int(enabled), "pos": {"x": 1920 * (index - 1), "y": 0},
        "scale": 2, "rotation": 0, "priority": index, "hdr": int(index == 1),
        "replicationSource": "",
    }
    modes = {"high": pulse.HIGH, "low": LOW, "alternate": [3840, 2160, 60000]}
    return {"settings": settings, "current": modes[refresh],
            "modes": [{"timing": timing, "preferred": key == "low"} for key, timing in modes.items()]}


class PulseTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(TemporaryDirectory())
        self.rec = pulse.Recovery(Path(root), [LEFT, RIGHT],
                                  settle=0.8, settle_attempts=12)
        self.live = self.enterContext(patch.object(pulse, "drm_outputs"))
        self.kde = self.enterContext(patch.object(pulse, "read_pair"))
        self.time = self.enterContext(patch.object(pulse.time, "monotonic"))
        self.request = self.enterContext(patch.object(self.rec, "start_pulse"))
        self.log = self.enterContext(patch.object(pulse, "log"))
        self.default = (output(1), output(2))

    def tick(self, now, topology=PAIR, state="default"):
        self.live.return_value = (None if topology is None else
                                  pulse.DrmSnapshot(topology, set(PAIR.values()) - set(topology.values())))
        self.kde.return_value = self.default if state == "default" else state
        self.time.return_value = now
        self.rec.tick()

    def reconnect(self, at=8, state="default"):
        self.tick(at, {LEFT: "DP-3"})
        self.tick(at + 1, state=state)
        self.tick(at + 2, state=state)

    def test_preserves_baseline_across_missing_edid_and_kde_lag(self):
        self.tick(1)
        self.tick(3, None)
        self.tick(4, PAIR, None)
        self.tick(7, {RIGHT: "DP-2"})
        self.reconnect()
        self.request.assert_called_once_with(
            PAIR, pulse.selection(self.default, LOW), LOW)

    def test_does_not_reuse_stale_profile(self):
        self.tick(1)
        self.tick(10, None)
        self.reconnect(20)
        self.request.assert_not_called()

    def test_does_not_override_confirmed_disable(self):
        self.tick(1)
        disabled = (output(1), output(2, enabled=False))
        self.tick(4, PAIR, disabled)
        self.reconnect(state=disabled)
        self.request.assert_not_called()

    def test_does_not_override_changed_mode_after_reconnect(self):
        self.tick(1)
        self.reconnect(state=(output(1), output(2, refresh="low")))
        self.request.assert_not_called()

    def test_does_not_reset_with_unexpected_output(self):
        self.tick(1)
        self.tick(5, {LEFT: "DP-3", "c"*64: "DP-4"})
        self.reconnect()
        self.request.assert_not_called()

    def test_both_outputs_missing_do_not_arm_or_continue_a_pulse(self):
        for first_right_only in (False, True):
            with self.subTest(first_right_only=first_right_only):
                self.rec = pulse.Recovery(self.rec.root, [LEFT, RIGHT], settle=0.8, settle_attempts=12)
                with patch.object(self.rec, "start_pulse") as request:
                    self.tick(1)
                    if first_right_only:
                        self.tick(3, {LEFT: "DP-3"})
                    self.tick(4, {})
                    self.tick(5, {LEFT: "DP-3"})
                    self.tick(6)
                    self.tick(7)
                    request.assert_not_called()

    def test_missing_connector_without_explicit_disconnected_status_never_arms(self):
        self.tick(1)
        self.live.return_value = pulse.DrmSnapshot({LEFT: PAIR[LEFT]}, set())
        self.time.return_value = 3
        self.rec.tick()
        self.tick(4)
        self.tick(5)
        self.request.assert_not_called()

    def test_disabled_config_is_inert(self):
        with patch.dict(pulse.os.environ, {}, clear=True), \
                patch.object(pulse, "query") as query:
            pulse.main()
            query.assert_not_called()


class WorkerEntryGateTests(unittest.TestCase):
    def test_direct_worker_hash_only_or_nonexact_flag_cannot_create_lock(self):
        for flag in (None, "0", "true", "2", " 1"):
            with self.subTest(flag=flag), TemporaryDirectory() as directory:
                env = {"KVM_DISPLAY_LEFT_EDID_SHA256": LEFT,
                       "KVM_DISPLAY_RIGHT_EDID_SHA256": RIGHT,
                       "XDG_RUNTIME_DIR": directory}
                if flag is not None:
                    env["KVM_DISPLAY_ENABLE_MODE_PULSE"] = flag
                with patch.dict(pulse.os.environ, env, clear=True), \
                        patch.object(pulse, "run") as run, \
                        patch.object(pulse, "query") as query:
                    self.assertEqual(pulse.main(), 1)
                    run.assert_not_called()
                    query.assert_not_called()
                    self.assertEqual(list(Path(directory).iterdir()), [])

    def test_direct_worker_explicit_valid_flag_reaches_locked_existing_run(self):
        with TemporaryDirectory() as directory, \
                patch.dict(pulse.os.environ, {
                    "KVM_DISPLAY_ENABLE_MODE_PULSE": "1",
                    "KVM_DISPLAY_LEFT_EDID_SHA256": LEFT,
                    "KVM_DISPLAY_RIGHT_EDID_SHA256": RIGHT,
                    "XDG_RUNTIME_DIR": directory}, clear=True), \
                patch.object(pulse.sys, "argv", ["worker", "--once"]), \
                patch.object(pulse, "run", return_value=0) as run:
            self.assertEqual(pulse.main(), 0)
            run.assert_called_once_with(Path("/sys/class/drm"), [LEFT, RIGHT],
                                        Path(directory) / "james-os-kvm-display-recover", True)

    def test_direct_worker_flag_alone_does_not_create_lock(self):
        with TemporaryDirectory() as directory, \
                patch.dict(pulse.os.environ, {"KVM_DISPLAY_ENABLE_MODE_PULSE": "1",
                                             "XDG_RUNTIME_DIR": directory}, clear=True), \
                patch.object(pulse, "run") as run:
            self.assertEqual(pulse.main(), 1)
            run.assert_not_called()
            self.assertEqual(list(Path(directory).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
