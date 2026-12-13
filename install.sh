#!/usr/bin/env bash
set -euo pipefail

REPOSITORY="DevLabStudy/dinstall"
TEMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TEMP_DIR"' EXIT

download_file() {
    local url="$1"
    local output="$2"
    if command -v curl >/dev/null 2>&1; then
        curl --fail --location --show-error "$url" --output "$output"
    elif command -v wget >/dev/null 2>&1; then
        wget --quiet "$url" --output-document="$output"
    else
        echo "Install curl or wget first." >&2
        exit 1
    fi
}

if command -v dpkg >/dev/null 2>&1 && command -v apt-get >/dev/null 2>&1; then
    PACKAGE="$TEMP_DIR/dinstall_amd64.deb"
    URL="https://github.com/$REPOSITORY/releases/latest/download/dinstall_amd64.deb"
    echo "Downloading the latest Debian package..."
    download_file "$URL" "$PACKAGE"
    if [[ "$(id -u)" -eq 0 ]]; then
        apt-get install -y "$PACKAGE"
    elif command -v sudo >/dev/null 2>&1; then
        sudo apt-get install -y "$PACKAGE"
    elif command -v pkexec >/dev/null 2>&1; then
        pkexec apt-get install -y "$PACKAGE"
    else
        echo "Install requires root, sudo, or pkexec." >&2
        exit 1
    fi
    exit 0
fi

if ! command -v python3 >/dev/null 2>&1; then
    echo "Python 3 is required. Install Python 3.9 or newer, then rerun this script." >&2
    exit 1
fi

PYTHON_VERSION="$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
if ! python3 -c 'import sys; raise SystemExit(sys.version_info < (3, 9))'; then
    echo "Python 3.9 or newer is required (found $PYTHON_VERSION)." >&2
    exit 1
fi

ARCHIVE="$TEMP_DIR/dinstall.tar.gz"
download_file "https://github.com/$REPOSITORY/archive/refs/heads/main.tar.gz" "$ARCHIVE"
tar -xzf "$ARCHIVE" -C "$TEMP_DIR"
SOURCE_DIR="$TEMP_DIR/dinstall-main"
LIB_DIR="$HOME/.local/lib/dinstall"
BIN_DIR="$HOME/.local/bin"
mkdir -p "$LIB_DIR" "$BIN_DIR"
install -m 644 "$SOURCE_DIR/dinstall.py" "$SOURCE_DIR/detect.py" \
    "$SOURCE_DIR/package_manager.py" "$SOURCE_DIR/bundles.json" \
    "$SOURCE_DIR/catalog.json" "$SOURCE_DIR/gui.py" \
    "$SOURCE_DIR/setup_wizard.py" "$SOURCE_DIR/system_integration.py" "$LIB_DIR/"
cat > "$BIN_DIR/dinstall" <<'WRAPPER'
#!/bin/sh
exec python3 "$HOME/.local/lib/dinstall/dinstall.py" "$@"
WRAPPER
chmod 755 "$BIN_DIR/dinstall"
echo "Installed dinstall in $LIB_DIR."
echo "Ensure $BIN_DIR is in PATH, then run: dinstall"
