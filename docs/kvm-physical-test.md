# Supervised KVM test

Use this plan when the right panel is black while KDE reports it enabled
at its intended 4K/160 Hz timing. PowerDevil can see the display reconnect
and reach it over DDC even if the service logs no reconnect. DDC, DPMS, and
KWin's selected mode describe control and configuration state. Ask the
person at the display whether the panel actually recovered. A monitor
left at 60 Hz after an interrupted pulse needs a separate refresh check.

## Capturing a missed reconnect

The original observer polls DRM every 0.5 seconds by default. A tested
106.66 ms synthetic disconnect between two polls was missed. The updated
observer and optional recovery also wake on kernel DRM add/remove or
HOTPLUG=1 notifications, and shorten the polling interval to 25 ms for a bounded 1.2-second
burst (rate-limited and with polling fallback if monitoring is unavailable).
A deterministic replay captures the short explicit right-only disconnect
that the original timer misses.

The notifier does not determine which connector disconnected, whether a
monitor is black, or whether a user intended a new mode. A reconnect log
requires a unique missing EDID followed by the original EDID set, and an
automatic pulse additionally requires explicit right-connector disconnected
status and unchanged verified profile on return. A multi-output transition
can invalidate the candidate, or unreadable EDID can make the result
ambiguous. A uevent can arrive after the transient status or while another
query is settling, and the physical KVM may not report any DRM disconnect at
all; a DDC-reported disconnect is not necessarily a DRM disconnect.
The incident report does not establish which occurred. Never substitute a
generic hotplug or DDC event for the explicit DRM state guard.

The default observer separately reports a full known pair returning with
only one enabled in KScreen, including the case where both outputs vanished
and the left output never reappeared in the compositor registry. It learns
an in-session exact two-EDID/connector pair, waits for two stable seconds
after return, makes a bounded read, checks the physical pair again, and
rate-limits diagnostic reports. Different/unknown identities invalidate the
observation. It cannot distinguish an intentionally disabled output, never
requests a rescan, and never authorizes a mode reset. The opt-in right-pulse
worker is unchanged.

For diagnostics, start kernel and udev capture before the normal KVM switch.
Keep the DRM event even if it only identifies the card or the immediate
snapshot returns the same connector map. Take a snapshot at the event and
again after the connector and compositor settle. A diagnostic collector
should timestamp events and snapshots with the same monotonic clock,
record connector additions and removals independently, and record explicit
`disconnected`, `unknown`, missing status, and unavailable EDID separately.
Keep the last verified connector-to-EDID mapping across unreadable windows
for correlation, and verify the identity again before calling it a matched
reconnect. For brief or simultaneous connector changes, preserve each
event and report ambiguous attribution. Collect completed KWin Wayland
output and DPMS events from the verified user session alongside DRM and
PowerDevil. An event can justify a diagnostic snapshot. Authorization for
a mode reset still requires the guarded pair and a deliberate trigger.

Use separate terminals for these read-only captures:

```sh
udevadm monitor --kernel --udev --subsystem-match=drm --property
journalctl --user --follow -o short-monotonic \
  -u kvm-display-recover.service -u plasma-powerdevil.service
```

## Owner-assisted validation

1. In an agreed test window, use the left display for the capture terminals
   and keep KDE Display Configuration available there. Stop any activity
   that would be disrupted by a display mode change. Record both EDID
   hashes, connector names, selected timings, layout, scale, HDR, VRR and
   color settings. Verify the picture on both panels.
2. With the service in observe-only mode, have the owner switch away and back
   once in his usual way. Note the times and whether each panel shows a
   picture. Correlate the kernel event, PowerDevil, connector status and
   EDID, and completed KWin output updates. If there is no confirmed
   disconnect, record that outcome even when a reconnect signal arrives.
3. If the owner confirms a black picture at 160 Hz and agrees to one reset,
   first verify the same enabled EDID pair, unchanged layout, and right
   SDR with DPMS on. From the left display, change only the right refresh
   to its verified 4K/60 Hz timing and back to 4K/160 Hz. Note the picture
   after each leg and read back both panels' settings. Stop if the identity,
   layout, or selected rate changes unexpectedly. If the pulse is
   interrupted and the right panel remains at 60 Hz, explicitly select
   the desired rate in Display Configuration when the display is available.
4. A useful scripted opt-in is one supervised `kvm-display-recover --once`
   with `KVM_DISPLAY_ENABLE_MODE_PULSE=1` and the two verified EDID hashes
   supplied explicitly in the command environment, after the packaged candidate clears
   review and in a session where the watcher is stopped so it releases
   the lock. Apply the same picture and settings checks. Check that the
   command exits and that a subsequent deliberate rate selection persists.
   The packaged default is observe-only (`KVM_DISPLAY_ENABLE_MODE_PULSE=0`);
   an older hash-only configuration does not authorize a pulse. If needed,
   set the explicit flag only for the one supervised command. Keep unattended
   mode resets disabled until a supervised run shows that
   the reset returns the picture and that the observed disconnect signal
   is suitable for this pair. An unchanged 160 Hz state plus a generic
   hotplug or DDC report is grounds to record evidence, not to pulse.
