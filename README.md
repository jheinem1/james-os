# James OS

A custom [Fedora Kinoite](https://fedoraproject.org/atomic-desktops/kinoite/) image
for a Plasma desktop with native Steam and JamesOS workstation integrations.

The Kinoite 45 image passed its Boat.dev qualification. See the
[migration design](docs/kinoite-45.md) and [Boat test record](docs/kinoite-45-qualification.md)
for the base, package set, and update and rollback behavior.

## Release channels

The default Kinoite channel is `ghcr.io/jheinem1/james-os-kinoite:stable`.
The old `ghcr.io/jheinem1/james-os` Bazzite and `james-os-kinoite-preview-fcb06516`
image repositories are retired from publishing. Existing tags and signed
digests are retained for migration, rollback, and historical qualification;
they no longer receive security or feature updates. Existing Bazzite
installations should migrate to the signed Kinoite stable channel.
Read the [signed migration, updates, and rollback guide](docs/kinoite-stable.md)
before switching.

## Desktop integrations

- **System Update** opens Discover's atomic and Flatpak updates. **Roll Back
  System** selects the previous deployment for the next restart.
- Native Steam, matching Fedora 32-bit graphics libraries, Gamescope,
  ScopeBuddy, and MangoHud are included alongside Tailscale and 1Password.
- The Piper Kirigami installer supports G600 Normal and G-Shift layers and
  keeps the GTK rollback option. See [Piper setup](system/piper-kirigami/README.md).
- Plasma Login Manager offers fingerprint authentication on an empty password
  submission. See [fingerprint login](system/plasmalogin-fingerprint/README.md)
  and [VeriMark support](system/verimark-libfprint/README.md).
- Discord uses the native RPM, Vencord and the KDE session watcher. Dolphin
  has a CPU H.264 encoding action for Discord uploads.

`Containerfile` and `build.sh` define the image. `Justfile` provides tooling
for image builds and disposable VMs. Qualification for this migration runs in
Boat.dev. The [Bazzite baseline](https://github.com/jheinem1/james-os/tree/f0188b8debbb342d8f2c188ebd6ef9c56437be66)
contains the previously published build and its installation instructions.

## ChatGPT browser permissions on Atomic desktops

System Update stages the next image for activation at restart. Run
`sudo james-os-update-chatgpt` for a signed, current-boot app refresh. The
helper refuses downgrades and uses a temporary OSTree `/usr` overlay. Existing
app sessions stay open. Quit and reopen the app to use the new version.
Homebrew upgrades run separately. `james-os-brew` preserves the installed
Homebrew prefix for explicit operations.

The image launcher resolves `CODEX_HOME` to its canonical path before starting
ChatGPT and Codex. This avoids Browser Use's configuration reader rejecting
Kinoite's `/home` symlink when it loads saved website permissions. The default
remains the existing `~/.codex` directory; configuration and history stay in place.

If an existing MCP configuration explicitly sets
`mcp_servers.node_repl.env.CODEX_HOME`, use the canonical path there too (for
example `/var/home/<user>/.codex` on Kinoite). An explicit MCP environment override
takes precedence over the launcher environment. Reconnect the helper after
changing that override. This fix preserves browser permission enforcement.

## KVM display recovery

The image starts `kvm-display-recover.service` with the KDE graphical session.
By default it observes reconnects and lets KDE restore the layout without
changing any display settings. A display
deliberately disabled just before unplugging is indistinguishable from one KDE
failed to restore, so the service only logs the outcome. If KDE does not
restore the display, re-enable it deliberately in System Settings.

The watcher still polls DRM every 0.5 seconds by default, but authenticated
kernel DRM hotplug notifications also wake it immediately and initiate a
bounded 25 ms sampling burst. If netlink monitoring is unavailable it falls
back to polling. A notification alone, including a generic card event, never
authorizes a mode change. The default observer also reports an exact physical
pair that disappears and returns but is only partially represented in KScreen.
It waits for stable connector identities, checks again after the read and
rate-limits reports. This is diagnostic only: a disabled output can be intended,
and a missing output cannot be repaired through KScreen.

Poll and settle timing defaults are in `/etc/kvm-display-recover.env`;
per-user timing overrides can go in `~/.config/kvm-display-recover.env`.
An optional mode reset is available for extended two-monitor layouts where the
right SDR monitor is already set to 3840×2160 at 160 Hz, but can stay black
after a KVM switch. Only after supervised qualification, explicitly set
`KVM_DISPLAY_ENABLE_MODE_PULSE=1` and both `KVM_DISPLAY_LEFT_EDID_SHA256` and
`KVM_DISPLAY_RIGHT_EDID_SHA256` in the per-user environment file to the
SHA-256 hashes of the physical displays' connected `/sys/class/drm/*/edid`
files (not connector names). Hashes saved by earlier versions alone do not
opt in. The shipped default is `KVM_DISPLAY_ENABLE_MODE_PULSE=0`; leaving it
unset, setting it to anything other than `1`, or supplying an invalid pair
keeps the service observe-only. The service then briefly selects the right
monitor's preferred 4K/60 Hz timing and restores 160 Hz after verifying the
same enabled layout, monitor identities, and modes. It requires an explicit
DRM disconnect on the last verified right connector. KWin's Wayland output
and mode objects select the exact target in one mode-only configuration,
with both outputs reporting DPMS on. Restore authority exists only in the
Wayland connection that requested the 60 Hz change and observed both KWin's
acknowledgment and the completed update selecting that exact mode. It ends
when observation is interrupted or an output reports a different mode,
profile, identity, or ambiguous state. That evidence cancels the restore
even when a later event in the same Wayland update returns to the prior
state. The same connection can retry an explicit rejection with unchanged
readback up to three total restore
attempts. Earlier journals are left in place for diagnosis and have no
restore authority. If the pulse is interrupted and the monitor remains at
60 Hz, select the desired refresh in Display Configuration.

See [the supervised KVM test plan](docs/kvm-physical-test.md) for a panel
that reports 160 Hz while showing no picture. Do not persist the opt-in until
a supervised physical test has established both a detectable right-only
reconnect and visible recovery. A DDC notification cannot prove either.

Older per-user systemd overrides pointing to a private executable must be
removed to use the image's implementation; the per-user environment file
only supplies settings and does not replace the executable.

Older setups may still have `kvm-focus-daemon.service` enabled in their home
directory. Both watchers reset the same display, so running them together can
interfere with recovery. The image includes a systemd drop-in that skips the
legacy service whenever `/usr/bin/kvm-display-recover` is installed, including
when the legacy unit itself lives in `~/.config/systemd/user`. The old unit and
scripts are retained.

The guard takes effect when booting the updated image. To retire the duplicate
immediately on an older running image that already has the replacement, run
this as your desktop user:

```bash
systemctl --user disable --now kvm-focus-daemon.service
```

Confirm `kvm-display-recover.service` is active with
`systemctl --user is-active kvm-display-recover.service`. Disabling the duplicate
does not require a display reset, desktop restart, or reboot.

## Periphery preview (isolated, off by default)

`james-os-periphery-preview` opens the experimental Periphery KWin effect in
its own nested KWin window. The desktop compositor never loads it, even with
an old `periphery_nativeEnabled=true` setting. Close the window or press
Ctrl+C to exit. It works only with KWin `6.8.4-1.fc45`. The preview is
optional: when an update changes KWin, Qt, Gamescope or Python, the image is
built without any preview files. Release builds can require it with
`PERIPHERY_PREVIEW_MODE=require`. See the [preview guide](docs/periphery-preview.md).

## KWin MCP user installation

Run `james-os-install-kwin-mcp` as your desktop user (without sudo) to install
[the customized KWin MCP server](https://github.com/jheinem1/kwin-mcp-mcp2).
The installer verifies the SHA-256 of the bundled wheel, backs up any existing
uv tool environment, and updates the user-level tool. It keeps any newer
installed release and checks the installed program files when the versions
match. If installation or startup verification fails, it restores the previous
environment and entrypoints. The image includes the wheel, installer, and native
build dependencies.

Run `james-os-install-kwin-mcp --version` to inspect the bundled release and source
commit. The bundled build includes exact-window screenshots and guarded semantic
actions. Exact Qt actions and text edits require an opted-in private session
with a registered provider. Reconnect the MCP client after installing. The
existing `~/.local/bin/kwin-mcp` command remains the normal MCP entrypoint
(unless you configured a different uv tool bin directory).

For a separate four-tool stdio connection, use `kwin-mcp --agent`. The
profile exposes `desktop`, `windows`, `inspect_window` and `act`. It starts
disconnected. Running `kwin-mcp` without arguments keeps the existing tool set.

Prefer a private virtual session. Attaching to a live session starts read-only.
For an explicitly requested foreground task, the user can grant **KWin MCP**
temporary keyboard and pointer access in KDE's Remote Desktop prompt. This
controls the seat and can move the pointer. The agent checks the active window
UUID, a fresh image and explicit permission for each action. A change of focus
or a locked session invalidates access. The grant lasts at most two minutes.
See the [bundle and agent guide](system/kwin-mcp/README.md).

Booting a new image refreshes the bundled wheel. Run
`james-os-install-kwin-mcp` as your user to update an existing uv installation,
then reconnect the client. System updates and rollbacks leave that user tool
environment in place. A temporary launcher that selects a wheel directly from
the image can use it on the next connection while the uv environment retains
its installed version.

To apply this on an older JamesOS image that already has uv and the native
Python build dependencies, run the same installer from a checkout:

```bash
bash system/usr_bin__james-os-install-kwin-mcp
```

Backups are stored under `${XDG_STATE_HOME:-~/.local/state}/james-os/kwin-mcp`.
To revert a successful install, disconnect the MCP client, move the current
`kwin-mcp` directory out of `uv tool dir`, and extract the chosen backup into
that directory. The uv entrypoint symlinks then point at the restored
environment.
