#!/usr/bin/env bash
set -euo pipefail

image_base=${1:-bazzite}
case "$image_base" in
  bazzite|kinoite) ;;
  *) echo "Unsupported image base: $image_base" >&2; exit 2 ;;
esac

VENCORD_REF="795ed0ff5b7e6b8db7488d0fcc95512a58edc919"
VENCORD_TAG="v1.15.17"
DISCORD_RPM_URL="https://discord.com/api/download?platform=linux&format=rpm"
CHATGPT_RPM_URL="https://persistent.oaistatic.com/codex-app-prod/linux/rpm/latest/chatgpt.x86_64.rpm"
# 26.908.31748 can fail to load AppRoutes with "n is not a function", even
# with a clean profile. Keep daily upstream updates, but reject older payloads.
CHATGPT_MIN_VERSION="26.908.40834"

###############################################################################
# Directories that must exist during the RPM unpack phase
###############################################################################
mkdir -p /etc/yum.repos.d
mkdir -p /var/opt               # /opt → /var/opt symlink target on Silverblue/Bazzite
mkdir -p /var/usrlocal          # /usr/local → /var/usrlocal symlink target on Silverblue/Bazzite

###############################################################################
# 1Password repo + GPG key
###############################################################################
cat > /etc/yum.repos.d/1password.repo <<'EOF'
[1password]
name = 1Password Stable Channel
baseurl = https://downloads.1password.com/linux/rpm/stable/$basearch
enabled = 1
gpgcheck = 1
repo_gpgcheck = 1
gpgkey = https://downloads.1password.com/linux/keys/1password.asc
EOF

rpm --import https://downloads.1password.com/linux/keys/1password.asc

###############################################################################
# Install all desired packages in one shot
###############################################################################
if [[ "$image_base" == kinoite ]]; then
  bash /tmp/kinoite/install-packages.sh
else
  dnf5 makecache -y
  dnf5 install -y \
    1password \
    1password-cli \
    cargo \
    uv \
    python3-devel \
    gcc \
    pkgconf-pkg-config \
    cairo-devel \
    gobject-introspection-devel \
    dbus-devel \
    libei \
    konsole \
    libratbag-ratbagd \
    nodejs \
    npm \
    patch \
    yakuake \
    xdpyinfo \
    corectrl \
    kde-partitionmanager \
    plasma-oxygen \
    plasma-oxygen-qt6 \
    oxygen-icon-theme
fi

###############################################################################
# Install OpenAI's official ChatGPT desktop app (including Work and Codex)
###############################################################################
curl -fL "${CHATGPT_RPM_URL}" -o /tmp/chatgpt.rpm
CHATGPT_VERSION=$(rpm -qp --queryformat '%{VERSION}' /tmp/chatgpt.rpm)
if ! printf '%s\n' "${CHATGPT_MIN_VERSION}" "${CHATGPT_VERSION}" | sort -V -C; then
  echo "ChatGPT ${CHATGPT_VERSION} is below the startup-fix minimum ${CHATGPT_MIN_VERSION}" >&2
  exit 1
fi
if [[ "$image_base" == kinoite ]]; then
  chatgpt_fingerprint=3BFA0E4AE8B8CC16A2D9BA684A3B4A566C4660E4
  chatgpt_key=/tmp/james-os-chatgpt.key
  rpm2cpio /tmp/chatgpt.rpm |
    cpio --quiet --extract --to-stdout "./etc/pki/rpm-gpg/RPM-GPG-KEY-chatgpt-${chatgpt_fingerprint}.asc" > "$chatgpt_key"
  fingerprint=$(gpg --batch --show-keys --with-colons "$chatgpt_key" | awk -F: '$1 == "fpr" { print $10; exit }')
  test "$fingerprint" = "$chatgpt_fingerprint"
  rpmkeys --import "$chatgpt_key"
  dnf5 install -y --setopt=localpkg_gpgcheck=True /tmp/chatgpt.rpm
  rm -f "$chatgpt_key"
else
  dnf5 install -y /tmp/chatgpt.rpm
fi
rm -f /tmp/chatgpt.rpm
rpm -q chatgpt
test -x /usr/bin/chatgpt
test -f /usr/share/applications/chatgpt.desktop

# Browser Use's TOML reader rejects symlink ancestors. Bazzite's /home is
# /var/home, so pass the canonical state root to the app and its helpers.
cat > /usr/lib/chatgpt/codex-launcher <<'EOF'
#!/bin/sh
codex_state_home=$(realpath -m -- "${CODEX_HOME:-${HOME}/.codex}") || exit 1
export CODEX_HOME="$codex_state_home"
exec "$(dirname "$(readlink -f "$0")")/ChatGPT" "$@"
EOF
chmod 0755 /usr/lib/chatgpt/codex-launcher

###############################################################################
# Install Discord at image level (official RPM)
###############################################################################
curl -fL "${DISCORD_RPM_URL}" -o /tmp/discord.rpm
dnf5 install -y /tmp/discord.rpm
rm -f /tmp/discord.rpm
if [[ -x /usr/bin/discord ]]; then
  :
else
  echo "Discord executable not found after installing official RPM" >&2
  exit 1
fi

cat > /usr/bin/discord <<'EOF'
#!/bin/sh

# xdg-open needs this on Plasma 6 or it falls back to the removed kfmclient.
export KDE_SESSION_VERSION="6"
export KDE_FULL_SESSION="true"

# Wait for Plasma/Xwayland before native discord_utils calls XOpenDisplay.
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-0}"
export DISPLAY="${DISPLAY:-:0}"
export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}"
export XDG_SESSION_TYPE="${XDG_SESSION_TYPE:-wayland}"
export XDG_CURRENT_DESKTOP="${XDG_CURRENT_DESKTOP:-KDE}"
case "$WAYLAND_DISPLAY" in
    /*) wayland_socket=$WAYLAND_DISPLAY ;;
    *) wayland_socket=$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY ;;
esac
remaining=120
while [ "$remaining" -gt 0 ]; do
    if { [ "$XDG_SESSION_TYPE" != wayland ] || [ -S "$wayland_socket" ]; } \
        && timeout 1 xdpyinfo -display "$DISPLAY" >/dev/null 2>&1; then
        break
    fi
    remaining=$((remaining - 1))
    sleep 1
done
if [ "$remaining" -eq 0 ]; then
    echo "Discord startup deferred: graphical session was not ready" >&2
    exit 3
fi

CHANNEL=stable
DOWNLOAD=https://updates.discord.com/
DIR=discord
EXE=Discord
BOOTSTRAP_SUFFIX=discord/updater_bootstrap
VENCORD_PATCHER=/usr/bin/patch-discord-vencord-asar.mjs

config_home=$XDG_CONFIG_HOME
if [ -z "$config_home" ]; then
    config_home=$HOME/.config
fi

discord_root=$config_home/$DIR

apply_discord_runtime_fixes() {
    for voice_dir in \
        "$config_home"/$DIR/[0-9]*.[0-9]*.[0-9]*/modules/discord_voice \
        "$discord_app"/modules/discord_voice-*/discord_voice; do
        [ -d "$voice_dir" ] || continue
        chmod u+x "$voice_dir/gpu_encoder_helper" "$voice_dir/discord_voice.node" 2>/dev/null || true
    done
}

# Keep native Wayland while avoiding Chromium's unstable color-management path.
discord_flags="--ozone-platform=wayland --enable-features=WaylandWindowDecorations --disable-features=WaylandWpColorManagerV1 --disable-vulkan"

mkdir -p "$discord_root"
if [ ! -d "$discord_root" ]; then
    echo "Fatal error, failed to create $DIR in $config_home" >&2
    exit 1
fi

bootstrap=/usr/share/$BOOTSTRAP_SUFFIX
if [ ! -x "$bootstrap" ]; then
    bootstrap=/opt/$BOOTSTRAP_SUFFIX
    if [ ! -x "$bootstrap" ]; then
        bootstrap=`dirname -- "$0"`/updater_bootstrap
    fi
fi

# The official bootstrap now opens its own setup window. Only request
# terminal progress when launched from a terminal.
bootstrap_progress=gui
[ ! -t 1 ] || bootstrap_progress=terminal

run_bootstrap() {
    if [ "$bootstrap_progress" = terminal ]; then
        "$bootstrap" --no-gui "$discord_root" "$CHANNEL" "$DOWNLOAD"
    else
        "$bootstrap" "$discord_root" "$CHANNEL" "$DOWNLOAD"
    fi
}

if ! app_dir=$(run_bootstrap); then
    echo "Discord bootstrap failed or was canceled" >&2
    exit 2
fi

case "$app_dir" in
    app-*)
        app_version=${app_dir#app-}
        case "$app_version" in
            ""|*[!A-Za-z0-9._-]*)
                echo "Discord bootstrap returned an invalid app directory: $app_dir" >&2
                exit 2
                ;;
        esac
        ;;
    *)
        echo "Discord bootstrap returned an invalid app directory: $app_dir" >&2
        exit 2
        ;;
esac

discord_app="$discord_root/$app_dir"
discord_host="$discord_app/$EXE"
if [ ! -x "$discord_host" ]; then
    echo "Discord host is missing after bootstrap: $discord_host" >&2
    exit 2
fi

apply_discord_runtime_fixes

if [ -x "$VENCORD_PATCHER" ]; then
    if command -v flock >/dev/null 2>&1; then
        if ! flock -w 30 "$discord_root/.vencord-patch.lock" \
            "$VENCORD_PATCHER" "$discord_app/resources"; then
            echo "Warning: Vencord injection failed; launching vanilla Discord" >&2
        fi
    elif ! "$VENCORD_PATCHER" "$discord_app/resources"; then
        echo "Warning: Vencord injection failed; launching vanilla Discord" >&2
    fi
else
    echo "Warning: Vencord patch helper is missing: $VENCORD_PATCHER" >&2
fi

exec "$discord_host" $discord_flags "$@"
EOF
chmod 0755 /usr/bin/discord
if [[ -e /usr/share/discord/chrome-sandbox ]]; then
  chmod 4755 /usr/share/discord/chrome-sandbox
fi

# Drop the legacy Discord Flatpak RPC bridge if it is present from an older
# image or layer. This image installs the native Discord RPM, and the bridge can
# proxy its own socket into itself when no Flatpak Discord process owns the
# target, flooding journald and burning CPU.
rm -f \
  /etc/systemd/user/default.target.wants/discord-flatpak-rpc-bridge.service \
  /etc/systemd/user/default.target.wants/discord-flatpak-rpc-bridge.socket \
  /etc/systemd/user/sockets.target.wants/discord-flatpak-rpc-bridge.socket \
  /etc/systemd/user/discord-flatpak-rpc-bridge.socket \
  /etc/systemd/user/discord-flatpak-rpc-bridge.service \
  /usr/lib/systemd/user/default.target.wants/discord-flatpak-rpc-bridge.service \
  /usr/lib/systemd/user/default.target.wants/discord-flatpak-rpc-bridge.socket \
  /usr/lib/systemd/user/sockets.target.wants/discord-flatpak-rpc-bridge.socket \
  /usr/lib/systemd/user/discord-flatpak-rpc-bridge.socket \
  /usr/lib/systemd/user/discord-flatpak-rpc-bridge.service

# Current RPMs own the hicolor icon directly. Never replace that payload with
# a symlink to the legacy /usr/share/discord layout (absent in bootstrap RPMs).
discord_icon=/usr/share/icons/hicolor/256x256/apps/discord.png
if [[ ! -s "$discord_icon" && -s /usr/share/discord/discord.png ]]; then
  install -Dm0644 /usr/share/discord/discord.png "$discord_icon"
fi
test -s "$discord_icon"

###############################################################################
# Build Vencord with the James OS plugins for updater-managed Discord installs
###############################################################################
git clone --depth=1 --branch "${VENCORD_TAG}" https://github.com/Vendicated/Vencord.git /tmp/Vencord
git -C /tmp/Vencord checkout "${VENCORD_REF}"
cp -a /tmp/vencord-overlay/src/. /tmp/Vencord/src/
export HOME=/tmp
export XDG_CONFIG_HOME=/tmp/.config
export XDG_DATA_HOME=/tmp/.local/share
export npm_config_cache=/tmp/npm-cache
export npm_config_prefix=/tmp/npm-global
npm install -g pnpm@12.15.0
export PATH="/tmp/npm-global/bin:${PATH}"
(
  cd /tmp/Vencord
  pnpm install --frozen-lockfile
  pnpm build --dev --disable-updater
  printf '%s\n' "${VENCORD_TAG} ${VENCORD_REF}" > dist/james-os-version.txt
  install -Dm0644 dist/james-os-version.txt /usr/share/vencord/james-os-version.txt
  install -Dm0644 dist/patcher.js /usr/share/vencord/patcher.js
  install -Dm0644 dist/preload.js /usr/share/vencord/preload.js
  install -Dm0644 dist/renderer.js /usr/share/vencord/renderer.js
  install -Dm0644 dist/renderer.css /usr/share/vencord/renderer.css
)

test -f /usr/share/vencord/patcher.js
test -f /usr/share/vencord/preload.js
test -f /usr/share/vencord/renderer.js
test -f /usr/share/vencord/renderer.css

if [[ -f /usr/share/discord/resources/app.asar ]]; then
  node /usr/bin/patch-discord-vencord-asar.mjs /usr/share/discord/resources
  test -f /usr/share/discord/resources/_app.asar
  test -f /usr/share/discord/resources/app.asar
  grep -aqF '/usr/share/vencord/patcher.js' /usr/share/discord/resources/app.asar
else
  echo "Discord package uses updater-managed app directories; Vencord will be injected at launch"
fi

# Enable the KDE idle sync watcher for all users by default.
mkdir -p /usr/lib/systemd/user/graphical-session.target.wants
ln -sfn /usr/lib/systemd/user/kde-discord-idle-sync.service \
  /usr/lib/systemd/user/graphical-session.target.wants/kde-discord-idle-sync.service
ln -sfn /usr/lib/systemd/user/kvm-display-recover.service \
  /usr/lib/systemd/user/graphical-session.target.wants/kvm-display-recover.service


###############################################################################
# Remove unwanted packages
###############################################################################
if [[ "$image_base" == bazzite ]]; then
  # Filter both the baked list and the rebase helper's live upstream list.
  /usr/bin/james-os-filter-flatpaks --configure-image
  dnf5 remove -y gnome-disk-utility
  dnf5 remove -y lutris
  dnf5 remove -y nodejs nodejs22 npm nodejs22-npm
fi

###############################################################################
# Relocate 1Password into /usr (so it's captured in the OSTree commit)
###############################################################################
mv /var/opt/1Password /usr/lib/1Password

###############################################################################
# Permissions, groups, hardening
###############################################################################
# Choose high numeric GIDs that won't collide with regular user groups
GID_ONEPASSWORD=1500
GID_ONEPASSWORDCLI=1600

# Create the groups in the image itself. Relying only on sysusers.d is not
# sufficient on deployed ostree systems when systemd-sysusers is skipped because
# /etc does not need an update.
ensure_system_group_gid() {
  local group_name="$1"
  local expected_gid="$2"
  local existing_group
  local existing_gid
  local gid_owner

  existing_group="$(getent group "${group_name}" || true)"
  if [[ -n "${existing_group}" ]]; then
    existing_gid="$(cut -d: -f3 <<<"${existing_group}")"
    if [[ "${existing_gid}" != "${expected_gid}" ]]; then
      gid_owner="$(getent group "${expected_gid}" | cut -d: -f1 || true)"
      if [[ -n "${gid_owner}" && "${gid_owner}" != "${group_name}" ]]; then
        echo "Cannot set ${group_name} to GID ${expected_gid}: already used by ${gid_owner}" >&2
        exit 1
      fi
      groupmod --gid "${expected_gid}" "${group_name}"
    fi
  else
    gid_owner="$(getent group "${expected_gid}" | cut -d: -f1 || true)"
    if [[ -n "${gid_owner}" ]]; then
      echo "Cannot create ${group_name} with GID ${expected_gid}: already used by ${gid_owner}" >&2
      exit 1
    fi
    groupadd --system --gid "${expected_gid}" "${group_name}"
  fi
}

ensure_system_group_gid onepassword "${GID_ONEPASSWORD}"
ensure_system_group_gid onepassword-cli "${GID_ONEPASSWORDCLI}"

# Chromium sandbox binaries must be root-owned before setuid is enabled.
for sandbox_bin in \
  /usr/lib/1Password/chrome-sandbox \
  /usr/lib64/discord/chrome-sandbox \
  /usr/lib/discord/chrome-sandbox
do
  if [[ -f "${sandbox_bin}" ]]; then
    chown root:root "${sandbox_bin}"
    chmod 4755 "${sandbox_bin}"
  fi
done

# Helper & CLI binaries need dedicated groups + setgid
chgrp ${GID_ONEPASSWORD} /usr/lib/1Password/1Password-BrowserSupport
chmod g+s               /usr/lib/1Password/1Password-BrowserSupport

ONEPASSWORD_MCP_BIN=""
for candidate in \
  /usr/lib/1Password/1password-mcp \
  /usr/lib/1Password/onepassword-mcp
do
  if [[ -x "${candidate}" ]]; then
    ONEPASSWORD_MCP_BIN="${candidate}"
    break
  fi
done

if [[ -z "${ONEPASSWORD_MCP_BIN}" ]]; then
  echo "1Password MCP executable not found at a supported path" >&2
  exit 1
fi

chgrp ${GID_ONEPASSWORD} "${ONEPASSWORD_MCP_BIN}"
chmod g+s               "${ONEPASSWORD_MCP_BIN}"

chgrp ${GID_ONEPASSWORDCLI} /usr/bin/op
chmod g+s                 /usr/bin/op

# sysusers file – creates groups (once) at boot
cat > /usr/lib/sysusers.d/onepassword.conf <<EOF
g onepassword     ${GID_ONEPASSWORD}
g onepassword-cli ${GID_ONEPASSWORDCLI}
EOF
if [[ "$image_base" == kinoite ]] && getent group onepassword-mcp >/dev/null; then
  echo 'g onepassword-mcp -' >> /usr/lib/sysusers.d/onepassword.conf
fi

# Ensure upgraded ostree deployments materialize these groups in /etc/group.
# systemd-sysusers.service is conditional on /etc needing an update, which can
# skip new sysusers snippets on already-installed systems.
cat > /usr/lib/systemd/system/james-os-1password-groups.service <<'EOF'
[Unit]
Description=Ensure 1Password integration groups exist
Documentation=man:sysusers.d(5) man:systemd-sysusers(8)
DefaultDependencies=no
After=systemd-remount-fs.service
Before=sysinit.target
ConditionPathExists=/usr/lib/sysusers.d/onepassword.conf

[Service]
Type=oneshot
ExecStart=/usr/bin/systemd-sysusers /usr/lib/sysusers.d/onepassword.conf

[Install]
WantedBy=sysinit.target
EOF

mkdir -p /usr/lib/systemd/system/sysinit.target.wants
ln -sfn ../james-os-1password-groups.service \
  /usr/lib/systemd/system/sysinit.target.wants/james-os-1password-groups.service

# tmpfiles rule – recreates /opt/1Password symlink on every boot
cat > /usr/lib/tmpfiles.d/onepassword.conf <<'EOF'
L /var/opt/1Password - - - - /usr/lib/1Password
EOF

###############################################################################
# Cleanup – drop repo files & dnf caches to keep image lean
###############################################################################
rm -f /etc/yum.repos.d/1password.repo
dnf5 clean all
rm -rf /var/cache/dnf
