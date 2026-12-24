#!/usr/bin/env bash
set -euo pipefail

output="${1:?output directory required}"
source_dir="$(cd "$(dirname "$0")" && pwd)"
protocol_dir=/usr/share/plasma-wayland-protocols
work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT
mkdir -p "$output"

for protocol in kde-output-device-v2 kde-output-management-v2 dpms; do
    wayland-scanner client-header "$protocol_dir/$protocol.xml" "$work/$protocol.h"
    wayland-scanner private-code "$protocol_dir/$protocol.xml" "$work/$protocol.c"
    cc -O2 -c "$work/$protocol.c" -o "$work/$protocol.o"
done
# The pinned Qt headers predate some of the current GCC diagnostics.
read -r -a qt_includes <<< "$(pkg-config --cflags-only-I Qt6Core)"
qt_system_includes=()
for include in "${qt_includes[@]}"; do
    qt_system_includes+=(-isystem "${include#-I}")
done
c++ -std=c++20 -O2 -Wall -Wextra -Werror -I "$work" "${qt_system_includes[@]}" \
    $(pkg-config --cflags-only-other Qt6Core) $(pkg-config --cflags wayland-client) \
    "$source_dir/transaction.cpp" "$work/"*.o \
    $(pkg-config --libs Qt6Core wayland-client) -o "$output/james-os-kvm-wayland"
