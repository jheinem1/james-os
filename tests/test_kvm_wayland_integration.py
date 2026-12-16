"""Run the packaged KVM user unit against a private Wayland protocol server.

In a disposable Fedora systemd environment, install the candidate binaries and
unit at the image paths. Build the fixture with build-kvm-wayland-fixture.sh and
set JAMES_OS_KVM_FIXTURE to its executable path. Tests only change the fixture.
"""

from base64 import b64encode
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

FIXTURE = os.getenv("JAMES_OS_KVM_FIXTURE")
UNIT = "kvm-display-recover.service"
EDIDS = [bytes.fromhex("00ffffffffffff00") + bytes([value]) * 120 for value in (1, 2, 3)]
NAMES = ["DP-3", "DP-2", "DP-4"]


@unittest.skipUnless(FIXTURE, "requires the packaged service and private Wayland fixture")
class PackagedWaylandTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="pr159-")))
        self.runtime = self.root / "run"
        self.runtime.mkdir()
        self.legacy = self.runtime / "james-os-kvm-display-recover/pending-v1.json"
        self.pending = self.legacy.with_name("pending-v2.json")
        self.drm = self.root / "drm"
        self.drm.mkdir()
        for index in (0, 1):
            self.connector(index, "connected")
        self.envfile = Path.home() / ".config/kvm-display-recover.env"
        self.envfile.parent.mkdir(exist_ok=True)
        environment = {
            "XDG_RUNTIME_DIR": self.runtime, "WAYLAND_DISPLAY": "wayland-fixture",
            "KVM_DISPLAY_DRM_ROOT": self.drm,
            "KVM_DISPLAY_LEFT_EDID_SHA256": hashlib.sha256(EDIDS[0]).hexdigest(),
            "KVM_DISPLAY_RIGHT_EDID_SHA256": hashlib.sha256(EDIDS[1]).hexdigest(),
            "KVM_DISPLAY_POLL_INTERVAL_SECONDS": "0.1",
            "KVM_DISPLAY_SETTLE_DELAY_SECONDS": "0.25", "KVM_DISPLAY_SETTLE_ATTEMPTS": "20",
        }
        self.environment = {key: str(value) for key, value in environment.items()}
        with self.envfile.open("x") as output:
            for name, value in environment.items():
                print(f"{name}={value}", file=output)
        self.addCleanup(self.envfile.unlink)
        self.fixture = subprocess.Popen(
            [FIXTURE, str(self.root), "wayland-fixture",
             *(b64encode(edid).decode() for edid in EDIDS[:2])],
            env={**os.environ, "XDG_RUNTIME_DIR": str(self.runtime)},
        )
        self.addCleanup(self.stop_fixture)
        self.addCleanup(self.ctl, "stop", UNIT)
        self.wait(lambda: (self.runtime / "wayland-fixture").is_socket(), "private Wayland socket")

    def stop_fixture(self):
        self.fixture.terminate()
        self.fixture.wait(timeout=5)

    def ctl(self, *args):
        return subprocess.check_output(["systemctl", "--user", *args], text=True).strip()

    def journal(self):
        invocation = self.ctl("show", UNIT, "-p", "InvocationID", "--value")
        return subprocess.check_output(
            ["journalctl", "--user", f"_SYSTEMD_INVOCATION_ID={invocation}",
             "-n", "45", "--no-pager"], text=True)

    def wait(self, test, reason, seconds=12):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if test():
                return
            time.sleep(0.025)
        self.fail(f"Timed out waiting for {reason}\n{self.events()}\n{self.journal()}")

    def connector(self, index, status):
        directory = self.drm / f"card1-{NAMES[index]}"
        directory.mkdir(exist_ok=True)
        (directory / "edid").write_bytes(EDIDS[index])
        self.write(directory / "status", status)

    def write(self, path, value):
        temporary = path.with_suffix(".new")
        temporary.write_text(f"{value}\n")
        temporary.replace(path)

    def scenario(self, mode):
        self.write(self.root / "scenario", mode)

    def events(self):
        path = self.root / "events"
        return path.read_text().splitlines() if path.exists() else []

    def mutations(self):
        return [line for line in self.events() if line.startswith(("mode ", "applied "))]

    def start(self):
        self.ctl("start", UNIT)
        self.wait(lambda: any(line.startswith("enumerated ") for line in self.events()), "baseline read")
        time.sleep(0.15)

    def reconnect(self):
        self.connector(1, "disconnected")
        time.sleep(0.35)
        self.connector(1, "connected")

    def kill_and_restart(self):
        before = self.ctl("show", UNIT, "-p", "MainPID", "--value")
        self.ctl("kill", "--signal=SIGKILL", UNIT)
        self.wait(lambda: self.ctl("show", UNIT, "-p", "MainPID", "--value") not in ("0", before),
                  "systemd automatic restart")

    def assert_no_restore_of_manual_mode(self, expected):
        self.write(self.root / "right-rate", 59997)
        self.ctl("restart", UNIT)
        time.sleep(2)
        self.assertEqual(self.mutations(), expected)
        self.assertEqual((self.root / "right-rate").read_text().strip(), "59997")
        self.assertFalse(self.pending.exists())

    def test_reordered_outputs_and_modes_apply_only_to_right(self):
        self.start()
        self.reconnect()
        self.wait(lambda: "applied DP-2 160000" in self.events(), "right high mode")
        self.wait(lambda: not self.pending.exists(), "confirmed restore consumed")
        self.assertEqual(self.mutations(), ["mode DP-2 59997", "applied DP-2 59997",
                                           "mode DP-2 160000", "applied DP-2 160000"])
        self.assertTrue(any("right-first" in line for line in self.events()))
        self.assertTrue(any("left-first" in line for line in self.events()))

    def test_kill_before_apply_does_not_claim_later_manual_low(self):
        self.start()
        self.scenario("pause-before-apply")
        self.reconnect()
        self.wait(lambda: "create - 0" in self.events(), "transaction created before dispatch")
        self.assertFalse(self.pending.exists())
        self.kill_and_restart()
        self.scenario("normal")
        self.assert_no_restore_of_manual_mode([])

    def test_rejected_downgrade_does_not_claim_later_manual_low(self):
        self.start()
        self.scenario("reject")
        self.reconnect()
        self.wait(lambda: "mode DP-2 59997" in self.events(), "rejected request")
        self.wait(lambda: "KWin did not acknowledge" in self.journal(), "rejection handled")
        self.assertFalse(self.pending.exists())
        self.assert_no_restore_of_manual_mode(["mode DP-2 59997"])

    def test_ack_without_selected_mode_is_not_ownership(self):
        self.start()
        self.scenario("ack-without-readback")
        self.reconnect()
        self.wait(lambda: "without matching output readback" in self.journal(), "readback rejected")
        self.assertFalse(self.pending.exists())
        self.assert_no_restore_of_manual_mode(["mode DP-2 59997"])

    def test_confirmed_pulse_survives_restart(self):
        self.start()
        self.reconnect()
        self.wait(self.pending.is_file, "compositor-confirmed restore record")
        self.assertEqual(json.loads(self.pending.read_text())["phase"], "confirmed")
        self.kill_and_restart()
        self.wait(lambda: "applied DP-2 160000" in self.events(), "restored after restart")
        self.assertEqual(self.mutations(), ["mode DP-2 59997", "applied DP-2 59997",
                                           "mode DP-2 160000", "applied DP-2 160000"])

    def test_confirmed_restore_retries_after_rejection(self):
        self.start()
        self.scenario("reject-restore")
        self.reconnect()
        self.wait(lambda: "KWin did not acknowledge" in self.journal(), "first restore rejected")
        self.assertTrue(self.pending.is_file())
        rejected_record = json.loads(self.pending.read_text())
        self.assertEqual(rejected_record["attempts"], 1)
        self.assertEqual(rejected_record["phase"], "spent")
        rejected = time.monotonic()
        self.scenario("normal")
        self.wait(lambda: "applied DP-2 160000" in self.events(), "restore retried")
        self.assertGreater(time.monotonic() - rejected, 7.5)
        self.assertEqual(self.mutations(), ["mode DP-2 59997", "applied DP-2 59997",
                                           "mode DP-2 160000", "mode DP-2 160000", "applied DP-2 160000"])

    def start_confirmed_pulse(self):
        self.start()
        self.reconnect()
        self.wait(self.pending.is_file, "confirmed pulse")
        record = json.loads(self.pending.read_text())
        self.assertEqual(record["phase"], "confirmed")
        return record

    def test_observed_120_without_160_revokes_before_the_dwell(self):
        record = self.start_confirmed_pulse()
        self.scenario("120-without-160")
        self.wait(lambda: "sample-without-160 DP-2 120000" in self.events(), "120 Hz snapshot")
        self.wait(lambda: "right mode is 3840x2160 at 120 Hz" in self.journal(), "ownership revoked")
        self.assertLess(time.monotonic(), record["after"])
        self.assertFalse(self.pending.exists())
        self.write(self.root / "right-rate", 59997)
        self.scenario("normal")
        time.sleep(max(0, record["after"] - time.monotonic()) + 0.7)
        self.assertEqual(self.mutations(), ["mode DP-2 59997", "applied DP-2 59997"])

    def test_replacement_edid_revokes_a_retry_even_when_original_returns(self):
        self.scenario("reject-restore")
        self.start_confirmed_pulse()
        self.wait(lambda: "explicitly rejected" in self.journal(), "first restore rejected")
        retry_after = json.loads(self.pending.read_text())["retry_after"]
        edid = self.drm / "card1-DP-2/edid"
        replacement = edid.with_suffix(".new")
        replacement.write_bytes(EDIDS[2])
        replacement.replace(edid)
        self.wait(lambda: "DRM topology changed or is ambiguous" in self.journal(), "ownership revoked")
        self.assertFalse(self.pending.exists())
        self.connector(1, "connected")
        self.write(self.root / "right-rate", 59997)
        self.scenario("normal")
        time.sleep(max(0, retry_after - time.monotonic()) + 0.7)
        self.assertEqual(self.mutations(), ["mode DP-2 59997", "applied DP-2 59997",
                                           "mode DP-2 160000"])

    def test_kill_after_accepted_restore_leaves_a_new_user_low_untouched(self):
        self.scenario("pause-after-restore")
        self.start_confirmed_pulse()
        self.wait(lambda: "applied DP-2 160000" in self.events(), "compositor accepted the restore")
        spent = json.loads(self.pending.read_text())
        self.assertEqual(spent["phase"], "spent")
        self.kill_and_restart()
        self.write(self.root / "right-rate", 59997)
        self.scenario("normal")
        self.wait(lambda: not self.pending.exists(), "spent record discarded on restart")
        time.sleep(max(0, spent["retry_after"] - time.monotonic()) + 0.7)
        self.assertEqual(self.mutations(), ["mode DP-2 59997", "applied DP-2 59997",
                                           "mode DP-2 160000", "applied DP-2 160000"])
        self.assertEqual((self.root / "right-rate").read_text().strip(), "59997")

    def test_earlier_confirmed_journal_has_no_restore_authority(self):
        self.pending.parent.mkdir()
        self.pending.write_text('{"phase":"confirmed","attempts":1}')
        self.write(self.root / "right-rate", 59997)
        self.start()
        self.assertIn("discarded a previous or spent pulse record", self.journal())
        self.assertFalse(self.pending.exists())
        self.assertEqual(self.mutations(), [])

    def test_manual_exits_and_unlocks_after_the_third_rejected_restore(self):
        self.scenario("reject-restore")
        with subprocess.Popen(
            ["/usr/bin/kvm-display-recover", "--once"],
            env={**os.environ, **self.environment},
        ) as manual:
            try:
                self.wait(lambda: self.events().count("mode DP-2 160000") == 3,
                          "third restore request", seconds=24)
                self.assertEqual(manual.wait(timeout=1.5), 1)
            finally:
                if manual.poll() is None:
                    manual.kill()
        self.assertFalse(self.pending.exists())
        with self.pending.with_name("lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_no_wayland_socket_leaves_the_service_inert(self):
        with self.envfile.open("a") as output:
            print("WAYLAND_DISPLAY=missing-socket", file=output)
        self.ctl("start", UNIT)
        self.wait(lambda: "cannot connect to the Wayland session socket" in self.journal(),
                  "missing socket handled")
        self.assertEqual(self.ctl("is-active", UNIT), "active")
        self.assertEqual(self.events(), [])
        self.assertFalse(self.pending.exists())

    def test_unknown_status_with_readable_edid_does_not_arm(self):
        self.start()
        self.connector(1, "unknown")
        time.sleep(0.35)
        self.connector(1, "connected")
        time.sleep(1.5)
        self.assertNotIn("create - 0", self.events())
        self.assertEqual(self.mutations(), [])

    def test_legacy_intent_never_authorizes_restore(self):
        self.legacy.parent.mkdir()
        self.legacy.write_text('{"low":[3840,2160,59997],"after":0}')
        self.write(self.root / "right-rate", 59997)
        self.start()
        time.sleep(2)
        self.assertEqual(self.mutations(), [])
        self.assertIn("ignoring pre-confirmation pulse journal", self.journal())

    def test_pre_apply_guards_refuse_mutation(self):
        self.start()
        for scenario, reason in (
            ("missing-mode", "target Wayland timing is missing"),
            ("replaced-edid", "Wayland EDID is ambiguous"),
            ("moved-layout", "Wayland current timings or settings changed"),
            ("dpms-off", "both exact Wayland outputs must report DPMS on"),
        ):
            with self.subTest(scenario=scenario):
                self.scenario(scenario)
                self.reconnect()
                self.wait(lambda: reason in self.journal(), reason)
                self.assertEqual(self.mutations(), [])
                self.scenario("normal")
                self.ctl("stop", UNIT)
                (self.root / "events").unlink()
                self.start()

    def test_configuration_invalidated_at_apply_creates_no_ownership(self):
        self.start()
        self.scenario("invalidate-at-apply")
        self.reconnect()
        self.wait(lambda: "KWin did not acknowledge" in self.journal(), "stale configuration rejected")
        self.assertEqual(self.mutations(), ["mode DP-2 59997"])
        self.assertFalse(self.pending.exists())

    def test_extra_drm_output_blocks_before_transaction(self):
        self.start()
        self.connector(1, "disconnected")
        time.sleep(0.35)
        self.connector(2, "connected")
        self.connector(1, "connected")
        time.sleep(1.5)
        self.assertNotIn("create - 0", self.events())
        self.assertEqual(self.mutations(), [])


if __name__ == "__main__":
    unittest.main()
