#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Offline, allowlisted summary of houji audio startup logs. Python 3.8+."""
import argparse
import io
import re
import sys
import zipfile
import zlib
from contextlib import contextmanager
from pathlib import Path

MAX_BYTES = 768 * 1024 * 1024
MAX_LINE = 65536
MAX_ROWS = 96
HEADER = re.compile(r"^\s*-{5,}\s+(.+?)\s+-{5,}\s*$")
OLD = re.compile(r"\b(?:last[ _-]*(?:kmsg|logcat|kernel|boot)|pstore|kpanic|"
                 r"console-ramoops|dmesg-ramoops|previous boot|SYSTEM_LAST_KMSG)\b", re.I)
TAG = re.compile(r"\bHOUJI_AUDIO[\s:]+(probe|bind|missing|nvmem|dt|model)\b")
FIELD = re.compile(r"(?:^|\s)([a-zA-Z][a-zA-Z0-9_.-]*)=")
KEEP = set("dev node ret links stage kind link name dai index cell provider wsa_ret "
           "wsa codecs names model sku routes prop present bytes".split())
PRIVATE = re.compile(r"@[^\s/]*\.|(?:[0-9a-f]{2}:){5}[0-9a-f]{2}|\d{1,3}(?:\.\d{1,3}){3}|"
                     r"\d{9}|[a-f0-9]{13}|serial|imei|meid|iccid|ssid|token|password|"
                     r"/(?:data|storage|mnt|sdcard|proc|sys|home|private|users)(?:/|$)", re.I)
PROPS = {"sys.boot_completed", "init.svc.bootanim", "init.svc.audioserver",
         "init.svc.vendor.audio-hal", "init.svc.vendor.audio-hal-aidl"}
PROP = re.compile(r"^\s*(?:\[([\w.-]+)\]:\s*\[([\w-]*)\]|([\w.-]+)\s*=\s*([\w-]*))\s*$")
MODULE = re.compile(r"\b(?:cfg80211|btpower|rfkill|btfmcodec|bt_fm_slim|bt_fm_swr|btfm_slim_codec|nvmem[-_]qcom[-_]spmi[-_]sdam|qcom[-_]spmi[-_]sdam|"
                    r"pineapple[-_]asoc[-_]snd|snd[-_]soc[-_][\w-]+|"
                    r"q6apm|q6prm|q6afe|audio[-_]prm|wsa\d{2,4}|wcd\d{2,4})\b", re.I)
RULES = [(re.compile(pattern, re.I), label) for pattern, label in (
    (r"\brfkill: exports protected symbol rfkill_alloc\b", "rfkill protected export rejected"),
    (r"\bWCN BT support present\b", "WCN BT link selected"),
    (r"spf_core_platform:sound: deferred probe pending", "ASoC sound deferred probe pending"),
    (r"\bAPM is up\b", "APM up"),
    (r"\bQ6 is up\b", "Q6 up"),
    (r"\b(?:WCD9395|wcd939x)[^\n]{0,90}\bbound\b", "WCD939x binding message"),
    (r"\bAGM:.*Not found any SND card online", "AGM no online card"),
    (r"\bAGM:.*agm_init:.*failed with -5\b", "AGM init failed -5"),
    (r"\bSTHAL:.*failed to load audio hal, status = -22\b", "STHAL audio HAL init failed -22"),
    (r"\bno soundcards found", "ALSA no soundcards"),
    (r"\b(?:alsa|asoc|sound|snd|audio).{0,200}\b(?:registered|added) (?:sound )?card\b|"
     r"\b(?:sound ?card|alsa card)\b.{0,200}\b(?:registered|probed successfully)\b", "ALSA registration message"),
    (r"failed to get nvmem cell", "ASoC failed to get nvmem cell"),
    (r"msm_asoc_machine_probe.*fail", "ASoC machine probe failed"),
    (r"msm_asoc_machine_probe.*success", "ASoC machine probe success"),
    (r"\b(?:audio|asoc|snd|wsa).{0,200}(?:defer(?:red)? probe|probe deferred)", "audio probe deferred"),
    (r"media\.audio_policy", "media.audio_policy mentioned"),
    (r"AudioProductStrategy\.native_list_audio_product_strategies", "AudioProductStrategy.native_list_audio_product_strategies"),
    (r"AudioSystem\.setRttEnabled", "AudioSystem.setRttEnabled"),
    (r"watchdog.{0,500}(?:AudioService|audio_policy)", "Watchdog AudioService/audio_policy"),
    (r"watchdog.{0,200}killing system process", "Watchdog killing system process"),
)]
WSA = re.compile(r"unexpected number of WSAs(?:,\s*wsa_max_devs:\s*(-?\d{1,4})\b)?", re.I)
LOAD_ERR = re.compile(r"unknown symbol|disagrees about version|invalid module format|"
                      r"version magic|module verification failed|failed to load|failed to insmod", re.I)


@contextmanager
def read_text(path):
    """Read only the main bugreport stream; never extract any ZIP entries to disk."""
    if not zipfile.is_zipfile(path):
        if path.suffix.lower() == ".zip" or path.stat().st_size > MAX_BYTES:
            raise ValueError()
        with path.open("rb") as raw:
            yield raw
        return
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        if "main_entry.txt" in names:
            if names.count("main_entry.txt") != 1 or z.getinfo("main_entry.txt").file_size > 4096:
                raise ValueError()
            name = z.read("main_entry.txt").decode("utf-8-sig").strip()
            if names.count(name) != 1 or not name.lower().endswith(".txt") or "/" in name or "\\" in name:
                raise ValueError()
        else:
            name, = [n for n in names if re.fullmatch(r"bugreport(?:[-_][^/\\]*)?\.txt", n, re.I)]
        if z.getinfo(name).file_size > MAX_BYTES:
            raise ValueError()
        with z.open(name) as raw:
            yield raw


def section(title):
    if OLD.search(title) or re.search(r"\s-L\b|--last\b", title):
        return "history"
    title = title.upper()
    if title.startswith(("KERNEL LOG", "DMESG", "SYSTEM PROPERTIES")):
        return "report-current"
    if title.startswith(("SYSTEM LOG", "MAIN LOG", "EVENT LOG", "LOGCAT")):
        return "report-logcat"
    return "unknown"


def diagnostic(line, match):
    # Preserve known multi-word DT/audio fields. Never print prefixes or arbitrary tails.
    body = line[match.end():]
    keys = list(FIELD.finditer(body))
    out = ["HOUJI_AUDIO", match[1]]
    for i, m in enumerate(keys):
        key = m[1]
        if key not in KEEP:
            continue
        val = body[m.end():keys[i + 1].start() if i + 1 < len(keys) else None].strip()
        if (not re.fullmatch(r"[\w .,:/@+()#\[\]-]{1,112}", val, re.ASCII)
                or PRIVATE.search(val) or re.search(r"@(?![0-9a-fA-F]{1,12}(?:[,/ ]|$))", val)):
            val = "<filtered>"
        out.append(key + "=" + val)
    return " ".join(out)[:480]


def event(line):
    if re.search(r"\bHOUJI_AUDIO[\s:]+trace=1\b", line):
        return "HOUJI_AUDIO trace=1"
    tag = TAG.search(line)
    if tag:
        return diagnostic(line, tag)
    if re.fullmatch(r"\s*sys\.boot_completed\s*=\s*\(empty\)\s*", line):
        return "sys.boot_completed=<empty>"
    missing = re.search(r"\b(btpower|cfg80211): Unknown symbol (rfkill_[a-z_]{1,40}) \(err -2\)", line)
    if missing and missing[2] in {"rfkill_alloc", "rfkill_init_sw_state", "rfkill_destroy",
                                 "rfkill_unregister", "rfkill_register", "rfkill_blocked",
                                 "rfkill_set_hw_state_reason", "rfkill_resume_polling"}:
        return missing[1] + " missing " + missing[2] + " (-2)"
    prop = PROP.match(line)
    if prop:
        key, val = prop.groups()[:2] if prop[1] else prop.groups()[2:]
        if key in PROPS and val in {"", "0", "1", "running", "stopped", "stopping", "restarting"}:
            return key + "=" + (val or "<empty>")
        return None
    wsa = WSA.search(line)
    if wsa:
        return "unexpected number of WSAs, wsa_max_devs=" + (wsa[1] or "?")
    if re.fullmatch(r"\s*Service media\.audio_policy:\s*found\s*", line, re.I):
        return "media.audio_policy found"
    if re.search(r"\brfkill\.ko\b.{0,100}permission denied", line, re.I):
        return "rfkill module permission denied"
    error = LOAD_ERR.search(line)
    if error:
        module = MODULE.search(line)
        if module:
            name = module[0]
            if PRIVATE.search(name) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,55}", name):
                name = "<filtered>"
            return "audio/nvmem module=" + name + " " + error[0].lower()
    for regex, label in RULES:
        if regex.search(line):
            if label.startswith("media.audio_policy") and re.search(
                    r"waited for|waiting|timeout|timed out|not found|does not exist|not registered|failed to find|cannot find", line, re.I):
                return "media.audio_policy unavailable/wait"
            return ("Watchdog " if "Watchdog" in line and label.startswith("Audio") else "") + label
    return None


def summarize(raw):
    stream = io.BufferedReader(raw)
    enc = "utf-16" if stream.peek(2)[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    rows, mode, line_no, omitted, alsa = {}, "unknown", 0, 0, 0
    with io.TextIOWrapper(stream, encoding=enc, errors="replace") as f:
        while True:
            line = f.readline(MAX_LINE + 1)
            if not line:
                break
            line_no += 1
            if len(line) > MAX_LINE:
                while line and not line.endswith("\n"):
                    line = f.readline(MAX_LINE + 1)
                omitted += 1
                continue
            header = HEADER.match(line) if len(line) < 1024 else None
            if header:
                mode, alsa = section(header[1]), 0
                continue
            if "ALSA device list:" in line:
                alsa = line_no + 12
            card = re.search(r"#([0-9]{1,2}):\s+\S", line) if line_no <= alsa else None
            lower = line.lower()
            if lower.lstrip().startswith(("last kmsg", "last_kmsg", "pstore", "/sys/fs/pstore/",
                                          "/proc/last_kmsg", "system_last_kmsg", "kpanic")):
                mode, alsa = "history", 0
            if not card and not any(t in lower for t in
                                    ("audio", "watchdog", "wsa", "wcd", "nvmem", "alsa", "asoc",
                                     "sound", "snd", "bootanim", "boot_completed", "sdam", "q6", "rfkill",
                                     "btfm", "bt_fm", "btpower", "cfg80211", "apm is up", "agm:", "sthal:")):
                continue
            msg = "ALSA listed card #" + card[1] if card else event(line)
            if not msg:
                continue
            origin = "history" if OLD.search(line) else mode
            key = (origin, msg)
            if key in rows:
                rows[key][1] += 1
            elif len(rows) < MAX_ROWS:
                rows[key] = [line_no, 1]
            else:
                omitted += 1
    for (origin, msg), (first, count) in rows.items():
        print(f"[{origin}] L{first} x{count} {msg}")
    print(f"unique={len(rows)} skipped_or_over_limit={omitted}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="one bugreport ZIP, main TXT or logcat TXT")
    args = parser.parse_args()
    try:
        with read_text(args.report) as raw:
            summarize(raw)
    except (OSError, ValueError, RuntimeError, EOFError, zipfile.BadZipFile, zlib.error):
        print("Cannot read one main report. Check ZIP, encoding or 768 MiB limit.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
