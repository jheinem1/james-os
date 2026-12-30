"""Ensure reconnect monitoring never mutates the desktop."""

from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


path = Path(__file__).resolve().parents[1] / "system/usr_bin__kvm-display-recover"
loader = SourceFileLoader("kvm_recover", str(path))
spec = spec_from_loader(loader.name, loader)
recover = module_from_spec(spec)
loader.exec_module(recover)


class ReconnectTests(unittest.TestCase):
    def test_manual_without_opt_in_exits_instead_of_observing(self):
        with patch.dict(recover.os.environ, {}, clear=True), \
                patch.object(recover.sys, "argv", ["kvm-display-recover", "--once"]), \
                patch.object(recover, "drm_outputs") as scan:
            self.assertEqual(recover.run(), 1)
            scan.assert_not_called()

    def test_hash_only_and_nonexact_flags_remain_observe_only(self):
        class ObserverStarted(Exception):
            pass

        pair = {"KVM_DISPLAY_LEFT_EDID_SHA256": "a" * 64,
                "KVM_DISPLAY_RIGHT_EDID_SHA256": "b" * 64}
        for value in (None, "0", "true", "yes", "2", " 1", "1 "):
            with self.subTest(flag=value):
                env = dict(pair)
                if value is not None:
                    env["KVM_DISPLAY_ENABLE_MODE_PULSE"] = value
                with patch.dict(recover.os.environ, env, clear=True), \
                        patch.object(recover.sys, "argv", ["kvm-display-recover"]), \
                        patch.object(recover.os, "execv") as execute, \
                        patch.object(recover._hotplug, "HotplugWakeup"), \
                        patch.object(recover, "drm_outputs", side_effect=ObserverStarted), \
                        patch.object(recover, "log") as logs:
                    with self.assertRaises(ObserverStarted):
                        recover.run()
                    execute.assert_not_called()
                    self.assertTrue(any("no explicit mode-pulse opt-in" in call.args[0]
                                        for call in logs.call_args_list))

    def test_manual_hash_only_is_blocked_before_io(self):
        with patch.dict(recover.os.environ, {"KVM_DISPLAY_LEFT_EDID_SHA256": "a" * 64,
                                             "KVM_DISPLAY_RIGHT_EDID_SHA256": "b" * 64}, clear=True), \
                patch.object(recover.sys, "argv", ["kvm-display-recover", "--once"]), \
                patch.object(recover.os, "execv") as execute, \
                patch.object(recover, "drm_outputs") as scan:
            self.assertEqual(recover.run(), 1)
            execute.assert_not_called()
            scan.assert_not_called()

    def test_explicit_flag_and_valid_pair_exec_worker(self):
        class WorkerInvoked(Exception):
            pass

        with patch.dict(recover.os.environ, {"KVM_DISPLAY_ENABLE_MODE_PULSE": "1",
                                             "KVM_DISPLAY_LEFT_EDID_SHA256": "a" * 64,
                                             "KVM_DISPLAY_RIGHT_EDID_SHA256": "b" * 64}, clear=True), \
                patch.object(recover.sys, "argv", ["kvm-display-recover", "--once"]), \
                patch.object(recover.os, "execv", side_effect=WorkerInvoked) as execute, \
                patch.object(recover, "drm_outputs") as scan:
            with self.assertRaises(WorkerInvoked):
                recover.run()
            path = "/usr/libexec/james-os-kvm-mode-pulse"
            execute.assert_called_once_with(path, [path, "--once"])
            scan.assert_not_called()

    def test_explicit_flag_with_missing_invalid_or_duplicate_hash_stays_inert(self):
        for left, right in (("", "b" * 64), ("a" * 64, "a" * 64),
                            ("A" * 64, "b" * 64), ("x", "y")):
            with self.subTest(left=left, right=right), \
                    patch.dict(recover.os.environ, {"KVM_DISPLAY_ENABLE_MODE_PULSE": "1",
                                                    "KVM_DISPLAY_LEFT_EDID_SHA256": left,
                                                    "KVM_DISPLAY_RIGHT_EDID_SHA256": right}, clear=True), \
                    patch.object(recover.sys, "argv", ["kvm-display-recover", "--once"]), \
                    patch.object(recover.os, "execv") as execute, \
                    patch.object(recover, "drm_outputs") as scan:
                self.assertEqual(recover.run(), 1)
                execute.assert_not_called()
                scan.assert_not_called()

    def simulate(self, samples, kde_samples):
        class EndSimulation(Exception):
            pass

        def sample():
            try:
                return next(iterator)
            except StopIteration as exc:
                raise EndSimulation from exc

        iterator = iter(samples)
        with patch.object(recover, "drm_outputs", side_effect=sample), \
                patch.object(recover, "read_state", side_effect=kde_samples) as query, \
                patch.object(recover.time, "sleep"), patch.object(recover, "log") as logs, \
                patch.object(recover._hotplug, "HotplugWakeup"), \
                patch.object(subprocess, "run") as apply, \
                patch.dict(recover.os.environ, {"KVM_DISPLAY_SETTLE_ATTEMPTS": "2"}):
            with self.assertRaises(EndSimulation):
                recover.run()
            apply.assert_not_called()
        return query, logs

    def test_explicit_disable_immediately_before_unplug_is_not_reenabled(self):
        both = {"acer": "DP-3", "gigabyte": "DP-2"}
        peer = {"gigabyte": "DP-2"}
        # The explicit disable occurs between two DRM polls. The only KDE
        # observations occur after reconnect and both see it still disabled.
        disabled = {"acer": {"enabled": False}, "gigabyte": {"enabled": True}}
        query, logs = self.simulate([both, peer, both, both, both], [disabled, disabled])
        self.assertEqual(query.call_count, 2)
        self.assertIn("left unchanged", logs.call_args.args[0])

    def test_normal_reconnect_already_enabled_is_left_alone(self):
        both = {"acer": "DP-3", "gigabyte": "DP-2"}
        peer = {"gigabyte": "DP-2"}
        switched = {"acer": "DP-2", "gigabyte": "DP-3"}
        enabled = {"acer": {"enabled": True}, "gigabyte": {"enabled": True}}
        query, logs = self.simulate([both, peer, switched, switched], [enabled])
        query.assert_called_once_with(switched)
        self.assertIn("DP-2 reconnected and is enabled", logs.call_args.args[0])

    def test_multiple_disconnects_are_ambiguous(self):
        both = {"acer": "DP-3", "gigabyte": "DP-2"}
        peer = {"gigabyte": "DP-2"}
        query, _ = self.simulate([both, {}, peer, both], [])
        query.assert_not_called()

    def test_replaced_monitor_is_not_matched_as_same(self):
        both = {"acer": "DP-3", "gigabyte": "DP-2"}
        peer = {"gigabyte": "DP-2"}
        replacement = {"other": "DP-3", "gigabyte": "DP-2"}
        query, _ = self.simulate([both, peer, replacement], [])
        query.assert_not_called()


    def test_default_observer_reports_partial_topology_after_full_return(self):
        class EndSimulation(Exception):
            pass

        both = {"acer": "DP-3", "gigabyte": "DP-2"}
        samples = iter([both, both, {}, both, both, both])
        def scan():
            try:
                return next(samples)
            except StopIteration as exc:
                raise EndSimulation from exc
        with patch.object(recover, "drm_outputs", side_effect=scan), \
                patch.object(recover.time, "monotonic", side_effect=[0, 2, 3, 4, 6]), \
                patch.object(recover, "query_outputs", return_value={"DP-2": {"enabled": True}}) as query, \
                patch.object(recover, "read_state") as pair_query, \
                patch.object(recover, "log") as logs, \
                patch.object(recover._hotplug, "HotplugWakeup"), \
                patch.object(subprocess, "run") as apply, \
                patch.dict(recover.os.environ, {}, clear=True):
            with self.assertRaises(EndSimulation):
                recover.run()
            pair_query.assert_not_called()
            query.assert_called_once()
            apply.assert_not_called()
            self.assertIn("missing from KScreen: DP-3", logs.call_args.args[0])


class DrmIdentityTests(unittest.TestCase):
    def test_identical_edids_are_ambiguous(self):
        with tempfile.TemporaryDirectory() as root:
            for name in ("card1-DP-2", "card1-DP-3"):
                connector = Path(root) / name
                connector.mkdir()
                (connector / "status").write_text("connected\n")
                (connector / "edid").write_bytes(bytes.fromhex("00ffffffffffff00") + bytes(120))
            self.assertIsNone(recover.drm_outputs(Path(root)))

    def test_unknown_status_is_not_an_explicit_disconnect(self):
        with tempfile.TemporaryDirectory() as root:
            connector = Path(root) / "card1-DP-2"
            connector.mkdir()
            (connector / "status").write_text("unknown\n")
            self.assertIsNone(recover.drm_outputs(Path(root)))

    def test_no_edid_does_not_guess_identity(self):
        with tempfile.TemporaryDirectory() as root:
            connector = Path(root) / "card1-DP-2"
            connector.mkdir()
            (connector / "status").write_text("connected\n")
            (connector / "edid").write_bytes(b"")
            self.assertIsNone(recover.drm_outputs(Path(root)))


class TopologyDiagnosticTests(unittest.TestCase):
    BOTH = {"acer": "DP-3", "gigabyte": "DP-2"}
    RIGHT = {"DP-2": {"enabled": True}}

    def setUp(self):
        from unittest.mock import Mock
        self.diag = recover.TopologyDiagnostic()
        self.query = Mock(return_value=self.RIGHT)
        self.rescan = Mock(return_value=self.BOTH)
        self.log = Mock()

    def tick(self, connectors, now):
        self.diag.tick(connectors, now, self.query, self.rescan, self.log)

    def returned(self):
        self.tick(self.BOTH, 0)
        self.tick(self.BOTH, 2)
        self.tick({}, 3)
        self.tick(self.BOTH, 4)
        self.tick(self.BOTH, 5.99)
        self.query.assert_not_called()
        self.tick(self.BOTH, 6)

    def test_real_both_disconnected_then_only_right_exported(self):
        self.returned()
        self.query.assert_called_once()
        self.log.assert_called_once()
        self.assertIn("missing from KScreen: DP-3", self.log.call_args.args[0])
        self.tick(self.BOTH, 30)
        self.query.assert_called_once()

    def test_healthy_pair_does_not_report(self):
        self.query.return_value = {**self.RIGHT, "DP-3": {"enabled": True}}
        self.returned()
        self.log.assert_not_called()

    def test_intentionally_disabled_is_ambiguous_not_autofixed(self):
        self.query.return_value = {**self.RIGHT, "DP-3": {"enabled": False}}
        self.returned()
        self.assertIn("KScreen disabled: DP-3", self.log.call_args.args[0])
        self.assertIn("left unchanged", self.log.call_args.args[0])

    def test_registry_unavailable_not_inferred_as_missing(self):
        self.query.return_value = None
        self.returned()
        self.assertIn("registry unavailable", self.log.call_args.args[0])

    def test_foreign_registry_output_not_inferred_as_missing(self):
        self.query.return_value = {**self.RIGHT, "DP-1": {"enabled": True}}
        self.returned()
        self.assertIn("unrelated outputs", self.log.call_args.args[0])

    def test_stale_query_discarded(self):
        self.rescan.return_value = {}
        self.returned()
        self.log.assert_not_called()

    def test_new_edid_or_connector_invalidates_known_pair(self):
        for alternate in ({"another": "DP-3", "gigabyte": "DP-2"},
                          {"acer": "DP-1", "gigabyte": "DP-2"}):
            with self.subTest(alternate=alternate):
                self.setUp()
                self.tick(self.BOTH, 0)
                self.tick(self.BOTH, 2)
                self.tick({}, 3)
                self.tick(alternate, 4)
                self.tick(alternate, 8)
                self.query.assert_not_called()

    def test_unknown_snapshot_invalidates_known_pair(self):
        self.tick(self.BOTH, 0)
        self.tick(self.BOTH, 2)
        self.tick({}, 3)
        self.tick(None, 4)
        self.tick(self.BOTH, 5)
        self.tick(self.BOTH, 8)
        self.query.assert_not_called()

    def test_repeat_cycles_are_rate_limited(self):
        self.returned()
        self.tick({}, 7)
        self.tick(self.BOTH, 8)
        self.tick(self.BOTH, 10)
        self.query.assert_called_once()
        self.tick(self.BOTH, 36)
        self.assertEqual(self.query.call_count, 2)

    def test_storm_does_not_query_until_stable(self):
        self.tick(self.BOTH, 0)
        self.tick(self.BOTH, 2)
        for n in range(3, 103):
            self.tick({}, n)
            self.tick(self.BOTH, n + .1)
        self.query.assert_not_called()
        self.tick(self.BOTH, 105)
        self.query.assert_called_once()


if __name__ == "__main__":
    unittest.main()
