# JamesOS stable channels

| Install | Update origin | Purpose |
| --- | --- | --- |
| JamesOS Kinoite 45 | `ghcr.io/jheinem1/james-os-kinoite:stable` | Default JamesOS release after explicit promotion |
| JamesOS Bazzite | `ghcr.io/jheinem1/james-os:latest` | Existing Bazzite installations and their scheduled updates |

The initial Kinoite version is `45.20261210.1`. Each new release advances
`JAMES_OS_VERSION` in the Containerfile. Discover uses the numeric OCI version
to offer an update. The versioned container tag is permanent. Stable points to
the same manifest digest. Candidate and preview tags are for qualification.

The Bazzite channel keeps its original repository, date tags, and signed
deployments. The 2026-12-10 Bazzite image is retained as
`ghcr.io/jheinem1/james-os:20261210` at
`sha256:86a1265fa0f9d7cff8791d0182ddf1faf947389198c79ad02e0291c9ef8d2e50`.
The scheduled Bazzite workflow checks out the existing revision 8 source at
`f0188b8debbb342d8f2c188ebd6ef9c56437be66`. Changes to Kinoite on main
have no effect on that build.

## Choose Kinoite explicitly

The supported migration starts on the signed JamesOS Bazzite channel. A fresh
installation can start with Fedora's signed Kinoite installer and use the
same signed rebase. Before changing either system, record its origin and
check deployment state, free space on `/boot`, locally layered RPMs, and
kernel overrides. Let any pending deployment finish first. Back up anything
in shared `/var` or home that matters because rollback only changes the
system deployment. Keep the running deployment pinned:

```sh
rpm-ostree status
df -h /boot /boot/efi
index=$(rpm-ostree status --json | jq -er '.deployments | to_entries[] | select(.value.booted) | .key')
sudo ostree admin pin "$index"
```

Verify the published stable digest and its build attestation against
[`cosign.pub`](../cosign.pub) from the reviewed release commit. Verify that the
attestation identifies the same digest, version, source, and base. Install the
reviewed public key and configure the specific repository for container signature
enforcement. Keep existing signature rules and set a fail-closed default if the
effective policy defaults to accepting unsigned images. Review the policy diff
before installing it, especially on a machine with other container origins.

```sh
sudo install -Dm0644 cosign.pub /etc/pki/containers/james-os-kinoite.pub
policy=/etc/containers/policy.json
if ! test -r "$policy"; then policy=/usr/share/containers/policy.json; fi
tmp=$(mktemp)
jq '.transports.docker["ghcr.io/jheinem1/james-os-kinoite"] = [{
      type:"sigstoreSigned",
      keyPath:"/etc/pki/containers/james-os-kinoite.pub",
      signedIdentity:{type:"matchRepository"}
    }] |
    if any(.default[]; .type == "insecureAcceptAnything")
    then .default = [{type:"reject"}] else . end' "$policy" > "$tmp"
diff -u "$policy" "$tmp"
sudo install -m0644 "$tmp" /etc/containers/policy.json
rm "$tmp"
sudo install -d -m0755 /etc/containers/registries.d
printf '%s\n' 'docker:' '  ghcr.io/jheinem1/james-os-kinoite:' '    use-sigstore-attachments: true' |
  sudo tee /etc/containers/registries.d/james-os-kinoite.yaml >/dev/null
```

Recheck the stable tag against the verified digest immediately before
staging, then check rpm-ostree reported the same staged digest while the
prior deployment stayed pinned:

```sh
sudo rpm-ostree rebase ostree-image-signed:registry:ghcr.io/jheinem1/james-os-kinoite:stable
rpm-ostree status
```

Restart normally when ready. On Kinoite, open **System Update** to stage
updates in Discover. **Roll Back System** selects the previous deployment.
A pinned Bazzite deployment stays available in the boot menu even after
later Kinoite upgrades. Choose it there or use `rpm-ostree rollback` when it
is still the immediate previous deployment. Reboots remain operator actions.

## Release operator

1. Review the source diff and keep the legacy channel on Bazzite. The build on
   `release/kinoite45-candidate` exports a unique candidate tag, signs the
   exact digest with the JamesOS key, and attaches build provenance. PR and
   main push checks have read-only permissions.
2. In Boat, test that digest through a clean QCOW2 boot, the signed
   Bazzite migration, **System Update**, **Roll Back System**, and key apps.
   Record both booted digests and verify the signature and provenance.
3. Check remote main, open checks, and the exact candidate again. Bring the
   reviewed commit to main with its identity intact if repository rules
   permit. If the resulting main commit differs, build and qualify that
   commit before dispatching promotion.
4. After approval, dispatch **Kinoite checks, candidate, and promotion** from
   main with the exact digest and reviewed Boat evidence. The workflow
   verifies the current source, version, signature, and signed build
   attestation. It creates the immutable version alias before moving
   `james-os-kinoite:stable`. Verify both aliases by digest before updating
   the default GitHub release. Keep the Bazzite Git release and image tags.

The current base is a digest-pinned Fedora CI bootable image. Fedora's signed
OSTree release and installer are separate artifacts. Keep a retained copy of
the pinned base before its upstream expiration, or qualify a refreshed pin
for the next release. The published JamesOS image contains its layers and
remains usable without pulling the build base.
