#!/usr/bin/env bash
set -euo pipefail

here=$(dirname "$0")
mapfile -t packages < <(awk 'NF && $1 !~ /^#/ {print $1}' "$here/packages")

# The base supplies Fedora's Steam-only RPM Fusion repo and public key.
# Scope the two temporary vendor repositories to their own packages.
sed -i '/^\[1password\]/a includepkgs=1password,1password-cli' /etc/yum.repos.d/1password.repo
cat > /etc/yum.repos.d/james-os-tailscale.repo <<'REPO'
[tailscale-stable]
name=Tailscale stable
baseurl=https://pkgs.tailscale.com/stable/fedora/$basearch
includepkgs=tailscale
gpgcheck=1
repo_gpgcheck=1
gpgkey=https://pkgs.tailscale.com/stable/fedora/repo.gpg
REPO

# The Discord two-pass encoder needs libx264. Keep Fedora's FFmpeg CLI
# and limit RPM Fusion Free to the codecs and companion Mesa VA drivers.
curl -fsSL 'https://rpmfusion.org/keys?action=AttachFile&do=get&target=RPM-GPG-KEY-rpmfusion-free-fedora-2020' \
  -o /tmp/james-os-rpmfusion-free.key
fingerprint=$(gpg --batch --show-keys --with-colons /tmp/james-os-rpmfusion-free.key | awk -F: '$1 == "fpr" { print $10; exit }')
test "$fingerprint" = E9A491A3DE247814E7E067EAE06F8ECDD651FF2E
cat > /etc/yum.repos.d/james-os-rpmfusion-free.repo <<'REPO'
[james-os-rpmfusion-free]
name=RPM Fusion Free for JamesOS
baseurl=https://download1.rpmfusion.org/free/fedora/releases/$releasever/Everything/$basearch/os/
includepkgs=libavcodec-freeworld,mesa-va-drivers-freeworld,vvenc-libs,x264-libs,x265-libs
gpgcheck=1
gpgkey=file:///tmp/james-os-rpmfusion-free.key
[james-os-rpmfusion-free-updates]
name=RPM Fusion Free Updates for JamesOS
baseurl=https://download1.rpmfusion.org/free/fedora/updates/$releasever/$basearch/
includepkgs=libavcodec-freeworld,mesa-va-drivers-freeworld,vvenc-libs,x264-libs,x265-libs
gpgcheck=1
gpgkey=file:///tmp/james-os-rpmfusion-free.key
REPO

dnf5 -y --enable-repo=rpmfusion-nonfree-steam --setopt=install_weak_deps=False \
  install "${packages[@]}" libavcodec-freeworld

# The pinned Kinoite base already contains the document portal, so `install`
# alone leaves its older version in place. Pull the supported Fedora update
# explicitly; 1.22.2 includes upstream document-portal mount lifecycle fixes.
dnf5 -y --refresh upgrade xdg-desktop-portal
rpm -q --whatprovides 'xdg-desktop-portal >= 1.22.2'

# Resolve Fedora's graphics stack first. Freeworld tracks the upstream Mesa
# version, but its RPM release can differ. Never let it select Fedora Mesa.
mesa=$(rpm -q --qf '%{VERSION}' mesa-dri-drivers.x86_64)
drivers=("mesa-va-drivers-freeworld-$mesa-*.x86_64" "mesa-va-drivers-freeworld-$mesa-*.i686")
if [[ $mesa == 26.2.8 ]]; then
  # RPM Fusion rotated to 26.3.2 ahead of Fedora 45. Use the retained
  # signed pair only for this version. Remove when the base moves past it.
  mirror=https://ftp.fi.muni.cz/pub/linux/rpmfusion/free/fedora/updates/45/x86_64/m
  drivers=()
  for arch in x86_64 i686; do
    file=mesa-va-drivers-freeworld-26.2.8-1.fc45.$arch.rpm
    curl -fsSL --retry 3 "$mirror/$file" -o "/tmp/$file"
    drivers+=("/tmp/$file")
  done
  sha256sum -c <<'SHA256'
bd6b76aacd86d4722c1e7c965a813631b885890f8b3fb8584a674d3fdfcb76d7  /tmp/mesa-va-drivers-freeworld-26.2.8-1.fc45.x86_64.rpm
5ae5fc530bb619bac5877e158d6cc1e873c44e9e3b09a98223ef43c86ca609e5  /tmp/mesa-va-drivers-freeworld-26.2.8-1.fc45.i686.rpm
SHA256
fi
dnf5 -y --setopt=localpkg_gpgcheck=True --setopt=install_weak_deps=False install "${drivers[@]}"
rm -f /etc/yum.repos.d/james-os-{tailscale,rpmfusion-free}.repo /tmp/james-os-rpmfusion-free.key
systemctl disable tailscaled.service

# pressure-vessel rebuilds its own VA search path and otherwise imports
# Fedora's codec-limited driver even when host libva prefers Freeworld.
test "$(readlink -f /usr/bin/steam)" = /usr/lib/steam/bin_steam.sh
test -x /usr/lib/steam/bin_steam.sh
rm /usr/bin/steam
cat > /usr/bin/steam <<'EOF'
#!/bin/sh
if [ -z "${LIBVA_DRIVERS_PATH+x}" ]; then
  export LIBVA_DRIVERS_PATH=/usr/lib64/dri-nonfree:/usr/lib/dri-nonfree:/usr/lib64/dri-freeworld:/usr/lib/dri-freeworld:/usr/lib64/dri:/usr/lib/dri
fi
exec /usr/lib/steam/bin_steam.sh "$@"
EOF
chmod 0755 /usr/bin/steam

# Keep the stock display stack and primary device rules. The Fedora kernel
# ships NTSYNC as a module. Load it at boot for Proton on this image.
find /usr/lib/modules -name 'ntsync.ko*' -print -quit | grep -q .
printf '%s\n' ntsync > /usr/lib/modules-load.d/james-os-ntsync.conf

# Drop the optional app frontends while retaining shared KDE dependencies.
dnf5 -y remove --no-autoremove kwrite khelpcenter kcharselect plasma-workspace-wallpapers krdp krfb

# Pin the upstream KDE-compatible script and license. No Terra repository.
scopebuddy_ref=44ab54e0fe9b16d54da65eeb9e1e535a5085189e
scopebuddy_url="https://raw.githubusercontent.com/OpenGamingCollective/ScopeBuddy/$scopebuddy_ref"
curl -fsSL "$scopebuddy_url/bin/scopebuddy" -o /tmp/scopebuddy
curl -fsSL "$scopebuddy_url/LICENSE" -o /tmp/scopebuddy-LICENSE
sha256sum -c <<'SHA256'
285a9fd04d5d07408df8f3e8734ab163dd142e3940eb660443ec140edb36fcb3  /tmp/scopebuddy
c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4  /tmp/scopebuddy-LICENSE
SHA256
install -Dm0755 /tmp/scopebuddy /usr/bin/scopebuddy
ln -s scopebuddy /usr/bin/scb
install -Dm0644 /tmp/scopebuddy-LICENSE /usr/share/licenses/scopebuddy/LICENSE
printf '%s\n' "$scopebuddy_ref" > /usr/share/licenses/scopebuddy/source-commit
