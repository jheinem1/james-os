#!/usr/bin/bash
# Only run inside the disposable Fedora 45 builder.
set -euo pipefail
export LC_ALL=C
here=$(dirname "$(readlink -f "$0")")
source "$here/pin.env"
out=$(realpath -m "${1:?usage: build-rpm.sh OUTPUT}")
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
mkdir -p "$work/SOURCES" "$out"
cd "$work/SOURCES"
base=https://kojipkgs.fedoraproject.org/packages/fprintd/${FPRINTD_NVR%-*}/${FPRINTD_NVR#*-}/data/signed/f577861e
for arch in src x86_64; do
    name=fprintd-$FPRINTD_NVR.$arch.rpm
    curl -fsSL --retry 3 "$base/$arch/$name" -o "$name"
done
stock=fprintd-$FPRINTD_NVR.x86_64.rpm
srpm=fprintd-$FPRINTD_NVR.src.rpm
printf '%s  %s\n' "$FPRINTD_SRC_SHA256" "$srpm" "$FPRINTD_STOCK_SHA256" "$stock" | sha256sum -c -
for input in "$stock" "$srpm"; do
    rpmkeys -Kv "$input" > "$work/check"
    grep -Fi 'key fingerprint: 4f50a6114cd5c6976a7f1179655a4b02f577861e: OK' "$work/check"
done
cp "$here/fprintd-claim.patch" .
rpmbuild -ba --define "_topdir $work" --define "_buildhost jamesos" "$here/fprintd.spec"
rpmfile=fprintd-$FPRINTD_RELEASE.x86_64.rpm
pkg=$work/RPMS/x86_64/$rpmfile
test "$(rpm -qp --qf '%{VENDOR}' "$pkg")" = JamesOS
test -z "$(rpm -qp --scripts "$pkg")"
rpm -qp --provides "$pkg" | grep -Fx "fprintd = $FPRINTD_NVR"
# Compare permissions, flags, owners, links and content, including all clients.
# Build ID directories may change, but only the daemon link may move.
for pair in "$stock:base" "$pkg:new"; do
    file=${pair%:*}
    label=${pair##*:}
    rpm -qp --requires "$file" > "$work/$label.requires"
    rpm -qp --qf '[%{FILENAMES} %{FILEMODES:octal} %{FILEFLAGS} %{FILEUSERNAME} %{FILEGROUPNAME} %{FILEDIGESTS} %{FILELINKTOS}\n]' "$file" |
        sed -E -e '\|^/usr/lib/\.build-id/[a-f0-9]{2} |d' \
               -e '\|^/usr/lib/\.build-id/.* /?\.\./\.\./\.\./\.\./usr/libexec/fprintd$|d' \
               -e '\|^/usr/libexec/fprintd |s/[a-f0-9]{64} $/DAEMON /' > "$work/$label.files"
done
diff -u "$work/"{base,new}.requires
diff -u "$work/"{base,new}.files
cp "$pkg" "$work/SRPMS/fprintd-$FPRINTD_RELEASE.src.rpm" "$stock" "$out/"
cd "$out"
sha256sum "$rpmfile" "fprintd-$FPRINTD_RELEASE.src.rpm" "$stock" > SHA256SUMS
