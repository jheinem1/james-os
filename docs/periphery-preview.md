# Periphery preview

Periphery is an experimental KWin effect. It shrinks windows as you drag them
toward the screen edges. JamesOS includes it only as an **isolated preview**:
it runs inside its own nested KWin window, never in your desktop compositor.

The preview is optional. An image includes it only when its KWin, Qt,
Gamescope and Python match the qualified build exactly. Otherwise the image
is built without it (see [When it is included](#when-it-is-included)).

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
  start on any other release, even the same upstream version. Images with
  other releases do not include it.
* Fullscreen games, pointer grabs and XWayland windows suspend the effect
  inside the preview. Only one preview output is supported.

## When it is included

The preview is optional. A normal JamesOS update never waits for it.

The image build installs a prebuilt, vendored archive with
[`install_preview.py`](../system/periphery-preview/install_preview.py). It
runs after every package change in the image. First it checks the archive and
every file in it against the qualified hashes. Then it runs the preview's own
exact runtime check:

* KWin, `kwin-common` and `kwin-libs` `6.8.4-1.fc45`
* Qt `qtbase` and `qtdeclarative` `6.11.2-3.fc45`
* Gamescope `3.16.31-1.fc45`
* the bytes of 18 runtime files, including `/usr/bin/python3.15`

The `PERIPHERY_PREVIEW` build argument sets what happens next:

| Mode | Runtime matches | Runtime differs |
| --- | --- | --- |
| `auto` (default) | Included | Omitted. The build continues. |
| `require` | Included | The build fails. |
| `omit` | Omitted | Omitted |

**Omitted means nothing is installed.** There is no command, launcher, menu
entry, autostart file, configuration or license file. `verify-image.sh` fails
the build if any file named like Periphery remains.

Only these two results of the runtime check count as "runtime differs":
a package release other than the pinned one, or a pinned runtime file that is
missing or has other bytes. **Any other error fails the build in every
mode.** This includes a changed or damaged archive, a file that differs from
its receipt, an unexpected file type, preview files that already exist, a
missing `rpm`, a permission error, and a timeout. A failed final
`james-os-periphery-preview --verify` after installation also fails the build.

KWin and Qt come from the pinned Kinoite base. Python and other packages move
with Fedora updates, because `install-packages.sh` installs from the current
repositories. When one of them changes, `auto` builds a normal JamesOS image
without the preview. To bring the preview back, requalify Periphery for the
new runtime and vendor the new archive.

When the preview is included, `verify-image.sh` runs `--verify` in the final
image. It also checks that `periphery_native.so` exists only in the isolated
directory. In both cases it fails if any configuration, autostart,
environment or menu file mentions Periphery.

## Release checks

`build-kinoite.sh` passes the mode to the image build. It then inspects the
built image and records `included` or `omitted`. In CI the mode comes from
the repository variable `PERIPHERY_PREVIEW_MODE`. Without that variable it
is `auto`.

The signed candidate attestation records the result as `peripheryPreview`.
The job summary shows it too. To release a candidate that must contain the
preview, use one or both of these checks:

* Set `PERIPHERY_PREVIEW_MODE=require` before building the candidate. The
  candidate build fails unless the preview is included.
* Run the promote job of **Kinoite checks, candidate, and promotion** with
  `require_periphery_preview` checked. Promotion fails unless the verified attestation says `included`.

A candidate built before this change has no `peripheryPreview` field.
Promotion with `require_periphery_preview` refuses it.

## How it is built

`system/periphery-preview/source/` holds the Periphery source exactly as
qualified. [`SOURCE.sha256`](../system/periphery-preview/SOURCE.sha256) lists
its files. The vendored archive is the qualified build of that source:

| File | SHA-256 |
| --- | --- |
| `periphery_native.so` | `0dc4364db2020ab97438e229401666e38ad076ec7837c6005c1ed0d49618bf87` |
| `periphery-preview-6.8.4-1.fc45.tar.gz` | `10261bd4bd187846bb44946197716c80b0ed58849b26d129cf251d5604c9b98a` |
| `SHA256SUMS` inside the archive | `1f333363652a9795141b30fe813e22fbea183525cf7ed5b553e59ef02b1acf12` |

The JamesOS image build does not compile Periphery or download its
toolchain. To rebuild the archive from source, run:

```sh
docker build -f system/periphery-preview/Containerfile.reproduce \
  --output type=local,dest=periphery-out .
cmp periphery-out/periphery-preview-6.8.4-1.fc45.tar.gz \
  system/periphery-preview/periphery-preview-6.8.4-1.fc45.tar.gz
```

It uses the pinned Fedora 45 image and 683 pinned, signature-checked RPMs.
It fails unless the plugin and the archive match the hashes above.

The Periphery source is GPL-2.0-or-later. When the preview is included, its
license is installed at
`/usr/share/licenses/james-os-periphery-preview/LICENSE`. The bundled PySide6
and Shiboken6 files come from Fedora's signed RPMs. Their licenses are inside
the preview's `bindings/usr/share/licenses/` directory.

## CI

In the **Kinoite checks, candidate, and promotion** workflow:

* **checks** runs on every pull request and push to `main`. It runs
  the unit tests, including the installer's include, omit, drift and
  integrity cases. It does not build images.
* **candidate** runs only for the owner's pushes to
  `release/kinoite45-candidate`. It builds with `PERIPHERY_PREVIEW_MODE`
  (default `auto`) and records the result in the signed attestation.
* **promote** runs only by manual dispatch. It can require an
  included preview.

The separate **Periphery preview source rebuild** workflow runs on pull
requests that change `system/periphery-preview/` and by manual dispatch. It
rebuilds the archive from source and compares it with the vendored copy. It
needs the pinned Fedora RPMs to stay downloadable. It is not part of any OS
image build.

The retired Bazzite publishing workflow did not contain the preview. Its
removal does not affect the isolated Periphery source rebuild or normal Kinoite
release workflow.

## Emergency recovery

The preview never replaces or restarts the desktop compositor. If a preview
window stops responding, close it or press Ctrl+C in its Konsole. You can
also end only the launcher process:

```sh
pkill -TERM -u "$USER" -f '/usr/libexec/james-os/periphery-preview/.*/native/preview\.py$'
```

The launcher then removes its own process group. Desktop apps stay open.

## Qualification

### Optional prebuilt archive

These checks ran on 2026-12-22 in disposable Boat.dev sandbox `bx_xn2j6jwj`
(4 vCPU, 8 GiB) with `.github/release/build-kinoite.sh`, the script CI uses
for candidates. Nothing ran on a physical JamesOS machine.

| Build | Mode | Result |
| --- | --- | --- |
| Commit `fad7dc0` | `require` | Included. Digest `sha256:0382be5333dee414ff71f875b81b095943860313a19e419a064368952f8a1006`. |
| Drift test | `auto` | Omitted. Digest `sha256:6a5b0b972dfe63ed621366b4662fc64b4807d0b4d9950c81445aefb2f3507379`. |
| Drift test | `require` | Build failed: `PERIPHERY_PREVIEW=require, but this image differs: Unexpected /usr/bin/python3.15` |
| Damaged archive | `auto` | Build failed: the archive differs from the qualified archive. |

* The drift test was a local-only commit that vendored the archive qualified
  for Python 3.15.2. The stable image has Python 3.15.3, so the preview's own
  runtime check reported real drift. The damaged-archive test flipped one
  byte of the vendored archive.
* Both successful builds passed `verify-image.sh` and `bootc container lint`
  (12 checks passed, the same 2 existing warnings). Their RPM inventories were
  identical. The inventory hash, `1b0f5d9e…`, is the same as the earlier
  candidate's.
* In the included image, `--verify` passed. The only `periphery_native.so`
  was the isolated copy. There was no menu or autostart entry.
* The omitted image had no `james-os-periphery-preview` command and no file
  or directory named like Periphery anywhere.
* `Containerfile.reproduce` rebuilt the archive from source in 80 seconds. It
  was byte-identical to the vendored copy.
* The unit tests passed with Python 3.12, the version on GitHub's runners.

The installed preview files, the entry point and the license are unchanged
from the build tested below. The boot, login, stale-setting, nested preview,
unload, DRM and rollback checks were not repeated on the new image.

### Previous design: built from source in the image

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
That revision rebuilt the preview from source in a Containerfile stage, which
reproduced both qualified hashes in 224 seconds. The same archive is now
vendored. The installed files are byte-identical.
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

* A candidate build on GitHub's runners. Pull requests run only the unit tests
  and the source rebuild.
* Booting the new candidate images. Only the image build and container
  checks ran for them.
* Any physical JamesOS machine, GPU, display, input device or KVM switch.
* A signed `ostree-image-signed` update through Discover. The guest rebased
  from a local unsigned registry.
* Discover offering this build as an update. It needs a release version bump.
* Hardware rendering. KWin used Mesa llvmpipe in every test.
