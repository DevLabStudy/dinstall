#!/usr/bin/env bash
set -euo pipefail

REPOSITORY="DevLabStudy/dinstall"
TEMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TEMP_DIR"' EXIT
chmod 755 "$TEMP_DIR"

ARCH="$(uname -m)"
case "$ARCH" in
    x86_64|amd64) ;;
    *)
        echo "Unsupported architecture: $ARCH (dinstall AppImage and Debian package require x86_64/amd64)." >&2
        exit 1
        ;;
esac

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
    chmod 644 "$PACKAGE"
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
else
    APPIMAGE="$TEMP_DIR/dinstall-x86_64.AppImage"
    URL="https://github.com/$REPOSITORY/releases/latest/download/dinstall-x86_64.AppImage"
    echo "Downloading the latest portable AppImage..."
    download_file "$URL" "$APPIMAGE"
    APPIMAGE_HOME="${XDG_DATA_HOME:-$HOME/.local/share}/dinstall"
    BIN_DIR="$HOME/.local/bin"
    mkdir -p "$APPIMAGE_HOME" "$BIN_DIR"
    install -m 755 "$APPIMAGE" "$APPIMAGE_HOME/dinstall-x86_64.AppImage"
    cat > "$BIN_DIR/dinstall" <<'WRAPPER'
#!/bin/sh
APPIMAGE="${XDG_DATA_HOME:-$HOME/.local/share}/dinstall/dinstall-x86_64.AppImage"
exec "$APPIMAGE" "$@"
WRAPPER
    chmod 755 "$BIN_DIR/dinstall"
    export PATH="$BIN_DIR:$PATH"
fi

if ! command -v dinstall >/dev/null 2>&1; then
    echo "Installation finished, but dinstall is not available in PATH." >&2
    exit 1
fi
if ! dinstall --version; then
    echo "dinstall is installed but its version check failed." >&2
    exit 1
fi
