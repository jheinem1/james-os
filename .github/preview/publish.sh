#!/usr/bin/env bash
set -euo pipefail

mode=${1:-publish}
case "$mode" in
    preflight) ;;
    publish)
        jq -e --arg digest "$CANDIDATE_DIGEST" \
            '.candidate == $digest and .kvm and .unsignedRejected and .signedAdmission and
             .passwordWaylandLogin and .rollback and .baselinePinned and .selinuxEnforcing' \
            "$WORK/qualification.json" >/dev/null
        test -n "$COSIGN_PRIVATE_KEY"
        ;;
    *) exit 2 ;;
esac
test "$PREVIEW_REPO" = ghcr.io/jheinem1/james-os-kinoite-preview-fcb06516
test "$PREVIEW_TAG" = "kinoite45-fcb06516-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"
umask 077
key=''
passphrase=''
cleanup() {
    if [[ -n "$key" ]]; then rm -f "$key"; fi
    if [[ -n "$passphrase" ]]; then rm -f "$passphrase"; fi
    rm -f "$OCI_AUTH"
    docker logout ghcr.io >/dev/null 2>&1 || true
}
trap cleanup EXIT
printf '%s' "$GH_TOKEN" | docker login ghcr.io --username "$GITHUB_ACTOR" --password-stdin
cp "$HOME/.docker/config.json" "$OCI_AUTH"

package="users/jheinem1/packages/container/${PREVIEW_REPO##*/}"
if gh api "$package" > "$WORK/package.json" 2>"$WORK/package-error"; then
    jq -e '.visibility == "private"' "$WORK/package.json" >/dev/null ||
        { echo 'The preview package is not private' >&2; exit 1; }
else
    grep -Fq 'HTTP 404' "$WORK/package-error" || { cat "$WORK/package-error" >&2; exit 1; }
fi

assert_new_tag() {
    local tag=$1
    if skopeo inspect --raw --authfile "$OCI_AUTH" "docker://$PREVIEW_REPO:$tag" \
        > /dev/null 2>"$WORK/tag-error"; then
        echo "Preview tag already exists: $tag" >&2
        exit 1
    fi
    grep -Eqi 'manifest unknown|name unknown' "$WORK/tag-error" ||
        { cat "$WORK/tag-error" >&2; exit 1; }
}

quarantine="candidate-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"
assert_new_tag "$quarantine"
assert_new_tag "$PREVIEW_TAG"
if [[ "$mode" == preflight ]]; then
    echo 'Preview package visibility and unused tags checked'
    exit
fi

key=$(mktemp "$WORK/release-key.XXXXXX")
passphrase=$(mktemp "$WORK/release-passphrase.XXXXXX")
printf '%s' "$COSIGN_PRIVATE_KEY" > "$key"
printf '\n' > "$passphrase"
printf 'docker:\n  "%s":\n    use-sigstore-attachments: true\n' "$PREVIEW_REPO" \
    > "$WORK/registries/ghcr.yaml"

ref="$PREVIEW_REPO@$CANDIDATE_DIGEST"
skopeo --registries.d "$WORK/registries" copy --preserve-digests \
    --src-tls-verify=false --dest-authfile "$OCI_AUTH" \
    --sign-by-sigstore-private-key "$key" --sign-passphrase-file "$passphrase" \
    --sign-identity "$ref" \
    "docker://$FIXTURE/jamesos/unsigned@$CANDIDATE_DIGEST" "docker://$PREVIEW_REPO:$quarantine"

gh api "$package" --jq .visibility | grep -qx private
run_url="$GITHUB_SERVER_URL/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID"
predicate_type=https://github.com/jheinem1/james-os/attestations/kinoite-preview-qualification/v1
rpm_digest=$(sha256sum "$WORK/rpms.tsv" | cut -d ' ' -f1)
jq -n --arg source "$SOURCE_SHA" --arg base "$BASE_DIGEST" --arg version "$IMAGE_VERSION" \
    --arg workflow "$GITHUB_SHA" --arg run "$run_url" --arg rpm "$rpm_digest" \
    --slurpfile checks "$WORK/qualification.json" \
    '{sourceRevision:$source, baseDigest:$base, version:$version, workflowRevision:$workflow,
      buildRun:$run, rpmInventorySha256:$rpm, qualification:$checks[0]}' > "$WORK/predicate.json"

cosign sign --yes --key env://COSIGN_PRIVATE_KEY "$ref"
cosign attest --yes --key env://COSIGN_PRIVATE_KEY --type "$predicate_type" --predicate "$WORK/predicate.json" "$ref"
cosign verify --key "$WORK/source/cosign.pub" "$ref" |
    jq -e --arg digest "$CANDIDATE_DIGEST" 'any(.[]; .critical.image["docker-manifest-digest"] == $digest)'
cosign verify-attestation --key "$WORK/source/cosign.pub" --type "$predicate_type" "$ref" |
    jq -es --arg digest "${CANDIDATE_DIGEST#sha256:}" --arg source "$SOURCE_SHA" --arg base "$BASE_DIGEST" \
        'flatten | any(.[]; (.payload | @base64d | fromjson) as $statement |
          any($statement.subject[]; .digest.sha256 == $digest) and
          $statement.predicate.sourceRevision == $source and $statement.predicate.baseDigest == $base and
          $statement.predicate.qualification.signedAdmission and
          $statement.predicate.qualification.passwordWaylandLogin and $statement.predicate.qualification.rollback)'

# Verify the registry's native containers/image signature as well as Cosign.
# A default-reject policy is used only for this CI copy.
jq -n --arg repo "$PREVIEW_REPO" --arg key "$WORK/source/cosign.pub" \
    '{default:[{type:"reject"}],transports:{docker:{($repo):[
       {type:"sigstoreSigned",keyPath:$key,signedIdentity:{type:"matchRepository"}}]}}}' \
    > "$WORK/native-policy.json"
skopeo --registries.d "$WORK/registries" --policy "$WORK/native-policy.json" copy \
    --preserve-digests --remove-signatures --src-authfile "$OCI_AUTH" --dest-tls-verify=false \
    "docker://$ref" "docker://$FIXTURE/jamesos/release-verified:candidate"

assert_new_tag "$PREVIEW_TAG"
skopeo --registries.d "$WORK/registries" --policy "$WORK/native-policy.json" copy \
    --preserve-digests --remove-signatures --authfile "$OCI_AUTH" \
    "docker://$ref" "docker://$PREVIEW_REPO:$PREVIEW_TAG"
tag_digest=sha256:$(skopeo inspect --authfile "$OCI_AUTH" --raw "docker://$PREVIEW_REPO:$PREVIEW_TAG" | sha256sum | cut -d ' ' -f1)
test "$tag_digest" = "$CANDIDATE_DIGEST"
printf 'Signed private preview\n\n- Tag `%s:%s`\n- Digest `%s`\n- Reviewed source `%s`\n' \
    "$PREVIEW_REPO" "$PREVIEW_TAG" "$ref" "$SOURCE_SHA" >> "$GITHUB_STEP_SUMMARY"
printf 'Verified %s:%s at %s\n' "$PREVIEW_REPO" "$PREVIEW_TAG" "$CANDIDATE_DIGEST"
