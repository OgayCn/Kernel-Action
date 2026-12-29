"""核对设备树是否覆盖真机固件的全部保留内存。用法：check-reserved.py <dtb> <真机内存表>"""
import struct,re,sys
b=open(sys.argv[1],'rb').read(); _,_,so,sto=struct.unpack_from('>4I',b)
p=so; path=[]; props={}
while True:
    t,=struct.unpack_from('>I',b,p); p+=4
    if t==1:
        e=b.index(b'\0',p); path.append(b[p:e].decode()); p=(e+4)&~3; props['/'.join(path)]={}
    elif t==2: path.pop()
    elif t==3:
        n,o=struct.unpack_from('>2I',b,p); p+=8; k=b[sto+o:b.index(b'\0',sto+o)].decode(); props['/'.join(path)][k]=b[p:p+n]; p=(p+n+3)&~3
    elif t==9: break
L=[]
for k,v in props.items():
    if re.fullmatch(r'/reserved-memory/[^/]+',k) and 'reg' in v:
        for i in range(0,len(v['reg']),16):
            a,s=struct.unpack_from('>2Q',v['reg'],i)
            if s: L.append((a,a+s,k.split('/')[-1],'no-map' in v,'reusable' in v))
L.sort()
F=[]
for l in open(sys.argv[2],encoding='utf-8'):
    m=re.match(r'(\S+?)/?\s+([0-9a-f]{32,})\s*(no-map)?',l.strip())
    if m:
        for i in range(0,len(m[2]),32):
            a,s=int(m[2][i:i+16],16),int(m[2][i+16:i+32],16)
            if s: F.append((a,a+s,m[1],bool(m[3])))
F.sort(); print('phone regions',len(F),'| our regions',len(L))
print('== 未覆盖的固件内存'); bad=0
for a,e,n,nm in F:
    c=a; gaps=[]
    for x,y,*_ in L:
        if y<=c or x>=e: continue
        if x>c: gaps.append((c,x))
        c=max(c,y)
    if c<e: gaps.append((c,e))
    bad+=len(gaps)
    for g in gaps: print(f'  {n} {a:#x}-{e:#x} no-map={nm} GAP {g[0]:#x}-{g[1]:#x} ({(g[1]-g[0])>>10} KiB)')
assert len(F)>=30 and L,'内存表解析异常'
print(f'{bad} 处缺口'); sys.exit(bad>0)
