# Kinoite 45 qualification on Boat.dev

The `remix/kinoite-45` worktree started at
`1bc51d96c3df3454bda369b0a765a97cfa1859e8`, which matched remote main.
The tests used Boat sandbox `bx_p2ms3a7g` with 4 vCPU, 8 GiB RAM, an
80 GB virtual disk, Docker, and nested KVM with no host GPU. Boat allowed
a default VM within the trial allowance with a zero wallet balance and
paid overages disabled. The VM ran a nested QEMU guest with a signed Fedora
Kinoite 45.1.4 QCOW2 as its backing image. The sandbox exposed the test
OCI manifests and blobs over a loopback-only, read-only HTTP endpoint.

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
| `cmd_ffpd4k3ftn2x`, `cmd_f19p8qhxiucq` | Built `18cecb21bca10d09e6e6a26410fc1c4ed0d36681` as `45.20261207.1`. Dependency closure, multilib, Codec, Discover backends, Piper and VeriMark checks passed. The image user test suite passed all 90 tests. |
| `cmd_0hh3h4pbpyu4`, `cmd_fxxenm7mbefy` | Discover offered and staged `.1` while `.0` stayed active. OSTree finalized it at normal shutdown. Booted `.1` with the expected OCI digest, kernel and SELinux policy. The VM reported a firmware metadata download error in Discover alongside the working OS transaction. |
| `cmd_n6y4gvy1xxvf`, `cmd_bhmj6clgznmx` | The Roll Back System menu invoked rpm-ostree as the desktop user. The running `.1` deployment stayed active until restart, which booted `.0`. |
| `cmd_pexacmhyu3x3`, `cmd_dxnehsh8n0nw` | Wayland login and XWayland, both gaming rule files, NTSYNC node access, Gamescope and MangoHud commands, ScopeBuddy pass-through, and native Steam bootstrap. The VM exposed llvmpipe for Vulkan. |
| `cmd_hegwuvngcpqt`, `cmd_xy3affvkm9b9`, `cmd_iwx78x4gfkpy` | Piper installed and rendered its mock UI using its signed channel and the user-selected Flathub runtime. ChatGPT launched and Discord finished bootstrap and opened its main window. |
| `cmd_g4siblf9ctru`, `cmd_aaazrpspj4z2`, `cmd_6fzwlveahibd` | Built `335434fd70688128505beee7b2af20ee764f40b9` as `.2` with Fedora's Cairo GObject headers. All 90 tests passed in the image as a user. The real KWin MCP installer also completed in that image. Bootc lint reported 13 passing checks, one skip and one DNF countme warning. |
| `cmd_jai0pxmsvkwo` | Staged `.2` through rpm-ostree. The reported RPM delta against the booted `.0` was one addition. |
| `cmd_jixomvhkkxgf` | Booted the exact `.2` image, logged in to Plasma Wayland, reran the guest smoke checks, and installed KWin MCP as the desktop user. |

The `.2` amd64 image digest was
`sha256:bcca4403c5c5a9273765aa2360e688fcc599ecb0c1b2c53b5c0aa8cbc2ad7`.
The installed RPM list held 2,094 records with SHA-256
`cab6d5765cc3febdedb3a9d2f0dbb909ef49bfc64acb9a68e32cf52447942a8e`
for sorted name, EVR, architecture and vendor columns. Key packages included
Fedora kernel `7.3.7-300.fc45`, Mesa `26.2.8-1.fc45` and Vulkan loader
`1.4.363.0-1.fc45` in both architectures, Fedora Gamescope `3.16.31-1.fc45`,
MangoHud `0.8.3~rc1-4.fc45` in both architectures, Steam `1.0.0.87-2.fc45`,
and Tailscale `1.106.4-1`.
