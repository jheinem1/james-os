"""Wake the KVM observer on kernel DRM activity without trusting event intent.

An event is only a reason to read sysfs now. Connector presence, EDID,
configuration, and pulse ownership remain the caller's responsibility.
"""
import select
import socket
import time

NETLINK_KOBJECT_UEVENT = 15
BURST_SECONDS = 1.2
BURST_INTERVAL = 0.025
MIN_SCAN_INTERVAL = 0.020
MAX_DRAIN = 64


def is_hotplug(data, sender):
    """Only accept kernel-originated DRM add/remove or explicit hotplug."""
    if not sender or sender[0] != 0:
        return False
    props = dict(field.split(b"=", 1) for field in data.split(b"\0") if b"=" in field)
    return props.get(b"SUBSYSTEM") == b"drm" and (
        props.get(b"ACTION") in (b"add", b"remove")
        or props.get(b"ACTION") == b"change" and props.get(b"HOTPLUG") == b"1"
    )


def open_monitor():
    monitor = socket.socket(socket.AF_NETLINK, socket.SOCK_DGRAM, NETLINK_KOBJECT_UEVENT)
    try:
        monitor.setblocking(False)
        # Group 1 contains kernel uevents, not user-space udev notifications.
        # Automatic netlink PID lets observer and diagnostics coexist.
        monitor.bind((0, 1))
    except BaseException:
        monitor.close()
        raise
    return monitor


class HotplugWakeup:
    def __init__(self, enabled, log):
        self.log = log
        self.monitor = None
        self.burst_until = 0.0
        if enabled:
            try:
                self.monitor = open_monitor()
            except (AttributeError, OSError) as exc:
                self.log(f"kernel DRM hotplug monitoring unavailable; using polling ({exc})")

    def close(self):
        if self.monitor is not None:
            self.monitor.close()
            self.monitor = None

    def wait(self, poll):
        """Wait until the next poll or an event; return True for a DRM wake.

        A finite burst samples transient kernel/EDID state. Even an event
        storm cannot cause an unbounded drain or a zero-delay scan loop.
        """
        if self.monitor is None:
            time.sleep(poll)
            return False
        start = time.monotonic()
        interval = min(poll, BURST_INTERVAL) if start < self.burst_until else poll
        deadline = start + interval
        try:
            consumed = 0
            while consumed < MAX_DRAIN:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                ready, _, _ = select.select([self.monitor], [], [], remaining)
                if not ready:
                    return False
                while consumed < MAX_DRAIN:
                    try:
                        data, address = self.monitor.recvfrom(8192)
                    except BlockingIOError:
                        break
                    consumed += 1
                    if is_hotplug(data, address):
                        now = time.monotonic()
                        if now >= self.burst_until:
                            self.burst_until = now + BURST_SECONDS
                            self.log("kernel DRM hotplug observed; sampling connector status")
                        # Rate-limit even queued events. Normal configured
                        # polls remain unchanged (including shorter test polls).
                        floor = min(poll, MIN_SCAN_INTERVAL)
                        time.sleep(max(0, floor - (now - start)))
                        return True
            # Bound uninteresting traffic too. A hotplug queued behind it
            # still gets a normal poll or another wake on the next iteration.
            time.sleep(max(0, deadline - time.monotonic()))
            return False
        except OSError as exc:
            self.log(f"kernel DRM hotplug monitoring stopped; using polling ({exc})")
            self.close()
            self.burst_until = 0.0
            time.sleep(max(0, start + poll - time.monotonic()))
            return False
