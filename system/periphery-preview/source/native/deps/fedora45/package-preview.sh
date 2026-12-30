#!/usr/bin/env bash
# Run after building and staging, in the same disposable Fedora 45 container.
set -euo pipefail
export LC_ALL=C
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.."
build=$(cd native && /usr/bin/python3 -B -c 'from runtime_target import BUILD, check_plugin; check_plugin(); print(BUILD.name)')
name="periphery-preview-${build#build-}"
dest="native/$build/$name.tar.gz"
if [[ -e "$dest" ]]; then
    echo "Refusing to replace $dest" >&2
    exit 1
fi
temp=$(mktemp -d "native/$build/package.XXXXXXXX")
trap 'rm -rf -- "$temp"' EXIT
bundle="$temp/$name"
mkdir "$bundle"

# Include the effect source, launcher and the probes used to exercise it.
# Omit old artifacts, CMake state, caches, system tool symlinks and unused Qt modules.
cp --parents src/demo_client.py native/{run-preview.sh,preview.py,runtime_target.py,private_bus_guard.py} \
   native/{CMakeLists.txt,build.sh,src/*} native/deps/fedora45/{*.sha256,Containerfile,*.sh} \
   native/tests/{*.cpp,background.py,demo_media_player.py,driver.py,paths.py,virtual_outputs.py} \
   native/tests/{test_preview.py,gamescope_e2e.py,multi_output_e2e.py,fullscreen_e2e.py,test_runtime_target.py} \
   "native/$build"/{plugin.json,plugin.sha256,plugins/kwin/effects/plugins/periphery_native.so} "$bundle"
prefix="native/$build/bindings/usr"
site="$prefix/lib/python3.15/site-packages"
cp -L --parents "$prefix"/lib64/lib{pyside6,shiboken6}.cpython-315-x86_64-linux-gnu.so.6.11 \
   "$prefix"/share/licenses/python3-{pyside6,shiboken6}/* \
   "$site"/shiboken6/{*.py,Shiboken.*.so} "$site"/PySide6/{*.py,support/*.py} \
   "$site"/PySide6/Qt{Core,DBus,Gui,Multimedia,MultimediaWidgets,Network,Widgets}.*.so "$bundle"
cat > "$bundle/README.md" <<'EOF'
# Periphery private preview for JamesOS KWin 6.8.4-1.fc45

Verify with `sha256sum -c SHA256SUMS` in this directory.
The launcher is `./native/run-preview.sh` in an isolated Wayland session.
Close its preview window to stop its applications and remove the temporary session.
Do not install the module, set a global plugin path, replace KWin or enable it
on the physical desktop. The launcher uses its own bus, home and runtime.
The binding files come from the Fedora RPMs in `native/deps/fedora45/bindings.sha256`.
Their licenses are under the versioned build's `bindings/usr/share/licenses/`.
See the source checkout's `native/QUALIFICATION-6.8.4.md` for scope and limitations.
EOF
(cd "$bundle" && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS)
tar -C "$temp" --sort=name --format=gnu --mtime=@0 --owner=0 --group=0 --numeric-owner \
    --mode='u+rwX,go+rX,go-w' -cf - "$name" | gzip -n > "$temp/preview.tar.gz"
ln "$temp/preview.tar.gz" "$dest"
sha256sum "$dest"
