#!/usr/bin/env bash
# 用假分区模拟刷机流程。用法：[STOCK_INIT_BOOT=<镜像>] test-ak3.sh <含镜像的目录> [sh 解释器...]
# 目录中有 ramdisk-houji.lz4 时按 HyperOS 尝试包测试；有 fw.sha256 时按 GPU 诊断包测试（固件用替代文件）
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd); img=$(cd "$1" && pwd); shift; SH=("${@:-sh}")
w=$(mktemp -d); trap 'rm -rf "$w"' EXIT; mkdir -p "$w/dev" "$w/sd" "$w/orig"
for p in boot vendor_boot dtbo; do head -c 62914560 /dev/urandom > "$w/dev/${p}_a"; done
# 固件追加后也必须适配小米 14 的 8 MiB init_boot 分区。
head -c 8388608 /dev/urandom > "$w/dev/init_boot_a"
{ printf 'AVB0'; head -c 116 /dev/zero; printf '\000\000\000\001'; head -c 130948 /dev/urandom; } > "$w/dev/vbmeta_a"
HYPER=; [ -f "$img/ramdisk-houji.lz4" ] && HYPER=1
if [ "$HYPER" ]; then # 构造一个头部有效的原厂 init_boot
  if [ -n "${STOCK_INIT_BOOT:-}" ]; then cp "$STOCK_INIT_BOOT" "$w/dev/init_boot_a"; else
    python3 - "$w/dev/init_boot_a" <<'PY'
import os, struct, sys
r = bytes.fromhex('02214c18') + os.urandom(2000001); h = bytearray(4096); h[:8] = b'ANDROID!'
struct.pack_into('<4I', h, 8, 0, len(r), 0, 1584); struct.pack_into('<I', h, 40, 4)
open(sys.argv[1], 'wb').write((bytes(h) + r).ljust(8388608, b'\0'))
PY
  fi
fi
GPU=; [ -f "$img/fw.sha256" ] && GPU=1
if [ "$GPU" ]; then # 长度故意不是 4 的倍数，检验补齐
  mkdir -p "$w/fwv" "$w/fwo"; head -c 85361 /dev/urandom > "$w/fwv/gen70900_sqe.fw"; head -c 78590 /dev/urandom > "$w/fwv/gmu_gen70900.bin"; head -c 12087 /dev/urandom > "$w/fwo/gen70900_zap.mbn"
  for f in "$w"/fwv/* "$w"/fwo/*; do echo "$(sha256sum < "$f" | cut -d' ' -f1)  ${f##*/}"; done > "$w/fw.sha256"
  [ "$(cut -c67- "$w/fw.sha256" | sort)" = "$(cut -c67- "$img/fw.sha256" | sort)" ]
fi
cp "$w"/dev/* "$w/orig/"
cat > "$w/env.sh" <<'E'
ui_print() { for a in "$@"; do echo "$a"; done; }
abort() { ui_print "$@"; exit 1; }
getprop() { echo _a; }
blockdev() { case $1 in --getsize64) wc -c < "$2";; esac; }
E
run() { # 名称 期望退出码
  rm -rf "$w/ak"; mkdir "$w/ak"; cp "$img"/{boot,vendor_boot,dtbo}.img "$w/ak/"
  if [ "$HYPER" ]; then cp "$img/ramdisk-houji.lz4" "$w/ak/"; else cp "$img/init_boot.img" "$w/ak/"; fi
  [ -z "$GPU" ] || cp "$w/fw.sha256" "$w/ak/"
  sed -e "s#^\. tools/ak3-core.sh#. $w/env.sh; ${FAULT:-:}#" -e "s#/dev/block/by-name#$w/dev#; s#/sdcard#$w/sd#; s#/vendor/firmware /odm/firmware /vendor/odm/firmware#$w/fwv $w/fwo#" -e 's/\[ -b /[ -f /' \
      -e 's/of="\$(dev \$\([pr]\))" bs=1M/& conv=notrunc/' "$here/anykernel/anykernel.sh" > "$w/ak/run.sh"
  local rc=0; (cd "$w/ak" && AKHOME="$w/ak" "${SH[@]}" run.sh) > "$w/log" 2>&1 || rc=$?
  [ $rc = "$2" ] || { cat "$w/log"; echo "::error::$1: 退出码 $rc，应为 $2"; exit 1; }; echo "通过: $1"; }
flip() { b=$(od -An -tu1 -N1 "$1" | tr -d " "); printf "\\$(printf %03o $((255 - b)))" | dd of="$1" bs=1 conv=notrunc 2>/dev/null; } # 首字节取反，保证内容改变
same() { for f in "$w"/orig/*; do cmp -s "$f" "$w/dev/${f##*/}" || { echo "::error::$1: ${f##*/} 被改动"; exit 1; }; done; }
B="$w/sd/houji73-backup"
run '首次只备份' 1; same '首次'; for f in "$w"/orig/*; do cmp "$f" "$B/${f##*/}.img"; done
run '未确认时拒绝' 1; same '未确认'
touch "$B/CONFIRM"; flip "$w/dev/boot_a"
run '备份过期时拒绝' 1; grep -q 'changed since the backup' "$w/log"; cp "$w/orig/boot_a" "$w/dev/boot_a"
if [ "$GPU" ]; then
  mv "$w/fwo/gen70900_zap.mbn" "$w/z"; run '缺少固件时拒绝' 1; same '缺固件'; : > "$w/fwo/gen70900_zap.mbn"; run '固件为空时拒绝' 1; same '空固件'
  head -c 12087 /dev/urandom > "$w/fwo/gen70900_zap.mbn"; run '固件版本不符时拒绝' 1; same '固件版本'; mv "$w/z" "$w/fwo/gen70900_zap.mbn"
  FAULT='cat() { case "$1" in *gmu_gen*) head -c 5000 "$1";; *) command cat "$@";; esac; }'; run '组装写入不完整时拒绝' 1; same '组装'; FAULT=
fi
cp "$B/dtbo_a.img" "$w/t"; flip "$B/dtbo_a.img"
run '备份损坏时拒绝' 1; same '损坏'; cp "$w/t" "$B/dtbo_a.img"
FAULT='sync() { [ -n "$F" ] || { F=1; :; }; [ "$p" != dtbo ] || [ -n "$D" ] || { D=1; printf ZZZZ | dd of="$(dev dtbo)" bs=1 conv=notrunc 2>/dev/null; }; }'
FAULT=${FAULT//&/\\&}; run '写入出错时自动还原' 1; grep -q 'backup restored and verified' "$w/log"; same '还原'
touch "$B/CONFIRM"; FAULT=$FAULT'; dd() { case "$*" in *if=*houji73-backup/boot_a.img*of=*dev/boot_a*) return 1;; esac; command dd "$@"; }'
run '自动恢复失败时如实报告' 1; grep -q 'RESTORE FAILED for: boot(write)' "$w/log"; FAULT=; cp "$w"/orig/* "$w/dev/"
touch "$B/CONFIRM"; run '确认后写入' 0
[ "$HYPER$GPU" ] || cmp -n "$(stat -c %s "$img/init_boot.img")" "$img/init_boot.img" "$w/dev/init_boot_a"
if [ "$HYPER" ]; then # 组装结果 = 原头部（仅大小字段变化）+ 原 ramdisk + 我们的 ramdisk
  python3 - "$w/orig/init_boot_a" "$w/dev/init_boot_a" "$img/ramdisk-houji.lz4" <<'PY'
import struct, sys
a, b, c = (open(p, 'rb').read() for p in sys.argv[1:]); n, = struct.unpack_from('<I', a, 12); m, = struct.unpack_from('<I', b, 12)
assert m == n + len(c), 'ramdisk size'; assert a[:12] + a[16:4096] == b[:12] + b[16:4096], 'header changed'
assert b[4096:4096 + n] == a[4096:4096 + n], 'stock ramdisk changed'; assert b[4096 + n:4096 + m] == c, 'appended ramdisk'
print(f'通过: init_boot 组装正确（原 {n} + 测试 {len(c)} 字节）')
PY
fi
if [ "$GPU" ]; then # 原 ramdisk 不变，其后是 4 字节对齐的固件段
  python3 - "$img/init_boot.img" "$w/dev/init_boot_a" "$w/fwv" "$w/fwo" "${GPU_RD:-$w/rd}" <<'PY'
import os, struct, sys
a, b = (open(p, 'rb').read() for p in sys.argv[1:3]); n, = struct.unpack_from('<I', a, 12); m, = struct.unpack_from('<I', b, 12)
assert len(b) == 8388608 and 0 < n < m <= len(b) - 4096, 'GPU init_boot size'
assert a[:12] + a[16:4096 + n] == b[:12] + b[16:4096 + n], 'base changed'; r = b[4096:4096 + m]; i = (n + 3) & ~3; assert not any(r[n:i]); got = {}
while True:
    assert i % 4 == 0 and r[i:i + 6] == b'070701', i; f = [int(r[i + 6 + 8 * k:i + 14 + 8 * k], 16) for k in range(13)]
    name = r[i + 110:i + 110 + f[11]]; assert name.endswith(b'\0'); name = name[:-1].decode(); i = (i + 110 + f[11] + 3) & ~3
    if name == 'TRAILER!!!': break
    assert f[1] == 0o100644; got[name] = r[i:i + f[6]]; i = (i + f[6] + 3) & ~3
assert i == m, (i, m)
want = {'houji/fw/' + x: open(d + '/' + x, 'rb').read() for d in sys.argv[3:5] for x in os.listdir(d)}
assert got == want; open(sys.argv[5], 'wb').write(r + b'\0' * (-len(r) % 4)); print('通过: 固件段内容正确，共', len(got), '个文件')
PY
  [ -z "${GPU_RD:-}" ] || cp "$w/fw.sha256" "$GPU_RD.sha256"
fi
for p in boot vendor_boot dtbo; do cmp -n "$(stat -c %s "$img/$p.img")" "$img/$p.img" "$w/dev/${p}_a"; done
[ "$(cmp -l "$w/orig/vbmeta_a" "$w/dev/vbmeta_a" | tr -s ' ' | sed 's/^ //')" = '124 1 3' ] || { echo '::error::vbmeta 改动不符合预期'; exit 1; }
[ ! -e "$B/CONFIRM" ]; run '再次刷入需重新确认' 1
echo "刷机流程模拟全部通过"
