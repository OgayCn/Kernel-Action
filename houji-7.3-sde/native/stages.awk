# SPDX-License-Identifier: GPL-2.0-only
# Emit only fixed labels. Never pass kernel or Android log text through.
function mark(label) {
    if (!seen[label]++)
        print label
}
# Android init exit codes and modprobe failures are independent evidence.
# Match whole records only. Do not export names, arguments, PIDs or timings.
function loader(line,   side,code) {
    if (length(line)>1024) return
    sub(/^<[0-7]>/,"",line)
    sub(/^\[ *[0-9]+\.[0-9]+\](\[ *[TC][0-9]+\])? +/,"",line)
    if (line ~ /^init: Service '(gki|vendor)\.modprobe' \(pid [1-9][0-9]*\) exited with status (0|[1-9][0-9]?[0-9]?)( (waiting|oneshot service) took [0-9]+\.[0-9]+ seconds( in background)?)?$/) {
        side=(line ~ /'gki\./ ? "system" : "vendor")
        sub(/^.*exited with status /,"",line)
        code=line+0
        if (code<=255) mark("loader=" side (code ? "-exit-nonzero" : "-exit-zero"))
    } else if (line ~ /^modprobe: Failed to insmod '\/(system_dlkm|vendor_dlkm|vendor)\/lib\/modules\/([A-Za-z0-9_+-][A-Za-z0-9_.+-]*\/)*[A-Za-z0-9_+-][A-Za-z0-9_.+-]*\.ko' with args '[^']*': .+$/) {
        side=(line ~ /^modprobe: Failed to insmod '\/system_dlkm\// ? "system" : "vendor")
        mark("loader=" side "-insmod-failed")
    } else if (line=="init: processing action (post-fs) from (/vendor/etc/init/hw/init.qti.kernel.rc:62)") {
        mark("loader=post-fs-action")
    } else if (line ~ /^init: Wait for property 'vendor\.all\.modules\.ready=1' took [0-9]+ms$/) {
        mark("loader=wait-returned")
    }
}
function n3(sample,   a,i,v,k,n) {
    if (length(sample)>175 || sample !~ /^fb=(1|32|256|1024|4096|16384) changed=[0-9]+ start=[0-9]+ wr=[0-9]+ done=[0-9]+ valid=[01] release=[0-9]+ retire=[0-9]+ flags=[0-9]+$/)
        return
    n=split(sample,a," ")
    if (n!=9) return
    for (i=1;i<=9;i++) {
        if (split(a[i],k,"=")!=2 || length(k[2])>10 || k[2] ~ /^0[0-9]/ || k[2]+0>4294967295) return
        v[i]=k[2]+0
    }
    if (v[2]>v[1] || v[9]>31 || (!v[6] && (v[7] || v[8]))) return
    if (!point[v[1]]++) mark("n3 " sample)
}
{
    if (/HOUJI-KGSL: first bringup OK$/) mark("kgsl-first-bringup=ok")
    if (/HOUJI-KGSL: first bringup FAILED$/) mark("kgsl-first-bringup=failed")
    if (/HOUJI-KGSL: first client OK$/) mark("kgsl-first-client=ok")
    if (/HOUJI-KGSL: first client FAILED$/) mark("kgsl-first-client=failed")
    pos=index($0, "HOUJI-N3: ")
    if (pos) {
        n3(substr($0, pos+length("HOUJI-N3: ")))
        next
    }
    i = index($0, "HOUJI-NATIVE: ")
    if (i) {
        s = substr($0, i+length("HOUJI-NATIVE: "))
        if (s ~ /^(preparing|prepared|attempt|protected|display-registered|gpu-registered|ready|handoff|prior-dmesg|prior-attempt|prior-unreadable|prerequisites|starter-unavailable|prompt-unavailable|no-request|storage-failed|display-failed|gpu-failed|storage-changed|mount-failed|cleanup-failed|exec-failed|stopped|observe-unavailable|touch-passive-unavailable)$/)
            mark("stage=" s)
        if (s ~ /^HOUJI-OBSERVE: drm=(registered|unknown) panel=(connected|disconnected|unknown) enabled=(enabled|disabled|unknown) gpu=(registered|unknown) gmu=(bound|unknown) heap=(registered|unknown)$/)
            mark(substr(s, length("HOUJI-OBSERVE: ")+1))
        if (s ~ /^HOUJI-OBSERVE: counters=(matching|quiet|different|exception|unknown)$/)
            mark(substr(s, length("HOUJI-OBSERVE: ")+1))
        if (s ~ /^HOUJI-OBSERVE: rm=(unknown aux=unknown client=unknown|registered aux=(unknown client=unknown|present client=(attached|unknown)))$/)
            mark(substr(s, length("HOUJI-OBSERVE: ")+1))
        if (s ~ /^HOUJI-OBSERVE: buffer=(unknown|node|attached) owner=(unknown|node|attached) invoke=(unknown|node|attached) invoke_class=(unknown|registered)$/)
            mark(substr(s, length("HOUJI-OBSERVE: ")+1))
        if (s ~ /^HOUJI-TOUCH: passive bound=(yes|no|unknown) input=(yes|no|unknown) c0=(yes|no|unknown) native_11=(yes|no|unknown) errors=(yes|no|unknown)$/)
            mark(substr(s, length("HOUJI-TOUCH: ")+1))
        next
    }
    # Coarse hints only, never an assertion that the corresponding service ran.
    if (/init: |modprobe: /) loader($0)
    if (/Kernel panic - not syncing:/) mark("mention=panic")
    if (/Internal error: Oops:|BUG: unable to handle/) mark("mention=oops")
    if (/init: init first stage started/) mark("mention=first-stage")
    if (/init: init second stage started/) mark("mention=second-stage")
    if (/init: .*vendor\.all\.modules\.ready/) mark("mention=module-property")
    if (/init: .*gki\.modprobe/) mark("mention=gki-modprobe")
    if (/init: .*vendor\.modprobe/) mark("mention=vendor-modprobe")
    if (/init: .*vendor\.qti\.hardware\.display\.allocator/) mark("mention=allocator")
    if (/init: .*vendor\.qti\.hardware\.display\.composer/) mark("mention=composer")
    if (/init: .*surfaceflinger/) mark("mention=surfaceflinger")
    if (/init: .*bootanim/) mark("mention=bootanim")
    if (/Direct firmware load for (gen70900_sqe\.fw|gmu_gen70900\.bin|gen70900_zap\.mbn) failed/) mark("mention=direct-firmware-miss")
    if (/kgsl.*(failed|timed out|timeout)/) mark("mention=gpu-error")
    if (/msm_drm.*(failed|timed out|timeout)/) mark("mention=display-error")
}
