#!/usr/bin/env bash
# 在构建机上原生运行 mirror，用已知图案核对缩放、居中和颜色顺序
set -euo pipefail
export ASAN_OPTIONS=detect_leaks=0 # 单次运行的小程序，退出时由系统回收内存；越界检查仍然有效
here=$(cd "$(dirname "$0")/.." && pwd); w=$(mktemp -d); trap 'rm -rf "$w"' EXIT
gcc -O2 -Wall -Werror -fsanitize=address,undefined "$here/hyperos/mirror.c" -o "$w/mirror"
python3 - "$w" <<'PY'
import struct, subprocess, sys
w = sys.argv[1]; W, H = 1080, 1920; PW, PH, ST = 1200, 2670, 4864
rows = [bytes((255, 0, 0, 255)) * W if y < H // 2 else bytes((0, 0, 255, 255)) * W for y in range(H)]
raw = struct.pack('<4I', W, H, 1, 0) + b''.join(rows)
def run(data, *a):
    open(w + '/fb', 'wb').close(); return subprocess.run([w + '/mirror', w + '/fb', *a], input=data).returncode
assert run(raw, str(PW), str(PH), str(ST)) == 0
fb = open(w + '/fb', 'rb').read(); assert len(fb) == ST * PH, len(fb)
px = lambda x, y: struct.unpack_from('<I', fb, y * ST + x * 4)[0]
dh = H * PW // W; top = (PH - dh) // 2
assert px(5, top - 1) == 0 and px(5, top) == 0xff0000 and px(PW - 1, top + dh - 1) == 0x0000ff and px(5, top + dh) == 0
def pic(fmt, *px): # 每个像素重复铺满整张图，返回最后一行的像素数和校验值
    d = struct.pack('<4I', W, H, fmt, 0) + (b''.join(px) * (W * H // len(px) + 1))[:W * H * 4]; open(w + '/fb', 'wb').close()
    r = subprocess.run([w + '/mirror', w + '/fb', str(PW), str(PH), str(ST)], input=d, capture_output=True); assert r.returncode == 0, r.stderr
    k, n, s = r.stderr.splitlines()[-1].split(); assert k == b'PICTURE'; return int(n), s
black, junk = pic(2, bytes(4)), pic(2, bytes((0, 0, 0, 99)), bytes((0, 0, 0, 200)))
assert black[0] == 0 and black == junk, (black, junk) # 第四个字节没有意义，不影响结论
assert pic(1, bytes((9, 9, 9, 255)))[0] == 0 and pic(1, b'\xff' * 4)[0] == W * H and pic(1, b'\xff' * 4)[1] != black[1]
bad = subprocess.run([w + '/mirror', w + '/fb', str(PW), str(PH), str(ST)], input=raw[:5000], capture_output=True); assert bad.returncode == 1 and b'PICTURE' not in bad.stderr
assert run(raw[:5000], str(PW), str(PH), str(ST)) == 1 and run(b'', str(PW), str(PH), str(ST)) == 1
print('画面搬运程序：缩放、居中、颜色、内容判断和异常输入均正确')
PY
