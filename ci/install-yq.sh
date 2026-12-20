#!/usr/bin/env bash
# Installs the pinned yq into $1 after verifying its SHA-256. Fixed values only (I4).
set -euo pipefail
dest="$1"; mkdir -p "$dest"
YQ_VERSION=v4.55.1
YQ_SHA256=6e92be74575f4a03255b0aff9f7fcba37071a26c955387d4f62ca21ed4e190e9
curl -fsSLo "$dest/yq" "https://github.com/mikefarah/yq/releases/download/${YQ_VERSION}/yq_linux_amd64"
echo "${YQ_SHA256}  $dest/yq" | sha256sum -c --quiet -
chmod +x "$dest/yq"
"$dest/yq" --version
