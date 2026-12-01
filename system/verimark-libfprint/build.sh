#!/usr/bin/env bash
# Build the base image's libfprint release with the Kensington VeriMark
# (06cb:0088) driver added. Runs in a throwaway build stage; only the library
# and a provenance file are copied into the final image.
#
# Usage: build.sh DESTINATION
set -euo pipefail

here=$(dirname "$(readlink -f "$0")")
# shellcheck source=pin.env
source "$here/pin.env"
dest=${1:?usage: build.sh DESTINATION}

# Rebuild exactly the libfprint release the base image ships, so the swapped
# library matches the installed typelib, fprintd and udev rules.
libfprint_version=$(rpm -q --queryformat '%{VERSION}' libfprint)
libfprint_nvr=$(rpm -q --queryformat '%{VERSION}-%{RELEASE}' libfprint)
echo "verimark-libfprint: base ships libfprint ${libfprint_nvr}"

dnf5 install -y --setopt=install_weak_deps=False \
  git-core meson ninja-build gcc gcc-c++ redhat-rpm-config binutils \
  glib2-devel libgusb-devel openssl-devel nss-devel pixman-devel \
  libgudev-devel gobject-introspection-devel cairo-devel

work=$(mktemp -d)
src="$work/libfprint"
git -c advice.detachedHead=false clone --quiet --depth 1 \
  --branch "v${libfprint_version}" "$LIBFPRINT_REPO" "$src"

driver="$work/driver"
git init --quiet "$driver"
git -C "$driver" fetch --quiet --depth 1 "$DRIVER_REPO" "$DRIVER_COMMIT"
git -C "$driver" -c advice.detachedHead=false checkout --quiet FETCH_HEAD
test "$(git -C "$driver" rev-parse HEAD)" = "$DRIVER_COMMIT"

install -d "$src/libfprint/drivers/validity-0088"
cp -p "$driver"/drivers/validity-0088/*.c "$driver"/drivers/validity-0088/*.h \
  "$src/libfprint/drivers/validity-0088/"
python3 "$here/register-driver.py" "$src"

# Same driver set and hardening flags as Fedora's package (%meson -Ddrivers=all).
# udev rules and hwdb stay disabled: the image keeps the RPM's copies.
CFLAGS=$(rpm --eval '%{build_cflags}')
CXXFLAGS=$(rpm --eval '%{build_cxxflags}')
LDFLAGS=$(rpm --eval '%{build_ldflags}')
export CFLAGS CXXFLAGS LDFLAGS
meson setup "$work/build" "$src" \
  --prefix=/usr --libdir=lib64 --buildtype=plain \
  -Ddrivers=all -Ddoc=false -Dgtk-examples=false -Dinstalled-tests=false \
  -Dudev_rules=disabled -Dudev_hwdb=disabled
meson compile -C "$work/build"

lib="$work/build/libfprint/libfprint-2.so.2.0.0"
grep -qaF fpi_device_validity_0088_get_type "$lib" || {
  echo "verimark-libfprint: built library lacks the validity-0088 driver" >&2
  exit 1
}
strip --strip-unneeded "$lib"

install -Dm0755 "$lib" "$dest/usr/lib64/libfprint-2.so.2.0.0"
install -d "$dest/usr/share/james-os/verimark-libfprint"
cat > "$dest/usr/share/james-os/verimark-libfprint/build-info" <<EOF
LIBFPRINT_NVR=${libfprint_nvr}
LIBFPRINT_SOURCE=${LIBFPRINT_REPO} v${libfprint_version}
DRIVER_SOURCE=${DRIVER_REPO}
DRIVER_COMMIT=${DRIVER_COMMIT}
EOF
install -m0644 "$driver/LICENSE" "$dest/usr/share/james-os/verimark-libfprint/LICENSE"
echo "verimark-libfprint: built libfprint ${libfprint_nvr} + validity-0088 ${DRIVER_COMMIT:0:12}"
