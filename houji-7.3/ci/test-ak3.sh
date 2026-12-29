#!/usr/bin/env bash
# 用假分区模拟刷机流程。用法：test-ak3.sh <含四个 img 的目录> [sh 解释器...]
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd); img=$(cd "$1" && pwd); shift; SH=("${@:-sh}")
w=$(mktemp -d); trap 'rm -rf "$w"' EXIT; mkdir -p "$w/dev" "$w/sd" "$w/orig"
for p in boot init_boot vendor_boot dtbo; do head -c 62914560 /dev/urandom > "$w/dev/${p}_a"; done
{ printf 'AVB0'; head -c 116 /dev/zero; printf '\000\000\000\001'; head -c 130948 /dev/urandom; } > "$w/dev/vbmeta_a"
cp "$w"/dev/* "$w/orig/"
cat > "$w/env.sh" <<'E'
ui_print() { for a in "$@"; do echo "$a"; done; }
abort() { ui_print "$@"; exit 1; }
getprop() { echo _a; }
blockdev() { case $1 in --getsize64) wc -c < "$2";; esac; }
E
run() { # 名称 期望退出码
  rm -rf "$w/ak"; mkdir "$w/ak"; cp "$img"/{boot,init_boot,vendor_boot,dtbo}.img "$w/ak/"
  sed -e "s#^\. tools/ak3-core.sh#. $w/env.sh; ${FAULT:-:}#" -e "s#/dev/block/by-name#$w/dev#; s#/sdcard#$w/sd#" -e 's/\[ -b /[ -f /' \
      -e 's/of="\$(dev \$\([pr]\))" bs=1M/& conv=notrunc/' "$here/anykernel/anykernel.sh" > "$w/ak/run.sh"
  local rc=0; (cd "$w/ak" && AKHOME="$w/ak" "${SH[@]}" run.sh) > "$w/log" 2>&1 || rc=$?
  [ $rc = "$2" ] || { cat "$w/log"; echo "::error::$1: 退出码 $rc，应为 $2"; exit 1; }; echo "通过: $1"; }
same() { for f in "$w"/orig/*; do cmp -s "$f" "$w/dev/${f##*/}" || { echo "::error::$1: ${f##*/} 被改动"; exit 1; }; done; }
B="$w/sd/houji73-backup"
run '首次只备份' 1; same '首次'; for f in "$w"/orig/*; do cmp "$f" "$B/${f##*/}.img"; done
run '未确认时拒绝' 1; same '未确认'
touch "$B/CONFIRM"; cp "$B/dtbo_a.img" "$w/t"; printf x | dd of="$B/dtbo_a.img" bs=1 conv=notrunc 2>/dev/null
run '备份损坏时拒绝' 1; same '损坏'; cp "$w/t" "$B/dtbo_a.img"
FAULT='sync() { [ -n "$F" ] || { F=1; :; }; [ "$p" != dtbo ] || [ -n "$D" ] || { D=1; printf ZZZZ | dd of="$(dev dtbo)" bs=1 conv=notrunc 2>/dev/null; }; }'
FAULT=${FAULT//&/\\&}; run '写入出错时自动还原' 1; grep -q 'backup restored' "$w/log"; same '还原'; FAULT=
touch "$B/CONFIRM"; run '确认后写入' 0
for p in boot init_boot vendor_boot dtbo; do cmp -n "$(stat -c %s "$img/$p.img")" "$img/$p.img" "$w/dev/${p}_a"; done
[ "$(cmp -l "$w/orig/vbmeta_a" "$w/dev/vbmeta_a" | tr -s ' ' | sed 's/^ //')" = '124 1 3' ] || { echo '::error::vbmeta 改动不符合预期'; exit 1; }
[ ! -e "$B/CONFIRM" ]; run '再次刷入需重新确认' 1
echo "刷机流程模拟全部通过"
