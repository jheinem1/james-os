#!/usr/bin/env bash
set -euo pipefail

test "$PREVIEW_REPO" = ghcr.io/jheinem1/james-os-kinoite-preview-fcb06516
test "$QUALIFICATION_RUN" = 48142044952
test "$QUALIFICATION_ATTEMPT" = 1
test -n "$COSIGN_PRIVATE_KEY"
git merge-base --is-ancestor "$QUALIFICATION_SHA" HEAD

umask 077
work=$(mktemp -d "$RUNNER_TEMP/kinoite-promotion.XXXXXX")
export DOCKER_CONFIG="$work/docker"
trap 'rm -rf -- "$work"' EXIT
mkdir -p "$DOCKER_CONFIG" "$work/registries" "$work/native-verified"
git show "$SOURCE_SHA:cosign.pub" > "$work/cosign.pub"

gh run view "$QUALIFICATION_RUN" --json headSha,headBranch,event,status,attempt,jobs |
    jq -e --arg sha "$QUALIFICATION_SHA" --argjson attempt "$QUALIFICATION_ATTEMPT" --argjson job "$QUALIFICATION_JOB" '
        .headSha == $sha and .headBranch == "preview/kinoite45-fcb06516" and .event == "push" and
        .status == "completed" and .attempt == $attempt and any(.jobs[];
          .databaseId == $job and
          any(.steps[]; .name == "Export the candidate digest and check dependencies" and .conclusion == "success") and
          any(.steps[]; .name == "Qualify signed Bazzite to exact Kinoite and rollback" and .conclusion == "success"))'
gh run view "$QUALIFICATION_RUN" --job "$QUALIFICATION_JOB" --log > "$work/qualification.log"
awk -F '\t' '$2 == "Qualify signed Bazzite to exact Kinoite and rollback" {
    body=$3; sub(/^[^ ]+ /, "", body);
    if (body == "{") reading=1;
    if (reading) print body;
    if (body == "}") reading=0;
}' "$work/qualification.log" | jq -se --arg digest "$CANDIDATE_DIGEST" '
    select(length == 1) | .[0] |
    select(.candidate == $digest and .kvm and .unsignedRejected and .signedAdmission and
           .passwordWaylandLogin and .rollback and .baselinePinned and .selinuxEnforcing)' > "$work/qualification.json"
rpm_digest=$(awk -F '\t' '$2 == "Export the candidate digest and check dependencies" {
    body=$3; sub(/^[^ ]+ /, "", body);
    if (body ~ /^[a-f0-9]+ +\/.*\/rpms\.tsv$/) {split(body, fields, " "); print fields[1]}
}' "$work/qualification.log")
[[ "$rpm_digest" =~ ^[a-f0-9]{64}$ ]]

printf '%s' "$GH_TOKEN" | docker login ghcr.io --username "$GITHUB_ACTOR" --password-stdin
auth="$DOCKER_CONFIG/config.json"
package="users/jheinem1/packages/container/${PREVIEW_REPO##*/}"
gh api "$package" --jq .visibility | grep -qx public

quarantine="$PREVIEW_REPO:candidate-${QUALIFICATION_RUN}-${QUALIFICATION_ATTEMPT}"
preview="$PREVIEW_REPO:kinoite45-fcb06516-${QUALIFICATION_RUN}-${QUALIFICATION_ATTEMPT}"
ref="$PREVIEW_REPO@$CANDIDATE_DIGEST"
manifest_digest() {
    skopeo inspect --authfile "$auth" --raw "docker://$1" | sha256sum | cut -d ' ' -f1
}
assert_new_tag() {
    if skopeo inspect --authfile "$auth" --raw "docker://$preview" > /dev/null 2>"$work/tag-error"; then
        echo "Preview tag already exists: $preview" >&2
        exit 1
    fi
    grep -Eqi 'manifest unknown|name unknown' "$work/tag-error" || { cat "$work/tag-error" >&2; exit 1; }
}
assert_new_tag
test "sha256:$(manifest_digest "$quarantine")" = "$CANDIDATE_DIGEST"
skopeo inspect --authfile "$auth" --config "docker://$ref" |
    jq -e --arg source "$SOURCE_SHA" --arg version "$IMAGE_VERSION" '
       .architecture == "amd64" and .os == "linux" and
       .config.Labels["org.opencontainers.image.revision"] == $source and
       .config.Labels["org.opencontainers.image.version"] == $version'

printf 'docker:\n  "%s":\n    use-sigstore-attachments: true\n' "$PREVIEW_REPO" > "$work/registries/ghcr.yaml"
jq -n --arg repo "$PREVIEW_REPO" --arg key "$work/cosign.pub" '
    {default:[{type:"reject"}],transports:{docker:{($repo):[
      {type:"sigstoreSigned",keyPath:$key,signedIdentity:{type:"matchRepository"}}]}}}' > "$work/native-policy.json"
signed_copy=(skopeo --registries.d "$work/registries" --policy "$work/native-policy.json" copy
             --preserve-digests --remove-signatures --authfile "$auth")
"${signed_copy[@]}" "docker://$ref" "dir:$work/native-verified"
test "sha256:$(sha256sum "$work/native-verified/manifest.json" | cut -d ' ' -f1)" = "$CANDIDATE_DIGEST"

build_run="$GITHUB_SERVER_URL/$GITHUB_REPOSITORY/actions/runs/$QUALIFICATION_RUN"
predicate_type=https://github.com/jheinem1/james-os/attestations/kinoite-preview-qualification/v1
jq -n --arg source "$SOURCE_SHA" --arg base "$BASE_DIGEST" --arg version "$IMAGE_VERSION" \
    --arg workflow "$QUALIFICATION_SHA" --arg promotion "$GITHUB_SHA" --arg run "$build_run" \
    --arg rpm "$rpm_digest" --slurpfile checks "$work/qualification.json" '
    {sourceRevision:$source, baseDigest:$base, version:$version, workflowRevision:$workflow,
     promotionRevision:$promotion, buildRun:$run, rpmInventorySha256:$rpm, qualification:$checks[0]}' > "$work/predicate.json"
cosign sign --yes --key env://COSIGN_PRIVATE_KEY "$ref"
cosign attest --yes --key env://COSIGN_PRIVATE_KEY --type "$predicate_type" --predicate "$work/predicate.json" "$ref"
cosign verify --key "$work/cosign.pub" "$ref" |
    jq -e --arg digest "$CANDIDATE_DIGEST" 'any(.[]; .critical.image["docker-manifest-digest"] == $digest)'
cosign verify-attestation --key "$work/cosign.pub" --type "$predicate_type" "$ref" |
    jq -es --arg digest "${CANDIDATE_DIGEST#sha256:}" --slurpfile expected "$work/predicate.json" '
        flatten | any(.[]; (.payload | @base64d | fromjson) as $statement |
          any($statement.subject[]; .digest.sha256 == $digest) and $statement.predicate == $expected[0])'

assert_new_tag
"${signed_copy[@]}" "docker://$ref" "docker://$preview"
test "sha256:$(manifest_digest "$preview")" = "$CANDIDATE_DIGEST"
printf 'Verified signed Kinoite preview\n\n- Tag `%s`\n- Digest `%s`\n- Qualification %s\n' \
    "$preview" "$ref" "$build_run" >> "$GITHUB_STEP_SUMMARY"
printf 'Verified %s at %s\n' "$preview" "$ref"
