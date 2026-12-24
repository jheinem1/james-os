#!/usr/bin/bash
# Temporary package signature for the builder's RPM transaction. The trust
# boundary is the reviewed build context and, after publication, the signed
# image. Never install this disposable key into a machine's RPM database.
set -euo pipefail
cd "${1:?usage: sign-build.sh RPM_OUTPUT}"
export GNUPGHOME
GNUPGHOME=$(mktemp -d)
trap 'gpgconf --kill gpg-agent || true; rm -rf -- "$GNUPGHOME"' EXIT
sha256sum -c SHA256SUMS
gpg --batch --passphrase '' --quick-generate-key 'JamesOS disposable fprintd build' rsa3072 sign 0
key=$(gpg --batch --with-colons --list-keys | awk -F: '$1=="fpr" {print $10; exit}')
test -n "$key"
gpg --batch --armor --export "$key" > build.asc
rpmsign --define "_openpgp_sign_id $key" --addsign fprintd-*.jamesos.*.x86_64.rpm
sha256sum *.rpm build.asc > SHA256SUMS
