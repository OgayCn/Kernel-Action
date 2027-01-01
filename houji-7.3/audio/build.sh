#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Compile a host-side fixture. Nothing is installed into the boot filesystem.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
source "$here/../PINS.env"
out=$(realpath -m "$1")
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
cd "$tmp"
fetch() {
    git init -q "$1"
    git -C "$1" fetch -q --no-tags --depth=1 "$2" "$3"
    test "$(git -C "$1" rev-parse FETCH_HEAD)" = "$3"
}
fetch board https://github.com/yoni13/armada-houji "$ARMADA_COMMIT"
fetch macros https://git.codelinaro.org/linaro/qcomlt/audioreach-topology.git "$AUDIOREACH_COMMIT"
git -C macros checkout -q FETCH_HEAD -- audioreach util
# DAPM prefixes the mixer label with the widget name. Keep the complete
# control name below ALSA's 44-byte limit including NUL. Update both routes.
sed -i 's/NAME_PREFIX\.vol_ctrl\$/NAME_PREFIX.vol$/g' \
    macros/audioreach/{module_vol_ctrl,subgraph-stream-vol-playback}.m4
for file in Xiaomi-14.m4 module_tdm.m4 subgraph-device-tdm-playback.m4 build-topology.py; do
    git -C board show "FETCH_HEAD:ports/houji/audio/$file" > "$file"
done
for dir in first second; do
    python3 -B build-topology.py Xiaomi-14.m4 macros "$dir/Xiaomi-14-tplg.bin"
done
cmp first/Xiaomi-14-tplg.bin second/Xiaomi-14-tplg.bin
install -Dm644 first/Xiaomi-14-tplg.bin "$out/qcom/houji/Xiaomi-14-tplg.bin"
sha256sum "$out/qcom/houji/Xiaomi-14-tplg.bin"
