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
def alternative(s):
    return s.replace("static struct q6prm live;", "static struct q6prm *current;\n#define live (*current)").replace(
        "live.gdev = &dev;", "struct q6prm model = {0};\n\tcurrent = &model;\n\tlive.gdev = &dev;")

failed = []
for cc in ["gcc", "gcc-12", "gcc-14", "clang"]:
    if not shutil.which(cc):
        continue
    print(sp.check_output([cc,"--version"],text=True).splitlines()[0], flush=True)
    for version, body in [
            ("original", orig), ("context", alternative(orig)),
            ("assertions", orig.replace("assert(live.lock.held && !live.rx_lock && limit == 5*HZ && done == &live.done);",
                "assert(done == &live.done); assert(limit == 5*HZ); assert(!live.rx_lock); assert(live.lock.held);")),
            ("client", orig.replace("static int wait_for_completion_timeout(", "static __attribute__((noipa)) int wait_for_completion_timeout(")) if cc != "clang" else ("client", orig),
            ("two-phase", orig.replace("deliver(first);", "deliver(first); if (transport != 1) deliver(second);").replace("\tdeliver(second);","")),
            ("client-pointer", orig.replace("struct completion { int done; };", "struct completion { int done; void (*receive)(int); };").replace("deliver(second);", "done->receive(second);").replace("live.gdev = &dev;", "live.gdev = &dev; live.done.receive=deliver;")),
            ("wait-control",orig.replace("static int wait_for_completion_timeout(", "int wait_for_completion_timeout(")),
            ("two-checks",orig.replace(" && done == &live.done);", ");\n\tassert(done == &live.done);")),
            ("local-global",orig.replace("static struct q6prm live;", "struct q6prm live;"))]:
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
                    if version == "original" and opt == 2:
                        sp.run(["grep", "-n", "-B53", "-A3", "builtin_unreachable", td/"optimized"])
                failed.append(key)
print("Reproduction summary", failed, flush=True)
assert not any(version == "context" for _, version, _ in failed)
