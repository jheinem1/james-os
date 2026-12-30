#!/usr/bin/env bash
# Run in the pinned Fedora 45 build environment. Never install into KWin.
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
build=$(/usr/bin/python3 "$here/runtime_target.py")
plugin="$build/plugins/kwin/effects/plugins/periphery_native.so"
# Keep the earlier fc44 build and its staged sysroot completely separate.
cmake -S "$here" -B "$build" -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo \
  -DCMAKE_CXX_FLAGS="-ffile-prefix-map=$here=/usr/src/periphery/native"
cmake --build "$build" --parallel 2
ldd -r "$plugin" > "$build/plugin-link-check.txt" 2>&1
if grep -E 'not found|undefined symbol' "$build/plugin-link-check.txt" >&2; then
    exit 1
fi
qtplugininfo-qt6 --full-json "$plugin" > "$build/plugin.json"
/usr/bin/python3 - "$build/plugin.json" <<'PY'
import json
import sys
from pathlib import Path
metadata = json.loads(Path(sys.argv[1]).read_text())
plugin = metadata["MetaData"]["KPlugin"]
if (metadata["IID"] != "org.kde.kwin.EffectPluginFactory6.8.4"
        or plugin["Id"] != "periphery_native" or plugin["EnabledByDefault"] is not False
        or metadata["MetaData"]["org.kde.kwin.effect"]["enabledByDefault"] is not False):
    raise SystemExit("Unexpected KWin effect interface, identity, or default enablement")
PY
sha256sum "$plugin" | cut -d' ' -f1 > "$build/plugin.sha256"
printf '\nBuilt %s\n' "$plugin"
cat "$build/plugin.sha256"
