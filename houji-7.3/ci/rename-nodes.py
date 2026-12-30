"""在设备树二进制中直接改节点名，其余内容逐字节保留。用法：rename-nodes.py <输入> <输出> <旧名=新名>...

不要用 dtc 反编译再编译代替：它会把恰好像文本的数值当成字符串，曾把 bob1 的
regulator-min-microvolt（3296000 = 00 32 4b 00）写坏，导致屏幕和 USB 失去供电。
"""
import struct, sys

def tokens(b):
    so, st = struct.unpack_from('>2I', b, 8); p = so
    while True:
        t, = struct.unpack_from('>I', b, p); p += 4
        if t == 1:
            e = b.index(b'\0', p); yield t, b[p:e], None; p = (e + 4) & ~3
        elif t == 3:
            n, o = struct.unpack_from('>2I', b, p); p += 8; yield t, o, b[p:p + n]; p = (p + n + 3) & ~3
        else:
            yield t, None, None
            if t == 9: return

def pad(x): return x + b'\0' * (-len(x) % 4)

def rebuild(b, names):
    # 只在 /__symbols__ 和 /aliases 中改路径，其他属性一律原样保留
    out, path = bytearray(), []
    def fix(v):
        parts = v.rstrip(b'\0').split(b'/')
        return b'/'.join(names.get(x, x) for x in parts) + b'\0'
    for t, a, v in tokens(b):
        out += struct.pack('>I', t)
        if t == 1: path.append(a); out += pad(names.get(a, a) + b'\0')
        elif t == 2: path.pop()
        elif t == 3:
            if len(path) == 2 and path[1] in (b'__symbols__', b'aliases') and v.startswith(b'/'): v = fix(v)
            out += struct.pack('>2I', len(v), a) + pad(v)
    h = list(struct.unpack_from('>10I', b)); rsv = b[h[4]:h[2]]; strings = b[h[3]:h[3] + h[8]]
    assert h[4] < h[2] < h[3], 'unexpected layout'
    h[9] = len(out); h[3] = h[2] + len(out); h[1] = h[3] + len(strings)
    return struct.pack('>10I', *h) + b[40:h[4]] + rsv + bytes(out) + strings

def props(b, names):
    st, = struct.unpack_from('>I', b, 12); path, r = [], {}
    for t, a, v in tokens(b):
        if t == 1: path.append(names.get(a, a)); r[b'/'.join(path)] = {}
        elif t == 2: path.pop()
        elif t == 3: r[b'/'.join(path)][b[st + a:b.index(b'\0', st + a)]] = v
    return r

if __name__ == '__main__':
    src = open(sys.argv[1], 'rb').read(); names = dict(x.encode().split(b'=') for x in sys.argv[3:])
    dst = rebuild(src, names); A, B = props(src, names), props(dst, {})
    assert list(A) == list(B), '节点不一致'
    diff = [(k, p) for k in A for p in A[k] if A[k][p] != B[k].get(p)]
    assert all(k in (b'/__symbols__', b'/aliases') for k, p in diff), f'属性被改变: {diff[:5]}'
    assert all(len(A[k]) == len(B[k]) for k in A)
    open(sys.argv[2], 'wb').write(dst)
    print(f'{len(A)} 个节点，{sum(map(len, A.values()))} 个属性；仅 {len(diff)} 个符号/别名路径改变')
