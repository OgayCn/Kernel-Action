# SPDX-License-Identifier: GPL-2.0-only
# Emit only fixed labels. Never pass kernel or Android log text through.
function mark(label) {
    if (!seen[label]++)
        print label
}
{
    i = index($0, "HOUJI-NATIVE: ")
    if (i) {
        s = substr($0, i+length("HOUJI-NATIVE: "))
        if (s ~ /^(preparing|prepared|attempt|protected|display-registered|gpu-registered|ready|handoff|prior-dmesg|prior-attempt|prior-unreadable|prerequisites|no-request|storage-failed|display-failed|gpu-failed|storage-changed|mount-failed|cleanup-failed|exec-failed|stopped|observe-unavailable|touch-passive-unavailable)$/)
            mark("stage=" s)
        if (s ~ /^HOUJI-OBSERVE: drm=(registered|unknown) panel=(connected|disconnected|unknown) enabled=(enabled|disabled|unknown) gpu=(registered|unknown) gmu=(bound|unknown) heap=(registered|unknown)$/)
            mark(substr(s, length("HOUJI-OBSERVE: ")+1))
        if (s ~ /^HOUJI-OBSERVE: counters=(matching|quiet|different|exception|unknown)$/)
            mark(substr(s, length("HOUJI-OBSERVE: ")+1))
        if (s ~ /^HOUJI-TOUCH: passive bound=(yes|no|unknown) input=(yes|no|unknown) c0=(yes|no|unknown) native_11=(yes|no|unknown) errors=(yes|no|unknown)$/)
            mark(substr(s, length("HOUJI-TOUCH: ")+1))
        next
    }
    # Coarse hints only, never an assertion that the corresponding service ran.
    if (/Kernel panic - not syncing:/) mark("mention=panic")
    if (/Internal error: Oops:|BUG: unable to handle/) mark("mention=oops")
    if (/init: init first stage started/) mark("mention=first-stage")
    if (/init: init second stage started/) mark("mention=second-stage")
    if (/init: .*vendor\.all\.modules\.ready/) mark("mention=module-property")
    if (/init: .*vendor\.modprobe/) mark("mention=vendor-modprobe")
    if (/init: .*vendor\.qti\.hardware\.display\.allocator/) mark("mention=allocator")
    if (/init: .*vendor\.qti\.hardware\.display\.composer/) mark("mention=composer")
    if (/init: .*surfaceflinger/) mark("mention=surfaceflinger")
    if (/init: .*bootanim/) mark("mention=bootanim")
    if (/Direct firmware load for (gen70900_sqe\.fw|gmu_gen70900\.bin|gen70900_zap\.mbn) failed/) mark("mention=direct-firmware-miss")
    if (/kgsl.*(failed|timed out|timeout)/) mark("mention=gpu-error")
    if (/msm_drm.*(failed|timed out|timeout)/) mark("mention=display-error")
}
