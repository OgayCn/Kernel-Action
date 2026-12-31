#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Same pinned checker in the fast DT job and the final image packer.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
source "$here/../PINS.env"
dst=$1
shift
git init -q "$dst"
git -C "$dst" fetch -q --depth=1 https://github.com/yoni13/armada-houji "$ARMADA_COMMIT"
git -C "$dst" checkout -q --detach FETCH_HEAD
test "$(git -C "$dst" rev-parse HEAD)" = "$ARMADA_COMMIT"
git -C "$dst" apply --whitespace=error "$here/armada-gpio.patch"
python3 -B "$here/test-armada-gpio.py" "$dst/ports/houji" "$@"
