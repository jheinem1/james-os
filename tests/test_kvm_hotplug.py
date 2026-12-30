"""Deterministic netlink/timing tests, without a real socket or display."""
import heapq
from unittest.mock import patch
import unittest

from test_kvm_mode_pulse import pulse, output, PAIR, LEFT, RIGHT, LOW
from pathlib import Path
from tempfile import TemporaryDirectory
from test_kvm_display_recover import recover

hotplug = pulse._hotplug
HOTPLUG = b"change@/devices/pci/drm/card1\0ACTION=change\0SUBSYSTEM=drm\0HOTPLUG=1\0"


class Replay:
    def __init__(self, events=()):
        self.now = 0.0
        self.events = [(timestamp, i, data, sender)
                       for i, (timestamp, data, sender) in enumerate(events)]
        heapq.heapify(self.events)
        self.received = 0
        self.closed = False

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        assert seconds >= 0
        self.now += seconds

    def select(self, read, write, error, timeout):
        if self.events and self.events[0][0] <= self.now + timeout:
            self.now = max(self.now, self.events[0][0])
            return read, [], []
        self.now += timeout
        return [], [], []

    def recvfrom(self, _length):
        if not self.events or self.events[0][0] > self.now:
            raise BlockingIOError
        _, _, data, sender = heapq.heappop(self.events)
        self.received += 1
        return data, sender

    def close(self):
        self.closed = True

    def patch(self, case):
        for target, name, value in (
            (hotplug, "open_monitor", lambda: self),
            (hotplug.select, "select", self.select),
            (hotplug.time, "monotonic", self.monotonic),
            (hotplug.time, "sleep", self.sleep),
        ):
            case.enterContext(patch.object(target, name, side_effect=value))


def event(t, data=HOTPLUG, sender=(0, 1)):
    return (t, data, sender)


def state(connected=PAIR, disconnected=None):
    return pulse.DrmSnapshot(connected,
                             set(PAIR.values()) - set(connected.values())
                             if disconnected is None else disconnected)


class EventTransportTests(unittest.TestCase):
    def test_only_drm_kernel_hotplug_can_wake(self):
        self.assertTrue(hotplug.is_hotplug(HOTPLUG, (0, 1)))
        self.assertTrue(hotplug.is_hotplug(b"ACTION=remove\0SUBSYSTEM=drm\0", (0, 1)))
        self.assertFalse(hotplug.is_hotplug(HOTPLUG, (42, 1)))
        self.assertFalse(hotplug.is_hotplug(HOTPLUG.replace(b"drm", b"usb"), (0, 1)))
        self.assertFalse(hotplug.is_hotplug(HOTPLUG.replace(b"HOTPLUG=1", b"HOTPLUG=0"), (0, 1)))
        self.assertFalse(hotplug.is_hotplug(b"\0garbage", (0, 1)))

    def test_early_wakeup_and_finite_burst(self):
        replay = Replay([event(.10)])
        replay.patch(self)
        log = self.enterContext(patch.object(pulse, "log"))
        watcher = hotplug.HotplugWakeup(True, log)
        self.assertTrue(watcher.wait(.5))
        self.assertAlmostEqual(replay.now, .10)
        now = replay.now
        self.assertFalse(watcher.wait(.5))
        self.assertAlmostEqual(replay.now - now, hotplug.BURST_INTERVAL)
        while replay.now < watcher.burst_until:
            watcher.wait(.5)
        now = replay.now
        self.assertFalse(watcher.wait(.5))
        self.assertAlmostEqual(replay.now - now, .5)
        log.assert_called_once()

    def test_unrelated_traffic_is_ignored_without_busy_wait(self):
        replay = Replay([event(.10, HOTPLUG, (1, 1)),
                         event(.20, HOTPLUG.replace(b"drm", b"usb"))])
        replay.patch(self)
        watcher = hotplug.HotplugWakeup(True, lambda _: None)
        self.assertFalse(watcher.wait(.5))
        self.assertAlmostEqual(replay.now, .5)

    def test_event_storm_rate_limits_scans_and_logs_once_per_burst(self):
        replay = Replay([event(0) for _ in range(100)])
        replay.patch(self)
        log = self.enterContext(patch.object(pulse, "log"))
        watcher = hotplug.HotplugWakeup(True, log)
        for _ in range(10):
            before = replay.now
            self.assertTrue(watcher.wait(.5))
            self.assertGreaterEqual(replay.now - before, hotplug.MIN_SCAN_INTERVAL - .000001)
        self.assertEqual(replay.received, 10)
        log.assert_called_once()

    def test_non_drm_flood_has_bounded_drain(self):
        replay = Replay([event(0, sender=(1, 1)) for _ in range(100)])
        replay.patch(self)
        watcher = hotplug.HotplugWakeup(True, lambda _: None)
        self.assertFalse(watcher.wait(.5))
        self.assertEqual(replay.received, hotplug.MAX_DRAIN)
        self.assertAlmostEqual(replay.now, .5)

    def test_fallback_on_monitor_open_failure(self):
        replay = Replay()
        replay.patch(self)
        with patch.object(hotplug, "open_monitor", side_effect=PermissionError("netlink")), \
                patch.object(pulse, "log") as log:
            watcher = hotplug.HotplugWakeup(True, log)
            self.assertFalse(watcher.wait(.5))
            self.assertAlmostEqual(replay.now, .5)
            self.assertIn("using polling", log.call_args.args[0])

    def test_fallback_on_monitor_receive_failure(self):
        replay = Replay([event(.10)])
        replay.patch(self)
        with patch.object(replay, "recvfrom", side_effect=OSError("monitor overflow")), \
                patch.object(pulse, "log") as log:
            watcher = hotplug.HotplugWakeup(True, log)
            self.assertFalse(watcher.wait(.5))
            self.assertAlmostEqual(replay.now, .5)
            self.assertTrue(replay.closed)
            self.assertIsNone(watcher.monitor)

    def test_disabled_synthetic_monitor_does_not_open_socket(self):
        replay = Replay()
        replay.patch(self)
        with patch.object(hotplug, "open_monitor") as open_monitor:
            watcher = hotplug.HotplugWakeup(False, lambda _: None)
            self.assertFalse(watcher.wait(.1))
            open_monitor.assert_not_called()
            self.assertAlmostEqual(replay.now, .1)


class ReconnectReplayTests(unittest.TestCase):
    def run_sequence(self, events, drm_at, end, enabled=True, pair_at=None):
        replay = Replay(events)
        # Each simulation temporarily patches shared stdlib time/select,
        # preventing cross-contamination when a test compares two policies.
        with patch.object(hotplug, "open_monitor", return_value=replay), \
                patch.object(hotplug.select, "select", side_effect=replay.select), \
                patch.object(hotplug.time, "monotonic", side_effect=replay.monotonic), \
                patch.object(hotplug.time, "sleep", side_effect=replay.sleep), \
                patch.object(pulse, "drm_outputs", side_effect=lambda _: drm_at(replay.now)), \
                patch.object(pulse, "read_pair", side_effect=lambda *_: (
                    pair_at(replay.now) if pair_at else (output(1), output(2)))), \
                patch.object(pulse, "log"), \
                patch.object(pulse.Recovery, "start_pulse", autospec=True) as request:
            rec = pulse.Recovery(Path("/unused-fixture"), [LEFT, RIGHT], .1, 30)

            def pulse_once(recovery, *_):
                recovery.baseline = recovery.reconnect_until = None
                recovery.pulse_not_before = replay.now + pulse.PULSE_COOLDOWN_SECONDS
                return True

            request.side_effect = pulse_once
            wakeup = hotplug.HotplugWakeup(enabled, pulse.log)
            while replay.now < end:
                rec.tick()
                wakeup.wait(.5)
            return [call.args[1:] for call in request.call_args_list]

    def test_short_explicit_dp2_disconnect_between_polls(self):
        # The independent December 17 review measured a 106.66ms missed
        # interval. This deterministic trace uses the same duration.
        end = .20666
        def drm_at(t):
            return state({LEFT: PAIR[LEFT]}) if .10 <= t < end else state()

        self.assertEqual(self.run_sequence([event(.10), event(end)], drm_at, 4, enabled=False), [])
        self.assertEqual(self.run_sequence([event(.10), event(end)], drm_at, 4),
                         [(PAIR, pulse.selection((output(1), output(2)), LOW), LOW)])

    def test_dec30_ddc_order_is_not_authority_if_drm_never_disconnects(self):
        # Actual PowerDevil emitted DP-2 disconnected, then DP-2 connected
        # 5.215303 seconds later, then DP-3 connected .000239 seconds later.
        # The journal is DDC state, not a kernel/sysfs evidence receipt.
        # Model hypothetical kernel wakeups at those instants, but keep
        # DRM connected: it must not pulse without explicit DRM absence.
        events = [event(.10), event(5.315303), event(5.315542)]
        self.assertEqual(self.run_sequence(events, lambda _: state(), 9), [])

    def test_dec30_ddc_order_with_unknown_drm_is_not_authority(self):
        events = [event(.10), event(5.315303), event(5.315542)]
        self.assertEqual(self.run_sequence(
            events, lambda t: None if .10 <= t < 5.315542 else state(), 9), [])

    def test_dec30_ddc_order_with_both_drm_disconnected_does_not_arm(self):
        events = [event(.10), event(5.315303), event(5.315542)]
        self.assertEqual(self.run_sequence(
            events, lambda t: state({}) if .10 <= t < 5.315542 else state(), 9), [])

    def test_hotplug_with_missing_connector_but_no_disconnected_status(self):
        self.assertEqual(self.run_sequence([event(.10), event(.20)],
            lambda t: state({LEFT: PAIR[LEFT]}, set()) if .10 <= t < .20 else state(), 4), [])

    def test_event_wake_does_not_override_a_new_right_rate(self):
        def drm_at(t):
            return state({LEFT: PAIR[LEFT]}) if .10 <= t < .20666 else state()
        def pair_at(t):
            return (output(1), output(2, refresh="high" if t < .20666 else "low"))
        self.assertEqual(self.run_sequence([event(.10), event(.20666)], drm_at, 4,
                                          pair_at=pair_at), [])

    def test_event_wake_does_not_override_a_new_left_profile(self):
        def drm_at(t):
            return state({LEFT: PAIR[LEFT]}) if .10 <= t < .20666 else state()
        def pair_at(t):
            left = output(1)
            if t >= .20666:
                left["settings"]["hdr"] = 0
            return (left, output(2))
        self.assertEqual(self.run_sequence([event(.10), event(.20666)], drm_at, 4,
                                          pair_at=pair_at), [])

    def test_run_opted_in_loop_wakes_on_the_explicit_short_disconnect(self):
        replay = Replay([event(.10), event(.20666)])
        replay.patch(self)
        class EndReplay(Exception):
            pass
        def drm_at(_):
            if replay.now >= 4:
                raise EndReplay
            return state({LEFT: PAIR[LEFT]}) if .10 <= replay.now < .20666 else state()
        def pulse_once(rec, *_):
            rec.baseline = rec.reconnect_until = None
            rec.pulse_not_before = replay.now + pulse.PULSE_COOLDOWN_SECONDS
            return True
        with TemporaryDirectory() as temp, \
                patch.dict(pulse.os.environ, {"KVM_DISPLAY_SETTLE_DELAY_SECONDS": ".1"}), \
                patch.object(pulse, "drm_outputs", side_effect=drm_at), \
                patch.object(pulse, "read_pair", return_value=(output(1), output(2))), \
                patch.object(pulse, "log"), \
                patch.object(pulse.Recovery, "start_pulse", autospec=True, side_effect=pulse_once) as request:
            with self.assertRaises(EndReplay):
                # The netlink fd and every physical-state reader are fake.
                # Only this path enables the production event transport.
                pulse.run(Path("/sys/class/drm"), [LEFT, RIGHT], Path(temp), False)
            request.assert_called_once()
            self.assertEqual(request.call_args.args[1:],
                             (PAIR, pulse.selection((output(1), output(2)), LOW), LOW))

    def test_run_default_observer_wakes_and_reports_without_mutation(self):
        replay = Replay([event(.10), event(.20666)])
        replay.patch(self)
        class EndReplay(Exception):
            pass
        def drm_at():
            if replay.now >= 4:
                raise EndReplay
            return {LEFT: PAIR[LEFT]} if .10 <= replay.now < .20666 else PAIR
        with patch.dict(recover.os.environ, {}, clear=True), \
                patch.object(recover.sys, "argv", ["kvm-display-recover"]), \
                patch.object(recover._hotplug, "open_monitor", return_value=replay), \
                patch.object(recover, "drm_outputs", side_effect=drm_at), \
                patch.object(recover, "report_reconnect") as report, \
                patch.object(recover, "log"), \
                patch.object(recover.os, "execv") as dispatch, \
                patch.object(recover.subprocess, "run") as apply:
            with self.assertRaises(EndReplay):
                recover.run()
            report.assert_called_once_with(RIGHT, PAIR, .8, 12)
            dispatch.assert_not_called()
            apply.assert_not_called()
