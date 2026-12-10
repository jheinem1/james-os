#!/usr/bin/env bash
set -euo pipefail

source_list=$(mktemp)
trap 'rm -f "$source_list"' EXIT
cat > "$source_list" <<'APT'
deb [signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg] https://archive.ubuntu.com/ubuntu noble main universe
deb [signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg] https://archive.ubuntu.com/ubuntu noble-updates main universe
deb [signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg] https://security.ubuntu.com/ubuntu noble-security main universe
APT
options=(-o "Dir::Etc::sourcelist=$source_list" -o Dir::Etc::sourceparts=- -o Acquire::https::Timeout=25 -o Acquire::Retries=1)
sudo timeout 120 apt-get "${options[@]}" update
sudo timeout 180 apt-get "${options[@]}" install -y --no-install-recommends skopeo
