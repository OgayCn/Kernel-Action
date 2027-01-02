from pathlib import Path
import shutil
import subprocess as sp
import sys

here = Path(__file__).resolve().parent
td = Path(sys.argv[2])
ns = {}
exec((here/"test-prm-reply.py").read_text().split("with tempfile.TemporaryDirectory()")[0], ns)
orig = (here/"test-prm-reply.c").read_text().replace("/* tested */", ns["impl"])
split = orig.replace("static int first, second, transport;", "static int first, second, transport;")
for n in ("first", "second", "transport", "low"):
    line, = [r for r in split.splitlines() if r.startswith("	for ("+n+" =")]
    new = line.replace(n, "i_"+n).replace("for (", "for ("+("u32 " if n == "low" else "int "))
    split = split.replace(line, new).replace("		struct gpr_pkt pkt =", f"		{n} = i_{n};\n		struct gpr_pkt pkt =")
assert split != orig
failed = []
for cc in ["gcc", "gcc-12", "gcc-14", "clang"]:
    if not shutil.which(cc):
        continue
    print(sp.check_output([cc,"--version"],text=True).splitlines()[0], flush=True)
    for version, body in [("original", orig), ("local", split),
                          ("separate", orig.replace("static void deliver(", "static __attribute__((noinline)) void deliver("))]:
        for opt in ([1, 2, 3] if cc == "gcc" else [2]):
            key = (cc, version, opt)
            print("PRM", *key, flush=True)
            path = td/"test.c"
            exe = td/"test"
            path.write_text(body)
            flags = ["-std=gnu11", "-g", "-O"+str(opt), "-fsanitize=undefined", "-fno-sanitize-recover=all",
                     "-Wall", "-Wextra", "-Werror"]
            if cc == "gcc":
                flags.append("-fdump-tree-optimized="+str(td/"optimized"))
            if sp.run([cc, *flags, path, "-o", exe]).returncode or sp.run([exe]).returncode:
                print("FAILED", *key, flush=True)
                if cc == "gcc":
                    sp.run(["grep", "-n", "-B4", "-A3", "builtin_unreachable", td/"optimized"])
                failed.append(key)
print("Reproduction summary", failed, flush=True)
assert not any(version == "local" for _, version, _ in failed)
