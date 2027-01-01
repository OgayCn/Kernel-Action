#!/usr/bin/env python3
"""核对 KGSL + SDE 组合树。默认检查原厂 SPR，--rgb 检查两份 RGB 诊断树。"""
import argparse
from pathlib import Path
import runpy
import struct


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('raw', type=Path)
parser.add_argument('scratch', type=Path)
parser.add_argument('--rgb', action='store_true')
args = parser.parse_args()
raw, scratch = args.raw, args.scratch
suffix = '-rgb' if args.rgb else ''
n3 = runpy.run_path(str(Path(__file__).with_name('n3-rgb.py')))
reservations = set()


def read(path):
    tree, reserved = n3['read'](path)
    reservations.add(reserved)
    assert len(reservations) == 1, f'{path}: FDT 保留区有变化'
    return tree


def normalized(variant):
    # -L 标出每个引用的字节偏移。只替换这些位置，不能把恰好等于 phandle 的
    # 地址、频率、GPIO 等数值也当成引用，或漏掉同长度的属性变化。
    name = f'sm8650-xiaomi-houji-{variant}.dtb'
    tree, refs = read(raw / name), read(scratch / name)
    fix = '/__local_fixups__'
    assert fix in refs and fix not in tree, f'{name}: -L 只应出现在校验用的设备树'
    assert tree == {n: p for n, p in refs.items() if not n.startswith(fix)}, f'{name}: 两次编译结果不一致'
    handles = {p['phandle']: n for n, p in tree.items() if 'phandle' in p}
    for node, attrs in tree.items():
        if 'phandle' in attrs:
            assert handles[attrs['phandle']] == node, f'{node}: phandle 重复'
            attrs['phandle'] = node
        for key, offsets in refs.get(fix + node, {}).items():
            value = bytearray(attrs[key])
            links = {}
            for pos, in struct.iter_unpack('>I', offsets):
                links[pos] = handles[bytes(value[pos:pos + 4])]
                value[pos:pos + 4] = bytes(4)
            attrs[key] = (value, links)
    return tree


cooling = runpy.run_path(str(Path(__file__).resolve().parents[2]/'houji-7.3/kgsl/cooling.py'))
kgsl, sde, both = map(normalized, ('kgsl', 'sde' + suffix, 'kgsl-sde' + suffix))
assert both.keys() == kgsl.keys() | sde.keys(), '组合树有多余或缺失的节点'
for node, attrs in both.items():
    left, right = kgsl.get(node, {}), sde.get(node, {})
    assert attrs.keys() == left.keys() | right.keys(), f'{node}: 属性增减'
    for k, v in left.items():
        assert attrs[k] == v, f'{node}: KGSL 属性变化 {k}'
    for k, v in right.items():
        if k == 'status' and node in ('/soc@0/gpu@3d00000', '/soc@0/gmu@3d6a000'):
            continue  # KGSL 停用主线 GPU/GMU
        if node in cooling['MAPS'] and k == 'cooling-device':
            # 仅允许首个 phandle 切换到 KGSL，限值与其余属性仍逐字节比较。
            assert v[1] == {0: cooling['GPU']}
            assert attrs[k] == (v[0], {0: cooling['KGSL']})
            continue
        assert attrs[k] == v, f'{node}: SDE 属性变化 {k}'


# 复核 HyperOS 改名后所有别名和符号指向的路径，特别是 USB、UFS 和显示时钟。
final = read(scratch / f'kgsl-sde{suffix}.dtb')
cooling['check'](final, True, renamed=True)
for node in ('/aliases', '/__symbols__'):
    for key, value in both[node].items():
        target = value.replace(b'/soc@0', b'/soc').replace(b'/usb@a600000', b'/dwc3@a600000')
        assert final[node][key] == target and target[:-1].decode() in final, f'改名后路径错误: {key}'
assert '/soc/ufshc@1d84000' in final and '/soc/dwc3@a600000' in final and '/soc@0' not in final


def sym(label):
    return final[final['/__symbols__'][label][:-1].decode()]


def cells(*args):
    return struct.pack(f'>{len(args)}I', *args)


# 面板节点在 /sde-holder，/soc 改名不应影响这些路径。逐个核对用户态配置
# 源端 SPR 的原厂树和由屏端处理子像素的 RGB 诊断树，防止错用整组产物。
panel = both['/__symbols__'][n3['PANEL']][:-1].decode()
prefix = f"{panel}/{n3['TIMINGS']}/"
timings = [node for node in sde if node.startswith(prefix)]
assert len(timings) == 11 and timings == [n for n in final if n.startswith(prefix)]
assert final[panel].get(n3['SPR']) == (None if args.rgb else b'pentile\0')
for node in timings:
    for key in (n3['ON'], n3['CHROMA'], n3['VERSION']):
        assert sde[node][key] == both[node][key] == final[node][key], f'{node}: {key} 不一致'
    assert final[node][n3['CHROMA']] == cells(0 if args.rgb else 1)
    assert final[node][n3['VERSION']] == cells(0x11 if args.rgb else 0x12)


assert final['/soc/rsc@17a00000/regulators-0/bob1']['regulator-min-microvolt'] == cells(3296000)
assert final['/reboot-mode']['mode-recovery'] == cells(2)
for label, base in (('kgsl_3d0', 0x3d00000), ('gen7_gmu', 0x3d68000), ('kgsl_msm_iommu', 0x3da0000)):
    assert sym(label)['reg'][:8] == cells(0, base), f'{label}: GPU 地址错误'
for label, base in (('sde_mdp', 0xae00000), ('sde_ctrl0', 0xae94000), ('sde_phy0', 0xae95000)):
    assert sym(label)['reg'][:4] == cells(base), f'{label}: 显示地址错误'
for label in ('kgsl_3d0', 'gen7_gmu', 'kgsl_msm_iommu', 'gfx3d_user', 'sde_mdp',
              'sde_dsi', 'sde_ctrl0', 'sde_phy0', 'smmu_sde_unsec'):
    assert sym(label).get('status', b'okay\0') in (b'okay\0', b'ok\0'), f'{label}: 节点被停用'
assert sym('mdss')['status'] == b'okay\0'
assert sym('sde_phy0')['houji,clock-provider'] == sym('mdss_dsi0_phy')['phandle']
assert sym('sde_dsi')['qcom,platform-te-gpio'] == sym('tlmm')['phandle'] + cells(86, 0)
assert sym('sde_mdp')['interrupts'] == sym('mdss')['interrupts'] == cells(0, 83, 4, 0)
assert 'dma-coherent' not in sym('smmu_sde_unsec')
assert sym('smmu_sde_unsec')['iommus'] == sym('mdss')['iommus'] == sym('apps_smmu')['phandle'] + cells(0x1c00, 2)
adreno = sym('adreno_smmu')['phandle']
assert sym('gfx3d_user')['iommus'] == sym('gpu')['iommus'] == adreno + cells(0, 0) + adreno + cells(1, 0)
assert sym('gen7_gmu')['iommus'] == sym('gmu')['iommus'] == adreno + cells(5, 0)
print(f'kgsl-sde{suffix} 通过，{len(both)} 个节点，{sum(map(len, both.values()))} 个属性，11 组面板参数、硬件地址和 /soc 路径一致')
