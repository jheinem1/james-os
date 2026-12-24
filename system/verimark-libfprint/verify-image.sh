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

daemon=/usr/libexec/fprintd
test -x "$daemon"
test "$(rpm -qf --qf '%{NAME} %{VENDOR}' "$daemon")" = "fprintd JamesOS"
test "$(sed -n 's/^FPRINTD_FEDORA_NVR=//p' "$info")" = "$(rpm -q --qf '%{VERSION}-%{RELEASE}' fprintd-pam)"
test "$(sed -n 's/^FPRINTD_NVR=//p' "$info")" = "$(rpm -q --queryformat '%{VERSION}-%{RELEASE}' fprintd)"
test "$(sed -n 's/^FPRINTD_SHA256=//p' "$info")" = "$(sha256sum "$daemon" | cut -d' ' -f1)"
test "$(sed -n 's/^FPRINTD_PATCH_SHA256=//p' "$info")" = \
  "$(sha256sum "$(dirname "$info")/fprintd-claim.patch" | cut -d' ' -f1)"
LD_BIND_NOW=1 "$daemon" --help >/dev/null
echo "verimark-libfprint: patched fprintd matches the build and loads successfully"
