#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
APPDIR="$ROOT_DIR/AppDir"
OUTPUT_DIR="$ROOT_DIR/dist"
CACHE_DIR="${XDG_CACHE_HOME:-$HOME/.cache}/dinstall/appimage-tools"
OUTPUT="$OUTPUT_DIR/dinstall-x86_64.AppImage"

if [[ "$(uname -m)" != "x86_64" ]]; then
    echo "AppImage build currently supports x86_64 hosts only." >&2
    exit 1
fi

for command in curl readlink ldd; do
    if ! command -v "$command" >/dev/null 2>&1; then
        echo "Missing build dependency: $command" >&2
        exit 1
    fi
done

PYTHON_BIN="${PYTHON_BIN:-/usr/bin/python3}"
if [[ ! -x "$PYTHON_BIN" ]]; then
    echo "Missing system Python interpreter: $PYTHON_BIN" >&2
    exit 1
fi
PYTHON_BIN="$(readlink -f "$PYTHON_BIN")"
PYTHON_VERSION="$("$PYTHON_BIN" -c 'import sys; print("{}.{}".format(*sys.version_info[:2]))')"
if ! "$PYTHON_BIN" -c 'import sys; raise SystemExit(sys.version_info < (3, 9))'; then
    echo "Python 3.9 or newer is required to build the AppImage." >&2
    exit 1
fi
STDLIB="$("$PYTHON_BIN" -c 'import sysconfig; print(sysconfig.get_path("stdlib"))')"
GI_PATH="$("$PYTHON_BIN" -c 'import gi; gi.require_version("Gtk", "3.0"); print(gi.__file__)')" || {
    echo "PyGObject is required. Install python3-gi and gir1.2-gtk-3.0 first." >&2
    exit 1
}

mkdir -p "$CACHE_DIR" "$OUTPUT_DIR"
download_tool() {
    local url="$1"
    local target="$2"
    if [[ ! -x "$target" ]]; then
        curl --fail --location --show-error "$url" --output "$target.tmp"
        chmod 755 "$target.tmp"
        mv "$target.tmp" "$target"
    fi
}

download_tool \
    "https://github.com/linuxdeploy/linuxdeploy/releases/download/continuous/linuxdeploy-x86_64.AppImage" \
    "$CACHE_DIR/linuxdeploy-x86_64.AppImage"
download_tool \
    "https://github.com/AppImage/AppImageKit/releases/download/continuous/appimagetool-x86_64.AppImage" \
    "$CACHE_DIR/appimagetool-x86_64.AppImage"

rm -rf "$APPDIR"
mkdir -p \
    "$APPDIR/usr/bin" \
    "$APPDIR/usr/lib/dinstall" \
    "$APPDIR/usr/lib/python$PYTHON_VERSION" \
    "$APPDIR/usr/lib/python3/dist-packages" \
    "$APPDIR/usr/share/applications" \
    "$APPDIR/usr/share/icons/hicolor/scalable/apps"

install -m 755 "$PYTHON_BIN" "$APPDIR/usr/bin/python3"
cp -a "$STDLIB/." "$APPDIR/usr/lib/python$PYTHON_VERSION/"
GI_DIR="$(dirname "$GI_PATH")"
cp -a "$GI_DIR" "$APPDIR/usr/lib/python3/dist-packages/gi"

copy_python_runtime_library() {
    local source="$1"
    local resolved real_name source_name
    resolved="$(readlink -f "$source")"
    real_name="$(basename "$resolved")"
    source_name="$(basename "$source")"
    install -m 755 "$resolved" "$APPDIR/usr/lib/$real_name"
    if [[ "$source_name" != "$real_name" ]]; then
        ln -sfn "$real_name" "$APPDIR/usr/lib/$source_name"
    fi
}

while IFS= read -r library; do
    [[ -n "$library" && -e "$library" ]] || continue
    library_name="$(basename "$library")"
    case "$library_name" in
        libc.so*|libm.so*|libdl.so*|libpthread.so*|libstdc++.so*|libgcc_s.so*|\
        libglib-2.0.so*|libgtk-3.so*|libgdk-3.so*|libgio-2.0.so*|libgobject-2.0.so*)
            continue
            ;;
        libexpat.so.1*|libffi.so*|libz.so*|libssl.so*|libcrypto.so*|libpython3*.so*)
            copy_python_runtime_library "$library"
            ;;
    esac
done < <(
    for object in "$PYTHON_BIN" "$STDLIB"/lib-dynload/*.so; do
        [[ -f "$object" ]] || continue
        ldd "$object" 2>/dev/null | awk '/=> \// { print $3 } /^[[:space:]]*\// { print $1 }'
    done | sort -u
)

install -m 755 "$ROOT_DIR/dinstall.py" "$APPDIR/usr/lib/dinstall/dinstall.py"
install -m 644 \
    "$ROOT_DIR/detect.py" \
    "$ROOT_DIR/package_manager.py" \
    "$ROOT_DIR/gui.py" \
    "$ROOT_DIR/setup_wizard.py" \
    "$ROOT_DIR/system_integration.py" \
    "$ROOT_DIR/bundles.json" \
    "$ROOT_DIR/catalog.json" \
    "$APPDIR/usr/lib/dinstall/"
install -m 644 "$ROOT_DIR/packaging/dinstall.svg" \
    "$APPDIR/usr/share/icons/hicolor/scalable/apps/dinstall.svg"
cat > "$APPDIR/usr/share/applications/dinstall.desktop" <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=dinstall
GenericName=Package Installer
Comment=Install Linux packages and DevLabOS software bundles
Exec=AppRun
TryExec=AppRun
Icon=dinstall
Terminal=false
Categories=System;PackageManager;
StartupNotify=true
DESKTOP
cat > "$APPDIR/AppRun" <<'APPRUN'
#!/bin/sh
set -eu
APPDIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
export PATH="$APPDIR/usr/bin:$PATH"
export DISPLAY WAYLAND_DISPLAY XAUTHORITY APPIMAGE
export PYTHONHOME="$APPDIR/usr"
export PYTHONPATH="$APPDIR/usr/lib/python3/dist-packages:$APPDIR/usr/lib/dinstall"
export GI_TYPELIB_PATH="$APPDIR/usr/lib/girepository-1.0:$APPDIR/usr/lib/x86_64-linux-gnu/girepository-1.0"
export LD_LIBRARY_PATH="$APPDIR/usr/lib:$APPDIR/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export GSETTINGS_SCHEMA_DIR="$APPDIR/usr/share/glib-2.0/schemas"
export XDG_DATA_DIRS="$APPDIR/usr/share${XDG_DATA_DIRS:+:$XDG_DATA_DIRS}:/usr/local/share:/usr/share"
if [ "$#" -eq 0 ] && { [ -n "${DISPLAY:-}" ] || [ -n "${WAYLAND_DISPLAY:-}" ]; }; then
    exec "$APPDIR/usr/bin/python3" "$APPDIR/usr/lib/dinstall/dinstall.py" --gui
fi
exec "$APPDIR/usr/bin/python3" "$APPDIR/usr/lib/dinstall/dinstall.py" "$@"
APPRUN
chmod 755 "$APPDIR/AppRun"

export PATH="$CACHE_DIR:$PATH"
export APPIMAGE_EXTRACT_AND_RUN=1
"$CACHE_DIR/linuxdeploy-x86_64.AppImage" \
    --appdir "$APPDIR" \
    --executable "$APPDIR/usr/bin/python3" \
    --desktop-file "$APPDIR/usr/share/applications/dinstall.desktop" \
    --icon-file "$APPDIR/usr/share/icons/hicolor/scalable/apps/dinstall.svg"

"$CACHE_DIR/appimagetool-x86_64.AppImage" "$APPDIR" "$OUTPUT"
chmod 755 "$OUTPUT"
(cd "$OUTPUT_DIR" && sha256sum "$(basename "$OUTPUT")" > "$(basename "$OUTPUT").sha256")
echo "Built $OUTPUT"
cat "$OUTPUT.sha256"
