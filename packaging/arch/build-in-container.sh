#!/usr/bin/env bash
# Build the Arch package from the current checkout inside an Arch container.
#
# Used by CI (runs inside archlinux:base-devel as root) and locally:
#   docker run --rm -v "$PWD:/src" -w /src archlinux:base-devel \
#     packaging/arch/build-in-container.sh
#
# The package version comes from pyproject.toml. The finished
# *.pkg.tar.zst is copied to ./dist-arch/.
set -euo pipefail

SRC="$(pwd)"
VERSION="$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml | head -1)"
if [[ -z "$VERSION" ]]; then
  echo "Could not read version from pyproject.toml" >&2
  exit 1
fi
echo "Building waybar-toolkit $VERSION"

pacman -Syu --noconfirm --needed git python python-gobject gtk4 \
  python-build python-installer python-setuptools python-wheel python-pytest

# makepkg refuses to run as root
id builder &>/dev/null || useradd -m builder
BUILD_DIR="$(mktemp -d)"
cp packaging/arch/PKGBUILD "$BUILD_DIR/"
sed -i "s/^pkgver=.*/pkgver=$VERSION/" "$BUILD_DIR/PKGBUILD"

# Local source tarball named like the PKGBUILD's download, so makepkg uses it
git config --global --add safe.directory "$SRC"
git -C "$SRC" archive --format=tar.gz --prefix="waybar-toolkit-$VERSION/" \
  -o "$BUILD_DIR/waybar-toolkit-$VERSION.tar.gz" HEAD

chown -R builder "$BUILD_DIR"
su builder -c "cd '$BUILD_DIR' && makepkg --noconfirm --cleanbuild"

mkdir -p "$SRC/dist-arch"
cp "$BUILD_DIR"/*.pkg.tar.zst "$SRC/dist-arch/"
# Let the (non-root) host user own the output when run locally
chown -R --reference="$SRC" "$SRC/dist-arch"
ls -l "$SRC/dist-arch"
