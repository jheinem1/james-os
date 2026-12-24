#!/usr/bin/bash
# Image build only. The RPM transaction uses a private keyring for this one
# package. The OS keyring and signature requirements must remain unchanged.
set -euo pipefail
test ! -e /run/ostree-booted
test ! -e /var/lib/fprint || test -z "$(ls -A /var/lib/fprint)"
here=$(dirname "$(readlink -f "$0")")
source "$here/pin.env"
cd "${1:?usage: install-rpm.sh RPM_OUTPUT}"
sha256sum -c SHA256SUMS
pkg=fprintd-$FPRINTD_RELEASE.x86_64.rpm
stock=fprintd-$FPRINTD_NVR.x86_64.rpm
printf '%s  %s\n' "$FPRINTD_STOCK_SHA256" "$stock" | sha256sum -c -
test "$(rpm -q --qf '%{SHA256HEADER}' fprintd)" = "$(rpm -qp --qf '%{SHA256HEADER}' "$stock")"
test "$(rpm -q --qf '%{VERSION}-%{RELEASE}' fprintd-pam)" = "$FPRINTD_NVR"
test "$(rpm -qf --qf '%{NAME}' /usr/libexec/fprintd)" = fprintd
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
rpmkeys --list > "$work/keys"
test "$(sha256sum /usr/libexec/fprintd | cut -d' ' -f1)" = \
    "$(rpm -q --dump fprintd | awk '$1=="/usr/libexec/fprintd" {print $4}')"
# Refuse to replace locally edited config, clients or service policy.
if ! rpm -V --nomtime fprintd fprintd-pam > "$work/verify"; then
    grep -qxE 'missing +/var/lib/fprint' "$work/verify"
    test "$(wc -l < "$work/verify")" = 1
fi
(
    export XDG_CONFIG_HOME="$work"
    mkdir "$work/rpm" "$work/trust"
    printf '%%_keyring fs\n%%_keyringpath %s/trust/\n' "$work" > "$work/rpm/macros"
    test "$(rpm --eval '%{_keyring}')" = fs
    test "$(rpm --eval '%{_keyringpath}')" = "$work/trust/"
    rpmkeys --import build.asc
    rpmkeys -Kv "$pkg"
    test "$(rpm -qp --qf '%{NEVRA}' "$pkg")" = "fprintd-$FPRINTD_RELEASE.x86_64"
    test "$(rpm -qp --qf '%{VENDOR}' "$pkg")" = JamesOS
    rpm -U --test "$pkg"
    rpm -U "$pkg"
    test "$(rpm -q --qf '%{SHA256HEADER}' fprintd)" = "$(rpm -qp --qf '%{SHA256HEADER}' "$pkg")"
)
rpmkeys --list > "$work/after"
cmp "$work/keys" "$work/after"
rpm -V --nomtime fprintd fprintd-pam
dir=/usr/share/james-os/verimark-libfprint
install -m0644 "$here/fprintd-claim.patch" "$dir/"
cat >> "$dir/build-info" <<INFO
FPRINTD_NVR=$FPRINTD_RELEASE
FPRINTD_FEDORA_NVR=$FPRINTD_NVR
FPRINTD_FEDORA_SRC_SHA256=$FPRINTD_SRC_SHA256
FPRINTD_FEDORA_RPM_SHA256=$FPRINTD_STOCK_SHA256
FPRINTD_RPM_SHA256=$(sha256sum "$pkg" | cut -d' ' -f1)
FPRINTD_PATCH_SHA256=$(sha256sum "$here/fprintd-claim.patch" | cut -d' ' -f1)
FPRINTD_SHA256=$(sha256sum /usr/libexec/fprintd | cut -d' ' -f1)
INFO
