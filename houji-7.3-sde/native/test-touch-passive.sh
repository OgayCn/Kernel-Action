#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# BusyBox ash or POSIX sh. Use synthetic fixtures only, never host sysfs.
set -eu
source_file=${1:-"$(dirname "$0")/touch-passive.sh"}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
sed 's|^    sys=/sys$|    sys=./fixtures|' "$source_file" >"$tmp/summary.sh"
grep -qx '    sys=./fixtures' "$tmp/summary.sh"
if grep -q '/sys' "$tmp/summary.sh"; then exit 1; fi
cd "$tmp"
driver=fixtures/bus/spi/drivers/houji-tcm
class=fixtures/class/input
debug=fixtures/kernel/debug/houji-touch
name='Xiaomi 14 Synaptics Touchscreen'
check() {
    got=$(sh ./summary.sh 2>&1 && printf '<end>')
    want=$(printf 'HOUJI-TOUCH: passive bound=%s input=%s c0=%s native_11=%s errors=%s\n<end>' "$@")
    [ "$got" = "$want" ] || { echo "unexpected summary in $case_name" >&2; exit 1; }
}
sample() {
    printf 'irq=%s c0=%s c0_1564=0 native_11=%s other=0 message_errors=%s parse_errors=%s %s\n' \
        "$@" 'empty=0 inactive=0 active=0 multi=0 pressed=0 released=0 forced=0'
}

case_name=missing
check unknown unknown unknown unknown unknown
mkdir -p "$driver" "$class/input2" "$debug" fixtures/spi
printf '%s\n' 'Other input' >"$class/input2/name"
check no no unknown unknown unknown
case_name=incomplete
ln -s invalid "$driver/spi12.0"
mkdir "$class/input31"
check unknown unknown unknown unknown unknown
case_name=registered
ln -s ../../../../spi "$driver/spi23.0"
printf '%s\n' "$name" >"$class/input31/name"
check yes yes unknown unknown unknown

case_name=transport
f=$debug/counters
sample 0 0 0 0 0 >"$f"
check yes yes unknown unknown unknown
sample 718 718 0 0 0 >"$f"
printf '7\n' >"$debug/recoveries"
check yes yes yes no no
sample 2 1 1 0 0 >"$f"
check yes yes yes yes no
sample 1 0 1 0 1 >"$f"
check yes yes no yes yes
sample 1 0 0 1 0 >"$f"
check yes yes no no yes
sample 18446744073709551615 18446744073709551615 0 0 0 >"$f"
check yes yes yes no no
sample 10000000001 9999999999 1 1 0 >"$f"
check yes yes yes yes yes
sample 1 0 0 0 0 | sed 's/other=0/other=1/' >"$f"
check yes yes no no no

case_name=bad
for n in 18446744073709551616 +2 1.2 -1 01 1e6 broken; do
    sample 2 "$n" 0 0 0 >"$f"
    check yes yes unknown unknown unknown
done
sample 1 1 0 0 1 >"$f"
check yes yes unknown unknown unknown
sample 4 3 2 0 0 >"$f"
check yes yes unknown unknown unknown
sample 18446744073709551615 18446744073709551614 0 0 0 >"$f"
check yes yes unknown unknown unknown
sample 1 1 0 0 0 | sed 's/c0_1564=0/c0_1564=2/' >"$f"
check yes yes unknown unknown unknown
sample 1 1 0 0 0 | sed 's/message_errors/other/' >"$f"
check yes yes unknown unknown unknown
sample 1 1 0 0 0 >"$f"
sample 1 1 0 0 0 >>"$f"
check yes yes unknown unknown unknown
printf 'irq=1 c0=1\n' >"$f"
check yes yes unknown unknown unknown
: >"$f"
check yes yes unknown unknown unknown
rm "$f"
ln -s recoveries "$f"
check yes yes unknown unknown unknown
echo 'PASS: passive touch summary, synthetic bindings, report flags, errors and missing evidence'
