#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
PACKAGE_DIR="$ROOT_DIR/packaging/debian"
BUILD_DIR="$(mktemp -d)"
trap 'rm -rf "$BUILD_DIR"' EXIT

VERSION="$(sed -n '1s/^dinstall (\([^)]*\)).*/\1/p' "$PACKAGE_DIR/changelog")"
if [[ -z "$VERSION" ]]; then
    echo "Could not read package version from debian/changelog" >&2
    exit 1
fi

STAGE="$BUILD_DIR/dinstall"
mkdir -p "$STAGE/DEBIAN" "$STAGE/usr/lib/dinstall" "$STAGE/usr/bin"
sed "s/^Version: .*/Version: $VERSION/" "$PACKAGE_DIR/control" > "$STAGE/DEBIAN/control"
install -m 755 "$ROOT_DIR/dinstall.py" "$STAGE/usr/lib/dinstall/dinstall.py"
install -m 644 "$ROOT_DIR/detect.py" "$ROOT_DIR/package_manager.py" "$ROOT_DIR/bundles.json" "$STAGE/usr/lib/dinstall/"
install -m 755 "$ROOT_DIR/packaging/dinstall-wrapper" "$STAGE/usr/bin/dinstall"

OUTPUT_DIR="$ROOT_DIR/dist"
mkdir -p "$OUTPUT_DIR"
dpkg-deb --build --root-owner-group "$STAGE" "$OUTPUT_DIR/dinstall_${VERSION%-*}_all.deb"
cp "$OUTPUT_DIR/dinstall_${VERSION%-*}_all.deb" "$OUTPUT_DIR/dinstall_latest_all.deb"
echo "Built $OUTPUT_DIR/dinstall_${VERSION%-*}_all.deb"
