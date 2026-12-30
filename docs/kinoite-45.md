# JamesOS on Fedora Kinoite 45

The x86_64 migration image is built from [Containerfile](../Containerfile). The Bazzite reference build at `1bc51d96c3df3454bda369b0a765a97cfa1859e8` is the migration's parent and remains available in Git history.

## Base and provenance

| Input | Identity |
| --- | --- |
| Fedora Atomic Desktops manifest | [f45 Kinoite manifest](https://forge.fedoraproject.org/atomic-desktops/config/src/commit/974149ec751996e9d80dee69512551bc6b57ce9e/kinoite.yaml) at `974149ec751996e9d80dee69512551bc6b57ce9e` |
| Official Fedora Kinoite OSTree | `fedora:fedora/45/x86_64/kinoite` |
| Prototype base | `quay.io/fedora-ostree-desktops/kinoite@sha256:7b8ac1f1390044b38c8e4abd9cb01f467bc8b794d0d06a232d427274ab460013` |
| Prototype version and embedded OSTree commit | `45.20261207.0`, `d7945464e3029c6e8234b86eadda457e109415a2dbc1d717d01be5e455778480` |
| Bazzite stable source at comparison | `45.20261207`, [revision 924340e](https://github.com/ublue-os/bazzite/tree/924340efd05423211a460ddf516a6e313c011ec3) |

The Fedora 45 Atomic Desktops compose builds the official OSTree release.
The Quay base is from Fedora Atomic Desktops' unofficial bootable container CI,
which uses the Kinoite package configuration with additional image-mode tooling.
The SHA-256 of the raw Quay amd64 manifest matches the Containerfile pin. That
verifies the content identity. Fedora's signed OSTree trust chain and signed
release disk are separate from that verification. Quay also labels this image
to expire after four weeks. [Fedora 45 Atomic Desktops release notes](https://fedoramagazine.org/whats-new-for-fedora-atomic-desktops-in-fedora-linux-45/)
· [Atomic Desktops bootable container CI](https://gitlab.com/fedora/ostree/ci-test)

Production needs a retained, authenticated base. Prefer a supported Fedora
bootable container once its verification and retention model is available.
An alternative is a JamesOS-controlled build from a pinned Fedora manifest
and verified Fedora RPM inputs, with a documented reproducible conversion
from any signed OSTree input. Record the source commit, base digest, package
NEVRAs, third-party signing keys, payload digests, builder identity and SBOM.
The release Containerfile pins the Discord RPM checksum. Sign and attest
the finished image by digest before promoting the update tag. Install a narrowly
scoped `sigstoreSigned` policy and its trusted key as part of the supported
installer or migration, use the signature-enforcing rpm-ostree
`ostree-image-signed:registry:` origin, and
test rejection of unsigned or wrong-key updates. The [release channel guide](kinoite-stable.md) documents the signed candidate,
manual promotion and explicit migration. Legacy Bazzite publishing is retired;
its original source and immutable rollback images remain available.
[Container signature policy](https://github.com/containers/image/blob/main/docs/containers-policy.json.5.md)
· [rpm-ostree native containers](https://coreos.github.io/rpm-ostree/container/)

## What the image carries

- Kinoite supplies Plasma, KWin, Plasma Login Manager, System Settings, the
  Discover rpm-ostree and Flatpak backends, KDE portals, wallet, KDE Connect,
  System Monitor, Dolphin, Konsole, Ark, Spectacle, KFind, Partition Manager,
  and Filelight. Kate replaces KWrite.
  Akonadi and its MySQL backend, PipeWire, XWayland, and XWayland Video Bridge
  remain in the package contract. Kinoite already sets Kate as the preferred
  editor in the KDE MIME defaults.
- Native Steam comes from Fedora's Steam-only RPM Fusion configuration.
  Fedora supplies both architectures of Mesa/GL/Vulkan and MangoHud,
  Gamescope, and one `steam-devices` rule set for Steam controllers, other
  gaming devices and VR. NTSYNC uses the module from Fedora's stock kernel
  with a modules-load entry. ScopeBuddy is pinned to its upstream 1.5.1
  source commit and exposes both `scopebuddy` and `scb`.
- Bazzite swaps in Terra-patched Mesa, XWayland, WirePlumber and BlueZ,
  installs an OGC kernel, and layers in Terra Gamescope, an NTSYNC autoload
  package, game-device rules and launcher/session tooling. This image uses
  the Fedora equivalents above and limits provisioning to desktop Steam.
  [Bazzite graphics](https://github.com/ublue-os/bazzite/blob/924340efd05423211a460ddf516a6e313c011ec3/build_files/bazzite/05-valve-patches.sh)
  · [Bazzite gaming](https://github.com/ublue-os/bazzite/blob/924340efd05423211a460ddf516a6e313c011ec3/build_files/bazzite/08-install-steam-lutris.sh)
- Tailscale comes from the signed vendor repo and retains the opt-in service
  behavior. The Dolphin Discord encoder requires CPU x264 and AAC, so the
  Fedora FFmpeg CLI gets the RPM Fusion codec complement and its dependencies.
  For Steam Recording thumbnails, add RPM Fusion Free's signed
  `mesa-va-drivers-freeworld` alongside Fedora Mesa for both architectures.
  The VA modules must match Fedora's Mesa version. RPM releases can differ
  between projects. If the repositories drift apart, fail the build until a
  signed match is available. The temporary 26.2.8 pair is also SHA-256 pinned.
  Steam's pressure-vessel imports the stock driver by default, so the Steam
  launcher supplies the Fedora libva search order on both architectures
  unless the user already set `LIBVA_DRIVERS_PATH`. GL and Vulkan stay on Fedora.
- The existing ChatGPT/Codex launcher, Discord/Vencord and KDE idle handling,
  linked 1Password desktop and CLI, KWin MCP installer, signed Piper Kirigami
  installer with GTK rollback, fingerprint PAM change and pinned VeriMark
  driver rebuild, and observe-only KVM helper are carried into the image.
  The Piper and KWin MCP setup remains at user scope. New Kinoite accounts
  can opt in to the KDE runtime source using the [Piper setup guide](../system/piper-kirigami/README.md).
  Okular, Gwenview, KCalc, Yakuake, extra themes, CoreCtrl, Help Center,
  KCharSelect, additional wallpapers, and desktop sharing are optional.
  KIO Google Drive stays available for existing users.

## Atomic update and rollback

The previous `system-update.desktop` launches `/usr/bin/bazzite-updater`
and delegates through Bazzite's update configuration to `uupd`. JamesOS
also adds `uupd` and `uupd-manual` drop-ins for Homebrew lookup, OSTree
shutdown finalization checks, and live ChatGPT RPM refreshes. The private KDE
updater archive and offscreen probe verify the GUI and its own dependencies.
Those backend services came from the Bazzite base.

On this prototype, **System Update** opens Discover's Updates page. The Fedora
backend uses rpm-ostree to stage the update and Discover's Flatpak backend
handles apps. Discover handles updates from a remote OCI registry origin and
compares the numeric OCI version label. Provide a monotonically increasing
`JAMES_OS_VERSION` for every released image. **Roll Back System** uses
rpm-ostree's PolicyKit action to select the previous deployment, displays
the result and leaves restart to the user. The boot menu also provides access
to the previous deployment. The automatic update setting comes from Fedora's
Discover configuration. The existing signed `sudo james-os-update-chatgpt`
helper still supports an explicit current-boot app refresh. Homebrew upgrades
remain an explicit user operation.

The Bazzite default-install filter excluded DistroShelf
(`com.ranfdev.DistroShelf`), Warehouse (`io.github.flattool.Warehouse`),
Flatseal (`com.github.tchx84.Flatseal`), and Gear Lever
(`it.mijorus.gearlever`). JamesOS adds no default Flatpak installs on
Kinoite. Users can keep existing installs or choose these apps in
Discover. The Piper installers remain explicit opt-ins.

## Qualification

Use disposable Boat.dev machines only for this migration. Build the candidate
for linux/amd64 with `docker build -f Containerfile -t
localhost/james-os-kinoite:prototype .` in the sandbox. The build verifies
installed dependency closure, Fedora Mesa and Gamescope provenance, matching
multilib versions, Steam rule ownership, Discover backend discovery, a CPU
H.264/AAC encode, Piper integration, VeriMark library compatibility, and
`bootc container lint`. Run the repository's helper suites in the Fedora candidate as well.
See the [Boat test record](kinoite-45-qualification.md).

On a booted AMD desktop, check the intended render node with
`vainfo --display drm --device /dev/dri/renderD128`. Look for
`VAProfileH264High` with `VAEntrypointVLD`. Confirm hardware frames on a
short sample, substituting the correct render node as needed.

```sh
ffmpeg -v error -f lavfi -i testsrc2=size=128x128:rate=3 -frames:v 3 \
  -c:v libx264 -profile:v high -pix_fmt yuv420p -f h264 - |
  ffmpeg -v error -hwaccel vaapi -hwaccel_device /dev/dri/renderD128 \
    -hwaccel_output_format vaapi -f h264 -i - \
    -vf hwdownload,format=nv12 -f framemd5 -
```

Expect three frame hashes. Then launch Steam fresh through `/usr/bin/steam`,
save a short recording and check its thumbnail and playback. A host decode
alone cannot verify the client's container or the Save Clip workflow.

Boot a disposable Fedora 45 guest with the candidate as an rpm-ostree OCI
deployment. Verify Plasma Login Manager and a Wayland desktop session, both
Discover backends, native gaming commands, `/dev/ntsync` access, and the two
deployment transitions. Stage an update with a higher OCI version, confirm the
running deployment stays active until restart, boot the update, and select and
boot the prior deployment. Use only a loopback fixture for test images.
GPU HDR/VRR and real GPU performance, dual-display KVM behavior, G600,
VeriMark authentication, and production-signature enforcement are separate gates.
