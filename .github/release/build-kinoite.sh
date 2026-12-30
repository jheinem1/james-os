#!/usr/bin/env bash
set -euo pipefail

work="$RUNNER_TEMP/kinoite-candidate"
# Optional Periphery preview: auto (default) includes it when the image matches
# its qualified runtime and omits it otherwise; require fails unless included.
preview_mode=${PERIPHERY_PREVIEW:-auto}
case "$preview_mode" in auto|require|omit) ;; *) echo "Invalid PERIPHERY_PREVIEW=$preview_mode" >&2; exit 2 ;; esac
mkdir -p "$work/source"
git archive "$GITHUB_SHA" | tar -x -C "$work/source"

# Use containerd snapshots for the layer count in the Kinoite base.
if sudo test -s /etc/docker/daemon.json; then
    sudo cat /etc/docker/daemon.json
else
    printf '{}\n'
fi | jq '.features["containerd-snapshotter"] = true' > "$work/docker-daemon.json"
sudo install -m 0644 "$work/docker-daemon.json" /etc/docker/daemon.json
sudo systemctl restart docker
docker info --format '{{ .DriverStatus }}' | grep -F io.containerd.snapshotter.v1

registry=127.0.0.1:5090
docker run -d --name kinoite-build-registry -p "$registry:5000" \
    docker.io/library/registry@sha256:29172d09b5bc18e830ee72cb587f969766f6305b479daacab52575e1bbc27469
curl -fsS --max-time 5 --retry 12 --retry-all-errors --retry-delay 2 "http://$registry/v2/"
ref="$registry/jamesos/kinoite:candidate"
for attempt in 1 2 3; do
    if docker buildx build --platform linux/amd64 --provenance=false --sbom=false \
        --output "type=image,name=$ref,push=true,oci-mediatypes=true,compression=gzip,force-compression=true,registry.insecure=true" \
        --metadata-file "$work/build-metadata.json" --label "org.opencontainers.image.revision=$GITHUB_SHA" \
        --build-arg "PERIPHERY_PREVIEW=$preview_mode" \
        -f "$work/source/Containerfile" "$work/source" 2>&1 | tee "$work/build.log"; then
        break
    fi
    if ((attempt == 3)) || ! grep -q 'Unable to validate zchunk checksums' "$work/build.log"; then exit 1; fi
    sleep 30
done

skopeo inspect --raw --tls-verify=false "docker://$ref" > "$work/manifest.json"
digest=sha256:$(sha256sum "$work/manifest.json" | cut -d ' ' -f1)
test "$digest" = "$(jq -er '.["containerimage.digest"]' "$work/build-metadata.json")"
jq -e 'has("config") and all(.layers[]; .mediaType == "application/vnd.oci.image.layer.v1.tar+gzip")' "$work/manifest.json"
ref="$registry/jamesos/kinoite@$digest"
docker pull "$ref"
docker run --rm --network none "$ref" rpm -qa --qf '%{NAME}\t%{EVR}\t%{ARCH}\t%{VENDOR}\n' |
    LC_ALL=C sort > "$work/rpms.tsv"
preview_status=$(docker run --rm --network none "$ref" bash -euc '
    if [[ -e /usr/bin/james-os-periphery-preview ]]; then
        /usr/bin/james-os-periphery-preview --verify >&2
        echo included
    elif find / -xdev -iname "*periphery*" -print | grep . >&2; then
        exit 1
    else
        echo omitted
    fi')
[[ "$preview_status" =~ ^(included|omitted)$ ]]
if [[ "$preview_mode" == require && "$preview_status" != included ]]; then
    echo 'PERIPHERY_PREVIEW=require, but the candidate has no Periphery preview.' >&2
    exit 1
fi
printf 'Periphery preview %s (mode %s)\n' "$preview_status" "$preview_mode"
{
    echo "PERIPHERY_PREVIEW_STATUS=$preview_status"
    echo "CANDIDATE_DIGEST=$digest"
    echo "LOCAL_CANDIDATE=$ref"
    echo "RPM_INVENTORY_SHA256=$(sha256sum "$work/rpms.tsv" | cut -d ' ' -f1)"
} >> "$GITHUB_ENV"
printf 'Compiled candidate %s\n' "$digest"
