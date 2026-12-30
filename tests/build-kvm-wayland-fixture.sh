#!/usr/bin/env bash
set -euo pipefail

output="${1:?fixture executable path required}"
here="$(cd "$(dirname "$0")" && pwd)"
protocol_dir=/usr/share/plasma-wayland-protocols
work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT
for pair in kde-output-device-v2:device kde-output-management-v2:management dpms:dpms; do
    protocol="${pair%:*}"
    name="${pair#*:}"
    wayland-scanner server-header "$protocol_dir/$protocol.xml" "$work/$name-server.h"
    wayland-scanner private-code "$protocol_dir/$protocol.xml" "$work/$name.c"
done
cc -O2 -Wall -Wextra -Werror -I "$work" "$here/kvm-wayland-fixture.c" "$work/"*.c \
    $(pkg-config --cflags --libs wayland-server) -o "$output"
