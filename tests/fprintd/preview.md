# Isolated fprintd preview (historical qualification)

The registry package used below is retired from publishing. Its exact signed
parent digest is intentionally retained to reproduce historical qualification;
this is not a supported update origin or a new-install image.

These commands are for a disposable amd64 Boat environment with Docker
Buildx and the containerd image store. Keep the source checkout clean and
the output outside it. No registry writes are needed. Never import the
disposable RPM key into a workstation. The only supported preview for
this check is a child of the exact signed December 8 image. The normal
Containerfile builds a different, newer OS.

## Build inputs

From a reviewed commit, check the JamesOS public key independently, then
verify the exact parent and fetch its immutable digest.

```bash
set -euo pipefail
test -z "$(git status --porcelain)"
parent=ghcr.io/jheinem1/james-os-kinoite-preview-fcb06516@sha256:0a6227fcd10ed73cae60209e07f348971b2114b5620548d1f4620361b24c26f4
echo '799aaaf44f45c5dd4517bbba20eb7db805173a041ac153afb28e0de3c473c4cd  cosign.pub' | sha256sum -c -
cosign verify --key cosign.pub "$parent" |
  jq -e --arg d "${parent#*@}" 'any(.[]; .critical.image["docker-manifest-digest"] == $d)'
docker pull "$parent"
revision=$(git rev-parse HEAD)
component=system/verimark-libfprint
```

For an independent rebuild, create a new empty output directory. Each
build signs the RPM with a new throwaway key. A rebuild needs its own
review and tests. To reuse a qualified artifact, set `rpms` to its
directory and skip this build.

```bash
rpms=$(mktemp -d)
docker buildx build --platform linux/amd64 --target fprintd-artifacts \
  --output "type=local,dest=$rpms" -f Containerfile .
```

Check the hashes against the independent qualification record. Set
`PACKAGE_SHA256` from that record. The public key and checksum file from
an untrusted artifact alone cannot establish authenticity.

```bash
(cd "$rpms" && sha256sum -c SHA256SUMS)
pkg=fprintd-1.94.5-6.fc45.jamesos.1.x86_64.rpm
echo "${PACKAGE_SHA256:?}  $rpms/$pkg" | sha256sum -c -
docker buildx build --platform linux/amd64 --provenance=false --sbom=false \
  --build-context "rpms=$rpms" --build-arg "SOURCE_REVISION=$revision" \
  --build-arg "PACKAGE_SHA256=$PACKAGE_SHA256" --load -t fprint-preview \
  -f "$component/Containerfile.preview" .
docker image inspect fprint-preview --format '{{json .Descriptor}}'
```

## Qualification and reversal

Compare parent and child RPM inventories with
`rpm -qa --qf '%{NAME} %{EVR} %{ARCH} %{SHA256HEADER}\n' | LC_ALL=C sort`.
Only fprintd can change. Check the original service and D-Bus files,
PolicyKit action, client executables, configuration, libfprint and PAM
module by SHA-256. Check the default keyring, RPM ownership, the
`fprintd_exec_t` file context and effective sandbox settings. Booted
SELinux enforcement needs a separate test.

For the package round trip, use the parent image in a disposable systemd
container with no network, no host state and the virtual device fixture
from [the regression instructions](README.md). Mount the verified RPM
output read-only at `/out` and empty directories over `/etc/yum.repos.d`
and `/usr/share/dnf5/repos.d` in that container. Save the initial inventory,
a synthetic verification and the hashes of its synthetic state. Stop the
fixture service before each transaction.

```bash
set -euo pipefail
test -f /.dockerenv && test ! -e /run/ostree-booted
test -f /run/systemd/system/fprintd.service.d/qa.conf
(cd /out && sha256sum -c SHA256SUMS)
systemctl stop fprintd
(
  export XDG_CONFIG_HOME=$(mktemp -d)
  trap 'rm -rf -- "$XDG_CONFIG_HOME"' EXIT
  mkdir "$XDG_CONFIG_HOME/rpm" "$XDG_CONFIG_HOME/trust"
  printf '%%_keyring fs\n%%_keyringpath %s/trust/\n' "$XDG_CONFIG_HOME" > "$XDG_CONFIG_HOME/rpm/macros"
  test "$(rpm --eval '%{_keyring}')" = fs
  rpmkeys --import /out/build.asc
  rpmkeys -Kv /out/fprintd-1.94.5-6.fc45.jamesos.1.x86_64.rpm
  rpm-ostree override replace --cache-only /out/fprintd-1.94.5-6.fc45.jamesos.1.x86_64.rpm
)
systemctl daemon-reload
systemctl start fprintd
timeout 30 python3 /qa/tests/fprintd/claim.py
# Verify the same synthetic print and compare inventories before reversing.
systemctl stop fprintd
rpmkeys -Kv /out/fprintd-1.94.5-6.fc45.x86_64.rpm
rpm-ostree override replace --cache-only /out/fprintd-1.94.5-6.fc45.x86_64.rpm
systemctl daemon-reload
rpm -V --nomtime fprintd fprintd-pam
```

Verify again with the same synthetic state. Every original package header
and protected file must match. This exercises rpm-ostree's container path.
It does not create a bootloader entry or prove deployment rollback.

## Signing boundary

Keep the single new layer and exact parent digest together. Review the
manifest, revision, RPM inventory and package hash before any separate
authorization to sign. The regular candidate workflow builds the main
Containerfile and attests a different base. It cannot sign this isolated
preview as-is. A dedicated preview signer must preserve the manifest
digest, bind the revision and actual parent to the attestation, and supply
both a native containers/image signature and a Cosign signature. Verify
the repository-specific trust policy before any signed rebase. Never
promote this parent-specific preview to stable.
