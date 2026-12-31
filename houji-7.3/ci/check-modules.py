#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check the external drivers and, optionally, every installed arm64 module."""
from pathlib import Path
import struct
import sys


def sections(data):
    # The three normal ELF section-table fields suffice for our stripped .ko files.
    if data[:6] != b"\x7fELF\x02\x01" or struct.unpack_from("<HH", data, 16) != (1, 183):
        raise ValueError("expected little-endian AArch64 ELF relocatable module")
    table, = struct.unpack_from("<Q", data, 40)
    size, count, names = struct.unpack_from("<HHH", data, 58)
    if size != 64 or not 0 < names < count or table + count * size > len(data):
        raise ValueError("invalid ELF section table")

    def section(index):
        start, length = struct.unpack_from("<QQ", data, table + index * size + 24)
        if start + length > len(data):
            raise ValueError("truncated section")
        return data[start:start + length]

    strings = section(names)
    result = {}
    for i in range(count):
        pos, = struct.unpack_from("<I", data, table + i * size)
        key = strings[pos:strings.index(b"\0", pos)]
        if key in (b"__versions", b"__version_ext_crcs", b"__version_ext_names", b".modinfo"):
            if key in result:
                raise ValueError(f"duplicate {key!r}")
            result[key] = section(i)
    return result


def verify(path, release, exports, *, verbose=True):
    sec = sections(path.read_bytes())
    info = sec[b".modinfo"].split(b"\0")
    vermagic = [s.split(b"=", 1)[1].split() for s in info if s.startswith(b"vermagic=")]
    if len(vermagic) != 1 or vermagic[0][:1] != [release] or b"modversions" not in vermagic[0]:
        raise ValueError(f"{path.name}: vermagic mismatch")
    names = sec[b"__version_ext_names"].rstrip(b"\0").split(b"\0")
    crcs = [v for v, in struct.iter_unpack("<I", sec[b"__version_ext_crcs"])]
    if len(names) != len(crcs) or len(set(names)) != len(names) or b"module_layout" not in names:
        raise ValueError(f"{path.name}: invalid extended symbol table")
    extended = dict(zip(names, crcs))
    legacy = [(name.rstrip(b"\0"), crc) for crc, name in struct.iter_unpack("<Q56s", sec[b"__versions"])]
    # modpost omits names >= MODULE_NAME_LEN from the basic table only.
    if legacy != [(key, crc) for key, crc in extended.items() if len(key) < 56]:
        raise ValueError(f"{path.name}: basic and extended versions disagree")
    missing = [key.decode() for key, crc in extended.items() if exports.get(key) != crc]
    if missing:
        raise ValueError(f"{path.name}: {len(missing)} missing or incompatible imports, first {missing[:5]}")
    scm = next((s.decode() for s in info if s.startswith(b"scmversion=")), "no scmversion")
    if verbose:
        print(f"{path.name}: {len(extended)} imports match {release.decode()}, {scm}")
    return extended


def index(root, *, full):
    deps = {}
    for row in (root / "modules.dep").read_text().splitlines():
        name, sep, fields = row.partition(":")
        values = fields.split()
        if not sep or not name or name in deps or len(set(values)) != len(values):
            raise ValueError(f"invalid modules.dep entry: {name}")
        deps[name] = set(values)
    actual = {p.relative_to(root).as_posix() for p in root.rglob("*.ko") if p.is_file()}
    if not actual or set(deps) != actual:
        raise ValueError(f"files and modules.dep differ: {sorted(actual ^ set(deps))[:3]}")
    if full:
        order = (root / "modules.order").read_text().splitlines()
        if len(order) != len(actual) or set(order) != actual:
            raise ValueError("modules.order does not match the installed modules")
    for name, values in deps.items():
        if not values <= actual or name in values:
            raise ValueError(f"{name}: missing or circular dependency")
        if any(not deps[provider] <= values for provider in values):
            raise ValueError(f"{name}: incomplete dependency closure")
    return deps


def selected(deps, wanted):
    result = set()
    for item in wanted:
        normalized = item.replace("-", "_")
        matches = [p for p in deps if Path(p).stem.replace("-", "_") == normalized]
        if len(matches) != 1:
            raise ValueError(f"{item}: expected one module, found {len(matches)}")
        name, = matches
        result.update({name}, deps[name])
    return result


def validate_set(root, small, release, exports, providers, wanted):
    # The staging script takes one modules.dep row per requested driver.
    # Verify that each row also contains all recursively needed modules.
    deps = index(root, full=True)
    imports = 0
    for module, closure in deps.items():
        names = verify(root / module, release, exports, verbose=False)
        imports += len(names)
        for symbol in names:
            provider = providers[symbol]
            if provider != "vmlinux" and f"kernel/{provider}.ko" not in closure:
                raise ValueError(f"{module}: modules.dep omits {provider} for {symbol!r}")
    subset = index(small, full=False)
    if wanted and set(subset) != selected(deps, wanted):
        raise ValueError("staged module set differs from the requested dependency closure")
    for module, closure in subset.items():
        if deps.get(module) != closure or (root / module).read_bytes() != (small / module).read_bytes():
            raise ValueError(f"{module}: ramdisk module or hard dependencies differ from archive")
    print(f"module archive: {len(deps)} modules, {imports} imports, "
          f"{sum(map(len, deps.values()))} dependency entries, {len(subset)} staged")


def main(folder, root=None, small=None, wanted=()):
    exports = {}
    providers = {}
    for entry in (folder / "Module.symvers").read_bytes().splitlines():
        crc, key, provider, *_ = entry.split()
        if key in providers:
            raise ValueError(f"duplicate export {key!r}")
        exports[key] = int(crc, 16)
        providers[key] = provider.decode()
    release = (folder / "release.txt").read_bytes().strip()
    for module in ("msm_drm.ko", "msm_kgsl.ko"):
        verify(folder / module, release, exports)
    if root is not None and small is not None:
        if root.name != release.decode() or small.name != root.name:
            raise ValueError("module directory does not match kernel release")
        validate_set(root, small, release, exports, providers, wanted)


if __name__ == "__main__":
    if len(sys.argv) == 2:
        main(Path(sys.argv[1]))
    elif len(sys.argv) >= 4:
        main(*map(Path, sys.argv[1:4]), wanted=sys.argv[4:])
    else:
        sys.exit("usage: check-modules.py build-directory [full-tree staged-tree [module ...]]")
