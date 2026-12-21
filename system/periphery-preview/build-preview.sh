#!/usr/bin/env bash
# Rebuild the qualified Periphery preview in the pinned Fedora 45 builder stage.
# This mirrors source/native/deps/fedora45/Containerfile. The archive must be
# byte-identical to the one qualified for KWin 6.8.4-1.fc45.
set -euo pipefail

source_dir=$1
out=$2
name=periphery-preview-6.8.4-1.fc45
archive_sha256=10261bd4bd187846bb44946197716c80b0ed58849b26d129cf251d5604c9b98a
plugin_sha256=0dc4364db2020ab97438e229401666e38ad076ec7837c6005c1ed0d49618bf87

install -d -m 0755 /opt/periphery
cp "$source_dir"/native/deps/fedora45/*.sha256 /opt/periphery/
cd /opt/periphery
key=/usr/share/pki/rpm-gpg/RPM-GPG-KEY-fedora-45-primary
echo "846912c73a910dab32da8ef0c0d68cb89d11ff514f598d2d1dd96d04d58b2425  $key" | sha256sum -c -
rpmkeys --import "$key"
dnf --repo=fedora --repo=updates download fedora-repos-archive-45-1.noarch
echo '7a4c1af525180bad6feb928966818931b386ed046ca54c695eb2b0caec1882ec  fedora-repos-archive-45-1.noarch.rpm' | sha256sum -c -
rpm -K fedora-repos-archive*.rpm
dnf -y --disablerepo='*' --setopt=localpkg_gpgcheck=True install fedora-repos-archive*.rpm
mkdir -p packages
cd packages
mapfile -t specs < <(sed -E 's/^.*  //; s/\.rpm$//' ../rpms.sha256 ../bindings.sha256)
dnf --repo=fedora --repo=updates --repo=updates-archive --setopt=max_parallel_downloads=12 download "${specs[@]}"
sha256sum -c --quiet ../rpms.sha256 ../bindings.sha256
rpm -K ./*.rpm > ../signatures.txt
if grep -v 'digests signatures OK' ../signatures.txt; then exit 1; fi
mv python3-pyside6-*.rpm python3-shiboken6-*.rpm ..
dnf -y --disablerepo='*' --setopt=localpkg_gpgcheck=True --setopt=install_weak_deps=False install ./*.rpm
sha256sum -c --quiet ../runtime.sha256
cd ..
rm -rf packages
useradd -m -u 1000 probe
dbus-uuidgen --ensure=/etc/machine-id

# Build unprivileged at the same path as the qualified build.
install -d -o probe -g probe -m 0755 /work
cp -a "$source_dir" /work/source
chown -R probe:probe /work/source
runuser -u probe -- env -i HOME=/home/probe USER=probe LOGNAME=probe LANG=C.UTF-8 \
    PATH=/usr/local/bin:/usr/bin:/bin bash -euc '
    cd /work/source
    ./native/build.sh
    ./native/deps/fedora45/stage-preview.sh
    ./native/deps/fedora45/package-preview.sh
'
build=/work/source/native/build-6.8.4-1.fc45
echo "$plugin_sha256  $build/plugins/kwin/effects/plugins/periphery_native.so" | sha256sum -c -
echo "$archive_sha256  $build/$name.tar.gz" | sha256sum -c -

install -d -m 0755 "$out"
tar --no-same-owner -xzf "$build/$name.tar.gz" -C "$out"
(cd "$out/$name" && sha256sum -c --quiet SHA256SUMS)
