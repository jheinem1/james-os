# Kinoite 45 qualification on Boat.dev

The `remix/kinoite-45` worktree started at
`1bc51d96c3df3454bda369b0a765a97cfa1859e8`, which matched remote main.
The tests used Boat sandbox `bx_p2ms3a7g` with 4 vCPU, 8 GiB RAM, an
80 GB virtual disk, Docker, and nested KVM with no host GPU. Boat allowed
a default VM within the trial allowance with a zero wallet balance and
paid overages disabled. The VM ran a nested QEMU guest with a signed Fedora
Kinoite 45.1.4 QCOW2 as its backing image. The sandbox exposed the test
OCI manifests and blobs over a loopback-only, read-only HTTP endpoint.
The outer VM started with 54 GiB free. The nested guest used 3 vCPUs,
5 GiB RAM and a 36 GiB disposable QCOW2 overlay. This left memory for the
outer VM and kept the signed Fedora OSTree deployment available as the
starting point for the migration and rollback exercise.

The repository's `build-qcow2` and `image.toml` describe a fresh installation
using the bootc image builder, rootful Podman and a 20 GiB minimum root
filesystem. `run-vm-qcow2` allocates 8 GiB to the guest and opens a local
browser. The Boat test used the signed Fedora backing disk, rootful Docker,
and headless QEMU with nested KVM.
The repository's fresh-install QCOW2 path remains a separate gate.
See [Boat's nested virtualization documentation](https://docs.boat.dev/machines/virtualization).

The prototype base was
`quay.io/fedora-ostree-desktops/kinoite@sha256:7b8ac1f1390044b38c8e4abd9cb01f467bc8b794d0d06a232d427274ab460013`.
The registry index and amd64 manifest were retrieved separately, the manifest
bytes matched the pin, and Docker pulled that digest in Boat. The guest's
initial Fedora OSTree commit was
`e1cf7c36c2b4bb71f9cb408132b85635f3db3d4ee38eb4725e8b1f7c0227dfea`,
verified by Fedora 45's release key.

| Boat command | Result |
| --- | --- |
| `cmd_fzt2d7xgp7so`, `cmd_8kza82pbgetx` | Registry reachability, disk capacity, rootful container tools and a running QEMU KVM monitor. |
| `cmd_pmcastb3efxy`, `cmd_neqlvpsjyvg9` | Verified the Fedora QCOW2 checksum and Fedora 45 signature. Booted the official deployment with SELinux enforcing. |
| `cmd_enux9jbzfab6`, `cmd_xfrx6xwofbxh` | Imported the prototype from the local fixture and booted OCI version `45.20261207.0`. Confirmed Plasma Login Manager and `/dev/ntsync`. |
| `cmd_ffpd4k3ftn2x`, `cmd_f19p8qhxiucq` | Built `18cecb21bca10d09e6e6a26410fc1c4ed0d36681` as `45.20261207.1`. Dependency closure, multilib, codec, Discover backends, Piper and VeriMark checks passed. The image user test suite passed all 90 tests. |
| `cmd_0hh3h4pbpyu4`, `cmd_fxxenm7mbefy` | Discover offered and staged `.1` while `.0` stayed active. OSTree finalized it at normal shutdown. Booted `.1` with the expected OCI digest, kernel and SELinux policy. The VM reported a firmware metadata download error in Discover alongside the working OS transaction. |
| `cmd_n6y4gvy1xxvf`, `cmd_bhmj6clgznmx` | The Roll Back System menu invoked rpm-ostree as the desktop user. The running `.1` deployment stayed active until restart, which booted `.0`. |
| `cmd_pexacmhyu3x3`, `cmd_dxnehsh8n0nw` | Wayland login and XWayland, both gaming rule files, NTSYNC node access, Gamescope and MangoHud commands, ScopeBuddy pass-through, and native Steam bootstrap. The VM exposed llvmpipe for Vulkan. |
| `cmd_hegwuvngcpqt`, `cmd_xy3affvkm9b9`, `cmd_iwx78x4gfkpy` | Piper installed and rendered its mock UI using its signed channel and the user-selected Flathub runtime. ChatGPT launched and Discord finished bootstrap and opened its main window. |
| `cmd_g4siblf9ctru`, `cmd_aaazrpspj4z2`, `cmd_6fzwlveahibd` | Built `335434fd70688128505beee7b2af20ee764f40b9` as `.2` with Fedora's Cairo GObject headers. All 90 tests passed in the image as a user. The real KWin MCP installer also completed in that image. Bootc lint reported 13 passing checks, one skip and one DNF countme warning. |
| `cmd_jai0pxmsvkwo` | Staged `.2` through rpm-ostree. The reported RPM delta against the booted `.0` was one addition. |
| `cmd_jixomvhkkxgf` | Booted the exact `.2` image, logged in to Plasma Wayland, reran the guest smoke checks, and installed KWin MCP as the desktop user. |
| `cmd_9k36ueoxy9tz`, `cmd_sqnrbjtvw82s` | Gamescope rendered a 60-frame Vulkan sample on llvmpipe. The opt-in Tailscale daemon started and reported NeedsLogin. |

The `.2` amd64 image digest was
`sha256:bcca4403c5c5a9273765aa2360e688fcc599ecb0c1b2c53b5c0aa8cbc2ad7`.
The installed RPM list held 2,094 records with SHA-256
`cab6d5765cc3febdedb3a9d2f0dbb909ef49bfc64acb9a68e32cf52447942a8e`
for sorted name, EVR, architecture and vendor columns. Key packages included
Fedora kernel `7.3.7-300.fc45`, Mesa `26.2.8-1.fc45` and Vulkan loader
`1.4.363.0-1.fc45` in both architectures, Fedora Gamescope `3.16.31-1.fc45`,
MangoHud `0.8.3~rc1-4.fc45` in both architectures, Steam `1.0.0.87-2.fc45`,
and Tailscale `1.106.4-1`.

## After cleanup

The cleanup build used `61cfe35483063645b1d24ddec8f6bd415528dd70`. Its
amd64 image digest was
`sha256:ddc3ca208836b5a20c52c6258340a3ed557fb92ad0cb53f5c5a8a395542deb4f`.
The image version was `45.20261207.3`.

| Boat command | Result |
| --- | --- |
| `cmd_9xrqdwv9zjlw`, `cmd_tqxoztgdkxt1` | Built the default Containerfile and passed all 61 retained tests in its image as a user. Dependency closure, multilib, both Discover backends, H.264/AAC, Piper and VeriMark image checks passed. Bootc lint completed with 13 checks passed, one skipped and a warning for empty `/var/cache/tailscale` and `/var/lib/alternatives` directories. |
| `cmd_zhz1uehmbpjr`, `cmd_a5yfcly9fpcp`, `cmd_trgzhxpuxyi1` | The System Update shortcut loaded Discover, which found and staged `.3` while `.2` stayed active. Both shutdown finalization units were active before restart. Discover showed an LVFS metadata rate-limit dialog in the guest. Dismissing it allowed the atomic update to proceed. |
| `cmd_hs5lapnqbv5s` | Confirmed staged finalization and booted the exact `.3` image with SELinux enforcing. Logged in to Plasma Wayland, reinstalled KWin MCP, rendered the installed Piper mock UI, checked XWayland and the ScreenCast portal, and reran the software Vulkan sample inside Gamescope. |
| `cmd_hdzbj2ojbr2k` | The installed Discord encoder completed its two-pass CPU encode and produced H.264 and AAC streams. ChatGPT and Discord started in the fresh VM account without an authenticated application session. |
| `cmd_0pzphzfolbt7`, `cmd_bgmvg9b6inbp`, `cmd_ajmurmbqf1xx` | The Roll Back System launcher selected `.2` while `.3` stayed active. Boot ID `dd13ef5c-3aaf-42cb-b450-90b4ee81e4f5` confirmed `.2` after normal restart, with Plasma Login Manager active and SELinux enforcing. |

The sorted inventory contained 2,088 RPM records with SHA-256
`c0c9b286728789c90a85a6f28c0115b31c1e4e8d0865f4a9e6ce288277591165`.
The difference from `.2` was the removal of `kcharselect`, `khelpcenter`,
`krdp`, `krfb`, `krfb-libs` and `plasma-workspace-wallpapers`. The Fedora
default wallpaper remains in a separate package.

## Supplemental comparisons

Boat reported a trial cutoff of December 9, 2026 at 15:54:12 UTC.
On December 7, the focused comparison used disposable sandbox `bx_yra53f2b`
with a 30-minute auto-stop, snapshots disabled, and paid overages disabled.
It used source commit `aa20c4b96bac51df25df86d68d66820daddcb8dc`, the pinned
Kinoite base above, the repository's VeriMark builder, and the runtime RPM
transactions from the Containerfile build. The `.3` guest results above
remain the full-image boot, update and rollback evidence. The focused checks
finished successfully in the runtime build stage. The sandbox was stopped
after recording those results, during export of the disposable fixture.

Boat command `cmd_xw9pp9fkjc4k` compared the builder and runtime RPM versions
and file hashes. Both stages reported `libfprint-1.94.100-1.fc45.x86_64` and
`fprintd` and `fprintd-pam` at `1.94.5-6.fc45.x86_64`. The runtime library
contained the pinned `validity-0088` driver. `fprintd` resolved
`libfprint-2.so.2`, and its binary, service unit and both libfprint udev files
matched across stages.

| File | Matching SHA-256 |
| --- | --- |
| `/usr/lib/udev/hwdb.d/60-autosuspend-libfprint-2.hwdb` | `d83a80e324077d82813d0b9235a3f7f0ef1bb72733431cf3e4a7a1be5ff59ff0` |
| `/usr/lib/udev/rules.d/70-libfprint-2.rules` | `04f8ccb7e9ff9b83bed3a16b6a6849de357e256d10ff9801b22af0b9b64b6e8c` |
| `/usr/libexec/fprintd` | `84e0f36811ab5bbc759ccc852f5c4050781fd2f5ebd4dfb0da58c83aa89c7f02` |
| `/usr/lib/systemd/system/fprintd.service` | `da6722b0404c3a8e4ab3b3a6247be0bf9f0e8bf10f99e9f9457004f8a202c050` |

The runtime package check found both `bootc-fetch-apply-updates.timer` and
`rpm-ostreed-automatic.timer` disabled, `uupd.timer` absent, and
`AutomaticUpdatePolicy` at the rpm-ostree default `none`. Discover remains the
OS update path exercised in the guest. None of the four opted-out Flatpaks
appeared in the installed app list or in the checked Flatpak and login
provisioning directories. [Flatpak opt-outs](kinoite-45.md#atomic-update-and-rollback)

## Remaining gates

The guest qualified VM boot, login, software rendering and deployment
transitions. Physical GPU performance, HDR/VRR, KVM switch and dual-display
behavior, G600 writes, and VeriMark enrollment and authentication remain separate.
Production release provenance and signed-deployment admission also remain open.
