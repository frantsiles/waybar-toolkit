#!/usr/bin/env bash
# Download the Arch package from a GitHub Release and install it with pacman.
#
#   scripts/install-release.sh            # latest release
#   scripts/install-release.sh v0.4.0     # a specific tag
set -euo pipefail

REPO="frantsiles/waybar-toolkit"
TAG="${1:-}"

if ! command -v pacman &>/dev/null; then
  echo "This installer is for Arch Linux (pacman not found)." >&2
  exit 1
fi

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

if command -v gh &>/dev/null; then
  echo "Downloading ${TAG:-latest release} with gh..."
  gh release download ${TAG:+"$TAG"} --repo "$REPO" \
    --pattern '*.pkg.tar.zst' --dir "$WORK"
else
  api="https://api.github.com/repos/$REPO/releases/${TAG:+tags/$TAG}"
  [[ -z "$TAG" ]] && api="${api}latest"
  echo "Downloading ${TAG:-latest release} from $api ..."
  url="$(curl -fsSL "$api" | python3 -c '
import json, sys
assets = json.load(sys.stdin).get("assets", [])
urls = [a["browser_download_url"] for a in assets
        if a["name"].endswith(".pkg.tar.zst")]
print(urls[0] if urls else "")
')"
  if [[ -z "$url" ]]; then
    echo "No .pkg.tar.zst asset found in that release." >&2
    exit 1
  fi
  curl -fL --output-dir "$WORK" -O "$url"
fi

pkg=("$WORK"/*.pkg.tar.zst)
echo "Installing ${pkg[0]##*/} (pacman will ask for your password)..."
sudo pacman -U "${pkg[0]}"
