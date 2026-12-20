#!/usr/bin/env bash
# Installs the pinned tools (actionlint, zizmor, yq) into $1 after verifying their SHA-256. Fixed values only (I4).
set -euo pipefail
dest="$1"; mkdir -p "$dest"; tmp="$(mktemp -d)"
ACTIONLINT_VERSION=1.7.12
ACTIONLINT_SHA256=8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8
ZIZMOR_URL=https://files.pythonhosted.org/packages/49/bf/89961bcb9034e7c25af39f6e9d65d37eff9314b49034c2e2bb70ae42d818/zizmor-1.33.1-py3-none-manylinux_2_28_x86_64.whl
ZIZMOR_SHA256=49eb92a95347e7da58c3123e4d5b297dbb6fe8ecc328e9db68df14c08e25e151
YQ_VERSION=v4.55.1
YQ_SHA256=6e92be74575f4a03255b0aff9f7fcba37071a26c955387d4f62ca21ed4e190e9

curl -fsSLo "$tmp/actionlint.tgz" "https://github.com/rhysd/actionlint/releases/download/v${ACTIONLINT_VERSION}/actionlint_${ACTIONLINT_VERSION}_linux_amd64.tar.gz"
echo "${ACTIONLINT_SHA256}  $tmp/actionlint.tgz" | sha256sum -c --quiet -
tar -xzf "$tmp/actionlint.tgz" -C "$dest" actionlint

curl -fsSLo "$tmp/zizmor.whl" "$ZIZMOR_URL"
echo "${ZIZMOR_SHA256}  $tmp/zizmor.whl" | sha256sum -c --quiet -
python3 -c 'import sys, zipfile; open(sys.argv[2], "wb").write(zipfile.ZipFile(sys.argv[1]).read("zizmor-1.33.1.data/scripts/zizmor"))' "$tmp/zizmor.whl" "$dest/zizmor"

curl -fsSLo "$dest/yq" "https://github.com/mikefarah/yq/releases/download/${YQ_VERSION}/yq_linux_amd64"
echo "${YQ_SHA256}  $dest/yq" | sha256sum -c --quiet -

chmod +x "$dest/actionlint" "$dest/zizmor" "$dest/yq"
rm -rf "$tmp"
"$dest/actionlint" --version | head -1
"$dest/zizmor" --version
"$dest/yq" --version
