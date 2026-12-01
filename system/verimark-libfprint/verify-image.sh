#!/usr/bin/env bash
# Final-image check: the swapped libfprint carries the VeriMark driver, was
# built from the libfprint release the image ships, and links cleanly.
set -euo pipefail

lib=/usr/lib64/libfprint-2.so.2.0.0
info=/usr/share/james-os/verimark-libfprint/build-info

test -f "$info"
built_nvr=$(sed -n 's/^LIBFPRINT_NVR=//p' "$info")
installed_nvr=$(rpm -q --queryformat '%{VERSION}-%{RELEASE}' libfprint)
if [[ "$built_nvr" != "$installed_nvr" ]]; then
  echo "verimark-libfprint: built for libfprint ${built_nvr}, image has ${installed_nvr}" >&2
  exit 1
fi

grep -qaF 'Synaptics/Validity (pre-Prometheus)' "$lib" || {
  echo "verimark-libfprint: ${lib} is not the VeriMark build" >&2
  exit 1
}
test "$(readlink /usr/lib64/libfprint-2.so.2)" = libfprint-2.so.2.0.0

missing=$(ldd "$lib" | grep 'not found' || true)
if [[ -n "$missing" ]]; then
  echo "verimark-libfprint: unresolved libraries: ${missing}" >&2
  exit 1
fi
echo "verimark-libfprint: libfprint ${installed_nvr} with validity-0088 installed"
