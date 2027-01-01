#!/usr/bin/env bash
# Private install root. Never mix fixtures into the board's module archive.
set -euo pipefail
k=$(realpath "$1")
src=$(realpath "$2")
name=$3
dest=$4
shift 4
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cp -a "$RUNNER_TEMP/m" "$tmp/installed"
make -s -C "$k" ARCH=arm64 LLVM=1 M="$src" INSTALL_MOD_PATH="$tmp/installed" \
    INSTALL_MOD_STRIP=1 "$@" modules_install
mapfile -t paths < <(find "$tmp/installed" -name "$name.ko" -type f)
test "${#paths[@]}" = 1
file=${paths[0]}
test "$(modinfo -F name "$file")" = "$name"
test -n "$(modinfo -F signer "$file")"
test "$(modinfo -F sig_hashalgo "$file")" = sha256
install -Dm644 "$file" "$dest"
echo "Checked installed $name.ko signature metadata"
