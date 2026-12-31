#!/usr/bin/env python3
"""加入高通显示节点之后，开机时内核看到的设备树必须与原来相同。

7.3 在开机时扫描所有启用的节点：同一引脚被两处引用就当作共享引脚，等待代理驱动，自带屏幕驱动会因此起不来。
用法：check-shared.py <原设备树> <加入高通节点的设备树>
"""
import struct, sys


def parse(b):
    _, _, o, st = struct.unpack_from('>4I', b); p = o; path = []; out = {}
    while True:
        t, = struct.unpack_from('>I', b, p); p += 4
        if t == 1:
            e = b.index(b'\0', p); path.append(b[p:e].decode()); out['/'.join(path)] = {}; p = (e + 4) & ~3
        elif t == 2: path.pop()
        elif t == 3:
            n, k = struct.unpack_from('>2I', b, p); p += 8; k = b[st + k:b.index(b'\0', st + k)].decode(); out['/'.join(path)][k] = b[p:p + n]; p = (p + n + 3) & ~3
        elif t == 9: return out


def users(tree):  # (控制器, 引脚) -> 引用它的 (节点, 属性)，规则与 gpiolib-shared.c 相同
    ph = {v['phandle']: k for k, v in tree.items() if 'phandle' in v}; r = {}
    for k, v in tree.items():
        parts = k.split('/')
        if any(tree['/'.join(parts[:i])].get('status', b'okay\0') not in (b'okay\0', b'ok\0') for i in range(1, len(parts) + 1)) or k.startswith('/__'): continue
        for a, d in v.items():
            if not (a.endswith(('-gpios', '-gpio')) or a in ('gpios', 'gpio')) or len(d) % 4: continue
            i = 0
            while i + 4 <= len(d):
                c = ph.get(d[i:i + 4]); n = tree[c].get('#gpio-cells') if c is not None else None; i += 4
                if n is None: break
                n, = struct.unpack('>I', n)
                if n == 2 and 'gpio-controller' in tree[c] and i + 8 <= len(d): r.setdefault((c, struct.unpack_from('>I', d, i)[0]), []).append((k, a))
                i += 4 * n
    return r


a, b = (parse(open(f, 'rb').read()) for f in sys.argv[1:3]); ua, ub = users(a), users(b)
assert len(ua) > 5, '没有解析到引脚引用，检查无效'
bad = {k: ub.get(k, []) for k in ua.keys() | ub.keys() if sorted(ub.get(k, [])) != sorted(ua.get(k, []))}
for (c, n), v in bad.items(): print(f'::error::引脚 {n}（{c}）在开机时的引用发生变化：{v}')
h = [k for k in b if k == '/sde-holder']; assert h and b[h[0]].get('status') == b'disabled\0', '高通显示节点在开机时没有隐藏'
if bad: sys.exit(1)
print(f'开机时的引脚引用没有变化，共 {len(ub)} 个引脚；高通显示节点已隐藏')
