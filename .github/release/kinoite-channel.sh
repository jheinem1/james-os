#!/usr/bin/env bash
set -euo pipefail

mode=$1
case "$mode" in candidate|promote) ;; *) exit 2 ;; esac
repo=ghcr.io/jheinem1/james-os-kinoite
[[ "$CANDIDATE_DIGEST" =~ ^sha256:[0-9a-f]{64}$ ]]
ref="$repo@$CANDIDATE_DIGEST"
version=$(sed -n 's/^ARG JAMES_OS_VERSION=//p' Containerfile)
[[ "$version" =~ ^45\.[0-9]{8}\.[1-9][0-9]*$ ]]
base=$(sed -n 's|^FROM quay.io/fedora-ostree-desktops/kinoite@\(sha256:[0-9a-f]*\).*|\1|p' Containerfile | sort -u)
[[ "$base" =~ ^sha256:[0-9a-f]{64}$ ]]
predicate=https://github.com/jheinem1/james-os/attestations/kinoite-image-build/v1
# The candidate records whether the optional Periphery preview is in the image.
# Promotion can require it explicitly for a release that ships the preview.
preview=${PERIPHERY_PREVIEW_STATUS:-}
require_preview=${REQUIRE_PERIPHERY_PREVIEW:-false}
[[ "$require_preview" =~ ^(true|false)$ ]]
if [[ "$mode" == candidate ]]; then [[ "$preview" =~ ^(included|omitted)$ ]]; else preview=; fi

umask 077
temp=$(mktemp -d "$RUNNER_TEMP/kinoite-channel.XXXXXX")
trap 'rm -rf -- "$temp"' EXIT
export DOCKER_CONFIG="$temp/docker"
mkdir -p "$DOCKER_CONFIG" "$temp/registries"
printf '%s' "$GH_TOKEN" | docker login ghcr.io -u "$GITHUB_ACTOR" --password-stdin
auth="$DOCKER_CONFIG/config.json"
printf 'docker:\n  "%s":\n    use-sigstore-attachments: true\n' "$repo" > "$temp/registries/kinoite.yaml"
jq -n --arg repo "$repo" --arg key "$PWD/cosign.pub" '{
    default:[{type:"reject"}], transports:{docker:{($repo):[
        {type:"sigstoreSigned",keyPath:$key,signedIdentity:{type:"matchRepository"}}]}}}' > "$temp/policy.json"

digest_at() {
    local target=$1
    if ! skopeo inspect --raw --authfile "$auth" "docker://$target" \
        > "$temp/manifest.json" 2>"$temp/inspect.err"; then
        if grep -Eqi 'manifest unknown|name unknown' "$temp/inspect.err"; then
            printf '%s\n' absent
        else
            cat "$temp/inspect.err" >&2
            return 1
        fi
        return
    fi
    printf 'sha256:%s\n' "$(sha256sum "$temp/manifest.json" | cut -d ' ' -f1)"
}
config_at() {
    skopeo inspect --config --authfile "$auth" "docker://$1"
}
native_copy() {
    skopeo --registries.d "$temp/registries" --policy "$temp/policy.json" copy \
        --authfile "$auth" --preserve-digests --remove-signatures "docker://$ref" "$1"
}

if [[ "$mode" == candidate ]]; then
    tag="$repo:candidate-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"
    test "$(digest_at "$tag")" = absent
    [[ "$RPM_INVENTORY_SHA256" =~ ^[0-9a-f]{64}$ ]]
    printf '%s' "$COSIGN_PRIVATE_KEY" > "$temp/key"
    printf '\n' > "$temp/passphrase"
    skopeo --registries.d "$temp/registries" copy --preserve-digests \
        --src-tls-verify=false --dest-authfile "$auth" \
        --sign-by-sigstore-private-key "$temp/key" --sign-passphrase-file "$temp/passphrase" \
        --sign-identity "$ref" "docker://$LOCAL_CANDIDATE" "docker://$tag"
    test "$(digest_at "$tag")" = "$CANDIDATE_DIGEST"
    build_run="$GITHUB_SERVER_URL/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID"
    jq -n --arg source "$GITHUB_SHA" --arg base "$base" --arg version "$version" \
        --arg run "$build_run" --arg rpms "$RPM_INVENTORY_SHA256" --arg preview "$preview" '{
        sourceRevision:$source, baseDigest:$base, version:$version,
        buildRun:$run, rpmInventorySha256:$rpms, architecture:"amd64",
        peripheryPreview:$preview}' > "$temp/provenance.json"
    cosign sign --yes --key env://COSIGN_PRIVATE_KEY "$ref"
    cosign attest --yes --key env://COSIGN_PRIVATE_KEY --type "$predicate" --predicate "$temp/provenance.json" "$ref"
fi

test "$(digest_at "$ref")" = "$CANDIDATE_DIGEST"
config_at "$ref" | jq -e --arg sha "$GITHUB_SHA" --arg version "$version" '
    .architecture == "amd64" and .os == "linux" and
    .config.Labels["org.opencontainers.image.revision"] == $sha and
    .config.Labels["org.opencontainers.image.version"] == $version'
cosign verify --key cosign.pub "$ref" |
    jq -e --arg digest "$CANDIDATE_DIGEST" 'any(.[]; .critical.image["docker-manifest-digest"] == $digest)'
cosign verify-attestation --key cosign.pub --type "$predicate" "$ref" |
    jq -se --arg d "${CANDIDATE_DIGEST#sha256:}" --arg sha "$GITHUB_SHA" --arg base "$base" --arg version "$version" \
        --arg preview "$preview" --arg require "$require_preview" '
        flatten | any(.[]; (.payload | @base64d | fromjson) as $p |
            any($p.subject[]; .digest.sha256 == $d) and
            $p.predicate.sourceRevision == $sha and $p.predicate.baseDigest == $base and
            $p.predicate.version == $version and ($p.predicate.rpmInventorySha256 | test("^[a-f0-9]{64}$")) and
            ($preview == "" or $p.predicate.peripheryPreview == $preview) and
            ($require != "true" or $p.predicate.peripheryPreview == "included"))'

if [[ "$mode" == candidate ]]; then
    printf 'Signed Boat candidate %s\nVersion %s\nDigest %s\nPeriphery preview %s\n' \
        "$tag" "$version" "$ref" "$preview" | tee -a "$GITHUB_STEP_SUMMARY"
    exit
fi

# This path runs only by owner dispatch on main, after review of the Boat receipt.
test -n "$BOAT_EVIDENCE"
current=$(digest_at "$repo:stable")
if [[ "$current" != absent && "$current" != "$CANDIDATE_DIGEST" ]]; then
    previous=$(config_at "$repo@$current" | jq -er '.config.Labels["org.opencontainers.image.version"]')
    [[ "$previous" =~ ^45\.[0-9]{8}\.[1-9][0-9]*$ && "$previous" != "$version" ]]
    test "$(printf '%s\n%s\n' "$previous" "$version" | sort -V | tail -n 1)" = "$version"
fi

version_digest=$(digest_at "$repo:$version")
case "$version_digest" in
    absent) native_copy "docker://$repo:$version" ;;
    "$CANDIDATE_DIGEST") ;;
    *) echo "Version $version already identifies $version_digest" >&2; exit 1 ;;
esac
test "$(digest_at "$repo:$version")" = "$CANDIDATE_DIGEST"
test "$(digest_at "$repo:stable")" = "$current"
if [[ "$current" != "$CANDIDATE_DIGEST" ]]; then native_copy "docker://$repo:stable"; fi
test "$(digest_at "$repo:stable")" = "$CANDIDATE_DIGEST"
printf 'Kinoite stable %s\nDigest %s\nBoat evidence %s\nPeriphery preview required %s\n' \
    "$version" "$ref" "$BOAT_EVIDENCE" "$require_preview" | tee -a "$GITHUB_STEP_SUMMARY"
