"""片段里的每一项都必须在最终 .config 中生效；一次列出全部丢失项。"""
import re, sys
def load(p):
    d = {}
    for l in open(p, encoding='utf-8'):
        if m := re.match(r'(CONFIG_\w+)=(.*)', l.strip()): d[m[1]] = m[2]
        elif m := re.match(r'# (CONFIG_\w+) is not set', l.strip()): d[m[1]] = 'n'
    return d
want, have = load(sys.argv[1]), load(sys.argv[2])
bad = [(k, v, have.get(k, 'n')) for k, v in want.items() if have.get(k, 'n') != v and not (v == 'm' and have.get(k) == 'y')]
for k, v, h in bad: print(f'::error::{k}: 需要 {v}，实际 {h}')
print(f'检查 {len(want)} 项，{len(bad)} 项未生效'); sys.exit(bool(bad))
