# Periphery preview

Periphery is an experimental KWin effect. It shrinks windows as you drag them
toward the screen edges. JamesOS includes it only as an **isolated preview**:
it runs inside its own nested KWin window, never in your desktop compositor.

The image does not load, enable, autostart or configure Periphery on the
desktop. There is no menu entry. The plugin files live under
`/usr/libexec/james-os/periphery-preview/`, which is outside every KWin and
Qt plugin path. The desktop KWin cannot find the effect there, even if an old
`periphery_nativeEnabled=true` line remains in `~/.config/kwinrc`.

## Try it

Open Konsole in a Plasma Wayland session and run:

```sh
james-os-periphery-preview
```

A new window opens with a private KWin and four demo apps. Drag a demo window
toward an edge of that window to see the effect. Your own windows, settings
and running apps are not affected.

To exit, do one of these:

* Close the nested KWin window.
* Press Ctrl+C in the Konsole window that started it.

The preview then stops its demo apps and private compositor and deletes its
temporary directory under `/tmp`. Nothing is left in your home directory.

`james-os-periphery-preview --verify` checks the installed files and this
system's KWin, Qt and Gamescope without starting anything.

## Limits

* **Not a desktop effect.** The plugin refuses to load on the physical
  display backend (DRM). It loads only in a nested or virtual KWin that the
  launcher starts with its own private D-Bus session.
* **One exact KWin build.** The plugin uses KWin's private effect interface.
  The preview is built and qualified for KWin `6.8.4-1.fc45`, Qt
  `6.11.2-3.fc45` and Gamescope `3.16.31-1.fc45`. The launcher refuses to
  start on any other release, even the same upstream version.
* Fullscreen games, pointer grabs and XWayland windows suspend the effect
  inside the preview. Only one preview output is supported.

## How it is built

`system/periphery-preview/source/` holds the Periphery source exactly as
qualified. [`SOURCE.sha256`](../system/periphery-preview/SOURCE.sha256) lists
its files. The `periphery-preview` stage in the [Containerfile](../Containerfile)
rebuilds it in the pinned Fedora 45 image with 683 pinned, signature-checked
RPMs. The build fails unless the plugin and the packaged preview archive match
the qualified bytes:

| File | SHA-256 |
| --- | --- |
| `periphery_native.so` | `0dc4364db2020ab97438e229401666e38ad076ec7837c6005c1ed0d49618bf87` |
| `periphery-preview-6.8.4-1.fc45.tar.gz` | `10261bd4bd187846bb44946197716c80b0ed58849b26d129cf251d5604c9b98a` |

`verify-image.sh` then runs `james-os-periphery-preview --verify` in the final
image. It checks the exact KWin, Qt and Gamescope package releases and the
bytes of 18 runtime files, including `/usr/bin/python3.15`.
**The JamesOS build fails if any of them change.** KWin and Qt come from the
pinned Kinoite base. Python moves with Fedora updates because `python3-devel`
is installed from the current repositories. When one changes, requalify and
rebuild Periphery for it, or remove the preview from the image. The image
check also fails if the module appears anywhere else, or if any
configuration, autostart, environment or menu file mentions Periphery.

The Periphery source is GPL-2.0-or-later. Its license is installed at
`/usr/share/licenses/james-os-periphery-preview/LICENSE`. The bundled PySide6
and Shiboken6 files come from Fedora's signed RPMs. Their licenses are inside
the preview's `bindings/usr/share/licenses/` directory.

## Emergency recovery

The preview never replaces or restarts the desktop compositor. If a preview
window stops responding, close it or press Ctrl+C in its Konsole. You can
also end only the launcher process:

```sh
pkill -TERM -u "$USER" -f '/usr/libexec/james-os/periphery-preview/.*/native/preview\.py$'
```

The launcher then removes its own process group. Desktop apps stay open.

## Qualification

These checks ran on 2026-12-21 in disposable Boat.dev sandbox `bx_3f4c79zw`
(4 vCPU, 8 GiB). Nothing ran on a physical JamesOS machine.

**Requalified preview.** The first image build failed closed. The stable
`45.20261219.1` image already ships `python3-3.15.3-1.fc45`, and the guard
rejected the archive qualified with Python 3.15.2. Periphery revision
`8f11b94` pinned the new interpreter only. Its pinned toolchain rebuilt a
byte-identical module, passed all 28 qualification stages with their original
check counts, and passed the packaged launcher and dual-4K Gamescope tests.
All 232 audited runtime files matched between that toolchain and this image.

**Image build.** Commit `04cb85f` was built with
`.github/release/build-kinoite.sh`, the same script CI uses for candidates.
The Periphery stage reproduced both qualified hashes in 224 seconds.
`verify-image.sh` and `bootc container lint` passed. The candidate manifest
digest was `sha256:afa128b6554d7ad77957abf996d4f3b8a5ddf05b27399b7801f7cc714ae2f2e0`.
Its RPM set differs from stable only by Fedora's `llvm-libs` and
`llvm-filesystem` 23.1.8-2 update.

**Launcher in the image.** In a container from the candidate, the packaged
lifecycle suite drove `/usr/bin/james-os-periphery-preview` inside an outer
virtual KWin. It passed refusal of missing and mismatched bus markers, timed
exit, an independent unload that kept every app alive, closing the window,
ending the launcher, and Gamescope fullscreen with and without a pointer
grab. The harness added only a test user and a compiled Gamescope input probe.

**Upgrade and rollback.** A disk built from the stable image booted under
nested QEMU with a virtio GPU, so the desktop KWin used the DRM backend. Before
the first login, the test user's `~/.config/kwinrc` got
`periphery_nativeEnabled=true`. The guest then rebased to the candidate and
rebooted with SELinux enforcing.

* `--verify` passed. The only `periphery_native.so` was the isolated copy.
* At login and again after `org.kde.KWin.reconfigure`, the desktop KWin kept
  the same process. It did not list, support, load or map Periphery, and
  `loadEffect periphery_native` returned false.
* From Konsole, `james-os-periphery-preview` opened the nested window with
  its demo apps. The nested KWin used the Wayland backend on a private bus
  with the effect loaded. The desktop KWin still had not loaded or mapped it.
* Unloading the effect over the private bus left the nested KWin and all
  five apps running. Alt+F4 on the nested window, Ctrl+C in Konsole, and the
  `pkill` command above each removed every preview process and temporary
  directory. Nothing was left in the home directory.
* On an active seat0 tty3 session, the same private-bus setup asked KWin on
  the DRM backend to load the effect. It was reported unsupported and was not
  constructed, while KWin's stock `invert` effect loaded. On the virtual
  backend it loaded. This DRM KWin found no outputs in the guest. The earlier
  Periphery seat lab showed the same refusal with one connected output.
* `rpm-ostree rollback` booted the stable digest again. The preview files were
  gone. No Periphery file remained in `/etc` or `/tmp`. The stale `kwinrc` line
  stayed in the home directory, and the stable desktop KWin ignored it.

**Fresh install.** A second disk built directly from the candidate booted
the same digest with SELinux enforcing. The stale `kwinrc` line was in place
before the first login. The desktop KWin ignored it at login and after
`reconfigure`. Running `james-os-periphery-preview` from Konsole loaded the
effect only in the nested KWin. Closing the window removed every preview
process and temporary directory.

The guests needed three test-only changes: SSH was enabled, a local registry
was allowed for the rebase, and `/etc/plasma-setup-done` skipped Plasma's
first-run wizard.

## Not verified

* Any physical JamesOS machine, GPU, display, input device or KVM switch.
* A signed `ostree-image-signed` update through Discover. The guest rebased
  from a local unsigned registry.
* Discover offering this build as an update. It needs a release version bump.
* Hardware rendering. KWin used Mesa llvmpipe in every test.
