#!/usr/bin/env bash
set -euo pipefail

dnf5 check
for package in kernel-core mesa-filesystem mesa-dri-drivers mesa-libEGL mesa-libGL mesa-libgbm mesa-vulkan-drivers gamescope; do
  [[ $(rpm -q --queryformat '%{VENDOR}' "$package.x86_64") == 'Fedora Project' ]]
done
for package in mesa-filesystem mesa-va-drivers-freeworld mesa-dri-drivers mesa-libEGL mesa-libGL mesa-libgbm mesa-vulkan-drivers vulkan-loader; do
  [[ $(rpm -q --queryformat '%{EVR}' "$package.x86_64") == "$(rpm -q --queryformat '%{EVR}' "$package.i686")" ]]
done

# No GPU in the builder. Check the signed VA modules and both Fedora
# stacks here. H.264 High decode still needs a booted hardware test.
for arch in x86_64 i686; do
  lib=lib64
  if [[ $arch == i686 ]]; then lib=lib; fi
  module=/usr/$lib/dri-freeworld/radeonsi_drv_video.so
  package=mesa-va-drivers-freeworld.$arch
  mesa=$(rpm -q --qf '%{VERSION}' "mesa-dri-drivers.$arch")
  [[ $(rpm -q --qf '%{VERSION}' "$package") == "$mesa" ]]
  [[ $(rpm -q --qf '%{VENDOR}' "$package") == 'RPM Fusion' ]]
  [[ $(rpm -q --qf '%{RSAHEADER:pgpsig}' "$package") == *e06f8ecdd651ff2e ]]
  [[ $(rpm -qf --qf '%{NAME}.%{ARCH}' "$module") == "$package" ]]
  test -s "$module"
  ldd -r "$module" > "/tmp/va-$arch.ldd"
  if grep -E 'not found|undefined symbol' "/tmp/va-$arch.ldd"; then exit 1; fi
done
test -x /usr/lib/steam/bin_steam.sh
sh -n /usr/bin/steam

readlink /etc/systemd/system/display-manager.service | grep -q '/plasmalogin.service$'
rpm -q kate akonadi-server akonadi-server-mysql xdg-desktop-portal-kde xorg-x11-server-Xwayland xwaylandvideobridge
# Reject a stale base or an unavailable update; record the resolved RPM in CI.
[[ $(rpm -q --qf '%{VENDOR}' xdg-desktop-portal) == 'Fedora Project' ]]
portal_version=$(rpm -q --qf '%{VERSION}' xdg-desktop-portal.x86_64)
[[ $portal_version =~ ^[0-9][0-9A-Za-z.~^+_]*$ ]]
[[ $(rpm --eval "%{expr:v\"$portal_version\" >= v\"1.22.2\"}") == 1 ]]
[[ $(rpm -q --qf '%{RSAHEADER:pgpsig}' xdg-desktop-portal) == *655a4b02f577861e ]]
rpm -q xdg-desktop-portal
test -x /usr/libexec/james-os-document-portal-health
[[ $(readlink /usr/lib/systemd/user/graphical-session.target.wants/document-portal-health.timer) == /usr/lib/systemd/user/document-portal-health.timer ]]
for package in kwrite khelpcenter kcharselect plasma-workspace-wallpapers krdp krfb; do
  if rpm -q "$package" >/dev/null; then
    echo "Unexpected default desktop package: $package" >&2
    exit 1
  fi
done
rpm -ql steam-devices | grep '/udev/rules.d/.*\.rules$'
if rpm -ql steam | grep '/udev/rules.d/.*\.rules$'; then
  echo 'Steam now ships udev rules. Review overlaps with steam-devices.' >&2
  exit 1
fi
# Keep the OpenRGB hardware access rules in the host image, separate from the app.
openrgb_rules=/usr/lib/udev/rules.d/60-openrgb.rules
[[ $(rpm -q --qf '%{VENDOR}' openrgb-udev-rules) == 'Fedora Project' ]]
[[ $(rpm -qf --qf '%{NAME}' "$openrgb_rules") == openrgb-udev-rules ]]
test -s "$openrgb_rules"
udevadm verify "$openrgb_rules"

test -x /usr/bin/node
test -x /usr/bin/steam
test -f /usr/share/vencord/patcher.js
test -x /usr/lib/chatgpt/codex-launcher
test -s /etc/pki/rpm-gpg/RPM-GPG-KEY-chatgpt-3BFA0E4AE8B8CC16A2D9BA684A3B4A566C4660E4.asc
test -x /usr/lib/1Password/1Password-BrowserSupport
test -x /usr/bin/op
test -x /usr/bin/james-os-install-kwin-mcp
test -x /usr/libexec/james-os-kvm-wayland
test -r /usr/libexec/james-os-kvm-hotplug.py
# Check the native client against the image libraries without opening Wayland.
/usr/lib64/ld-linux-x86-64.so.2 --list /usr/libexec/james-os-kvm-wayland
wheel=$(/usr/bin/james-os-install-kwin-mcp --verified-wheel)
# The portal identifies the requester using this exact packaged desktop entry.
python3 -I - "$wheel" <<'PY'
import sys
from pathlib import Path
from zipfile import ZipFile

entry = Path("/usr/share/applications/io.github.jheinem1.KWinMCP.desktop")
if not entry.is_file() or entry.is_symlink():
    raise SystemExit("Expected a regular KWin MCP desktop entry")
info = entry.stat()
if info.st_uid != 0 or (info.st_mode & 0o7777) != 0o644:
    raise SystemExit("Unexpected KWin MCP desktop entry owner or permissions")
with ZipFile(sys.argv[1]) as archive:
    if entry.read_bytes() != archive.read(f"kwin_mcp/{entry.name}"):
        raise SystemExit("KWin MCP desktop entry differs from the verified wheel")
PY
# KWin MCP uses a separate AT-SPI bus in its virtual sessions.
rpm -q dbus-daemon
test -x /usr/bin/dbus-daemon
test -x /usr/bin/dbus-run-session
test -x /usr/libexec/at-spi2-registryd
test -f /usr/include/cairo/cairo-gobject.h
test -x /usr/bin/scb
command -v tailscaled

# Periphery is an optional, windowed preview. When included it must match the
# qualified KWin, Qt, Gamescope and Python bytes. When omitted, no file remains.
# Either way the desktop compositor must not be able to discover or enable it.
periphery_root=/usr/libexec/james-os/periphery-preview/periphery-preview-6.8.4-1.fc45
if [[ -e /usr/bin/james-os-periphery-preview ]]; then
  /usr/bin/james-os-periphery-preview --verify
  mapfile -t periphery_modules < <(find / -xdev -path /tmp -prune -o -name 'periphery_native*.so*' -print)
  [[ ${periphery_modules[*]} == "$periphery_root/native/build-6.8.4-1.fc45/plugins/kwin/effects/plugins/periphery_native.so" ]]
elif find / -xdev -path /tmp -prune -o -iname '*periphery*' -print | grep .; then
  echo 'The Periphery preview was omitted, but some of its files remain.' >&2
  exit 1
fi
periphery_config=()
for path in /etc/xdg /etc/environment /etc/environment.d /etc/profile /etc/profile.d /etc/skel \
    /usr/lib/environment.d /usr/lib/systemd/user /usr/share/kwin /usr/share/plasma /usr/etc; do
  if [[ -e $path ]]; then periphery_config+=("$path"); fi
done
if grep -rIl -i periphery "${periphery_config[@]}"; then
  echo 'Periphery must not be configured, autostarted or added to a plugin path.' >&2
  exit 1
fi
if find /usr/share/applications /etc/xdg/autostart -name '*periphery*' | grep .; then
  echo 'Periphery has no launcher or autostart entry in this preview.' >&2
  exit 1
fi

# A CPU-only encoding probe for the codec used by Dolphin's Discord action.
ffmpeg -hide_banner -loglevel error -f lavfi -i testsrc2=size=64x64:rate=10 \
  -f lavfi -i sine -t 0.5 -c:v libx264 -c:a aac -y /tmp/james-os-encoder-check.mp4
ffprobe -v error -show_entries stream=codec_name -of csv=p=0 /tmp/james-os-encoder-check.mp4

# Check Discover's shipped backends offscreen. Login, update, and rollback are
# separate booted-guest checks.
discover_backends=$(QT_QPA_PLATFORM=offscreen plasma-discover --listbackends)
printf '%s\n' "$discover_backends"
grep -q 'flatpak-backend' <<<"$discover_backends"
grep -q 'rpm-ostree-backend' <<<"$discover_backends"
