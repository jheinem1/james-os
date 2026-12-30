#!/usr/bin/env bash
# In the disposable builder, unpack just the two signed binding packages. No
# rpm transaction, global environment changes, or Qt/KWin library replacements.
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
build=$(/usr/bin/python3 "$here/../../runtime_target.py")
rpms=$(realpath "${1:-/opt/periphery}")
test -f "$build/plugin.sha256"
if [[ -e "$build/bindings" ]]; then
    echo "Refusing to overwrite $build/bindings. Use a fresh build directory." >&2
    exit 1
fi
(cd "$rpms" && sha256sum -c "$here/bindings.sha256")
stage=$(mktemp -d "$build/bindings.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT
while read -r digest name; do
    result=$(LC_ALL=C rpm -K "$rpms/$name")
    printf '%s\n' "$result"
    [[ "$result" == *": digests signatures OK" ]]
    (cd "$stage" && rpm2cpio "$rpms/$name" | cpio -id --quiet --no-absolute-filenames \
        './usr/lib/python3.15/site-packages/*' './usr/lib64/lib*.so.*' './usr/share/licenses/*')
done < "$here/bindings.sha256"
PYTHONPATH="$stage/usr/lib/python3.15/site-packages" LD_LIBRARY_PATH="$stage/usr/lib64" \
    /usr/bin/python3 -sPB -c 'import PySide6.QtDBus, PySide6.QtMultimediaWidgets, PySide6.QtWidgets'
mv -T -- "$stage" "$build/bindings"
