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
    attrs = {key: 0 for key in pulse.PROFILE_FIELDS}
    return dict(
        attrs, id=index, name=PAIR[LEFT if index == 1 else RIGHT],
        enabled=enabled, size=pulse.UHD, pos={"x": 1920 * (index - 1), "y": 0},
        scale=2, rotation=1, priority=index, hdr=index == 1,
        modes=[{"id": "high", "size": pulse.UHD, "refreshRate": 160},
               {"id": "low", "size": pulse.UHD, "refreshRate": 59.997},
               {"id": "alternate", "size": pulse.UHD, "refreshRate": 60}],
        preferredModes=["low"], currentModeId=refresh,
    )


class PulseTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(TemporaryDirectory())
        self.rec = pulse.Recovery(Path(root), [LEFT, RIGHT], Path(root) / "pending",
                                  settle=0.8, settle_attempts=12)
        self.live = self.enterContext(patch.object(pulse, "drm_outputs"))
        self.kde = self.enterContext(patch.object(pulse, "read_pair"))
        self.time = self.enterContext(patch.object(pulse.time, "monotonic"))
        self.request = self.enterContext(patch.object(self.rec, "start_pulse"))
        self.log = self.enterContext(patch.object(pulse, "log"))
        self.default = (output(1), output(2))

    def tick(self, now, topology=PAIR, state="default"):
        self.live.return_value = topology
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

    def test_disabled_config_is_inert(self):
        with patch.dict(pulse.os.environ, {}, clear=True), \
                patch.object(pulse, "query") as query:
            pulse.main()
            query.assert_not_called()


if __name__ == "__main__":
    unittest.main()
