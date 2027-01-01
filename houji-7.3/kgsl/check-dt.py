#!/usr/bin/env python3
"""核对 KGSL 设备树：除 GPU 外与基础设备树完全一致，且主线与 KGSL 不会同时绑定 GPU。
用法：check-dt.py <基础.dtb> <kgsl.dtb>"""
import struct
import sys
from pathlib import Path
import runpy


def parse(path):
    b = open(path, 'rb').read()
    p, strs = struct.unpack_from('>II', b, 8)
    path, out = [], {}
    while True:
        token, = struct.unpack_from('>I', b, p)
        p += 4
        if token == 1:
            e = b.index(b'\0', p)
            path.append(b[p:e].decode())
            p = (e + 4) & ~3
            out['/'.join(path)] = {}
        elif token == 2:
            path.pop()
        elif token == 3:
            size, name = struct.unpack_from('>II', b, p)
            p += 8
            e = b.index(b'\0', strs + name)
            out['/'.join(path)][b[strs + name:e].decode()] = b[p:p + size]
            p = (p + size + 3) & ~3
        elif token == 9:
            return out


base, new = parse(sys.argv[1]), parse(sys.argv[2])
cooling = runpy.run_path(str(Path(__file__).with_name("cooling.py")))
cooling["check"](base, False)
cooling["check"](new, True)
# phandle 编号会随新增节点整体变动，比较前换成节点路径
SKIP = ('/__symbols__', '/aliases', '/__fixups__', '/__local_fixups__')
added = sorted(n for n in new if n not in base and not n.startswith(SKIP))
gone = sorted(n for n in base if n not in new)
roots = ('/soc@0/qcom,kgsl-3d0@3d00000', '/soc@0/qcom,kgsl-iommu@3da0000', '/soc@0/qcom,gmu@3d68000')
assert not gone, f'节点丢失: {gone}'
assert added and all(n.startswith(roots) for n in added), f'意外新增: {added}'
diff = []
for n in base:
    if n.startswith(SKIP):
        continue
    for k in base[n].keys() | new[n].keys():
        a, b = base[n].get(k), new[n].get(k)
        if a != b and k not in ('phandle', 'linux,phandle') and (a is None or b is None or len(a) != len(b)):
            diff.append((n, k, a, b))
assert sorted(d[:2] for d in diff) == [('/soc@0/gmu@3d6a000', 'status'), ('/soc@0/gpu@3d00000', 'status')], diff
assert all(d[3] == b'disabled\0' for d in diff), diff
gpu = new[roots[0]]
assert gpu['compatible'].startswith(b'qcom,adreno-gpu-gen7-9-1\0') and gpu['qcom,chipid'] == bytes.fromhex('43051401')
assert new[roots[2]]['qcom,ipc-core'] == bytes.fromhex('00000000004000000000000000140000'), 'ipc-core 应为 2+2 单元'
print(f'新增 {len(added)} 个 GPU 节点，主线 GPU/GMU 已停用，其余 {len(base)} 个节点结构不变')
