# SPDX-License-Identifier: MIT
"""Synthetic, local-only checks; no real logs are used."""
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

here = Path(__file__).resolve().parent
sample = """Build fingerprint: secret-1234
[ro.serialno]: [THIS_IS_PRIVATE]
--------- beginning of main
HOUJI_AUDIO probe node=/soc/foo ret=-90
------ LAST KMSG (/sys/fs/pstore/console-ramoops-0) ------
[    3.234][T42] HOUJI_AUDIO trace=1
[    3.235][T42] HOUJI_AUDIO bind stage=prelinks ret=-517
[    3.246][T42] HOUJI_AUDIO bind stage=prelinks ret=-517
------ KERNEL LOG (logcat -b kernel -d) ------
[    0.001] HOUJI_AUDIO trace=1
[    3.123] HOUJI_AUDIO dt node=/soc/spf_core_platform/sound wsa_ret=0 wsa=0 codecs=9 names=8 model=1 sku=0 routes=3
[    3.124] HOUJI_AUDIO model prop=qcom,model ret=0 present=1
[    3.125] HOUJI_AUDIO nvmem node=/soc/foo stage=name index=-22 ret=-2
[    3.126] HOUJI_AUDIO nvmem stage=provider cell=/soc@0/pmic@b100000/sdam@bed00/sku@48 provider=/soc@0/pmic@b100000/sdam@bed00 ret=-517
[    3.127] HOUJI_AUDIO nvmem stage=read bytes=2 ret=0
[   10.321] HOUJI_AUDIO missing kind=codec link=Primary Bus Audio name=TX Codec node=/soc/sound@0 dai=TX AUDIO ret=-517
[   10.322] HOUJI_AUDIO probe dev=card node=/soc/foo ret=0
[   10.323] HOUJI_AUDIO bind stage=registered ret=0
[   10.324] ALSA device list:
[   10.325]  #0: name-not-needed
[   10.326] No soundcards found
[   10.327] msm_asoc_parse_soundcard_name: FAILED to get nvmem cell
[   10.328] pineapple-asoc-snd populate_snd_card_dailinks: Unexpected number of WSAs, wsa_max_devs: 0
[   10.329] <msm_asoc_machine_probe>: X, failed.
[   10.330] nvmem_qcom_spmi_sdam: disagrees about version of symbol THIS_IS_PRIVATE
------ SYSTEM PROPERTIES ------
[init.svc.bootanim]: [running]
[sys.boot_completed]: []
init.svc.audioserver=restarting
init.svc.vendor.audio-hal=stopped
[ro.serialno]: [THIS_IS_PRIVATE]
[init.svc.bootanim]: [THIS_IS_PRIVATE]
------ SYSTEM LOG (logcat -b system -d) ------
User THIS_IS_PRIVATE@domain.org on device 000: HOUJI_AUDIO missing kind=codec name=this_is_private@domain.org node=/data/user/77/THIS_IS_PRIVATE link=123456789012345 dai=00:aa:bb:cc:dd:ee serial=THIS_IS_PRIVATE
Service media.audio_policy: found
ServiceManager: Waiting for service media.audio_policy
ServiceManager: Watchdog: *** WATCHDOG KILLING SYSTEM PROCESS: AudioService
Watchdog: AudioProductStrategy.native_list_audio_product_strategies()
Watchdog: AudioSystem.setRttEnabled()
rfkill: exports protected symbol rfkill_alloc
modprobe: Failed to insmod '/system_dlkm/THIS_IS_PRIVATE/rfkill.ko': Permission denied
btpower: Unknown symbol rfkill_alloc (err -2)
cfg80211: Unknown symbol rfkill_register (err -2)
pineapple-asoc-snd: WCN BT support present
platform soc:spf_core_platform:sound: deferred probe pending
AGM: device: Not found any SND card online
AGM: API: agm_init: 128: Session_obj_init failed with -5
STHAL: SoundTriggerDevice: Init: 504: failed to load audio hal, status = -22
Waited for media.audio_policy exit, total retry 300
sys.boot_completed = (empty)
------ DUMP OF SERVICE DROPBOX ------
HOUJI_AUDIO probe node=/soc/foo ret=-41
------ KERNEL LOG (logcat -L -b kernel) ------
HOUJI_AUDIO probe node=/soc/foo ret=-42
------ PSTORE ------
HOUJI_AUDIO probe node=/soc/foo ret=-43
"""
def run(path, ok=True):
    test = subprocess.run([sys.executable, str(here / 'extract-audio.py'), str(path)],
                          capture_output=True, text=True, check=False, timeout=15)
    assert test.returncode == (0 if ok else 2), (test.stdout, test.stderr)
    for leak in ('this_is_private', '123456789012345', '00:aa:bb:cc:dd:ee',
                 'name-not-needed', 'secret-1234', 'domain.org', 'ro.serialno', 'traceback'):
        assert leak not in (test.stdout + test.stderr).lower(), leak
    return test.stdout

with tempfile.TemporaryDirectory(dir=here) as d:
    root = Path(d)
    p = root / 'THIS_IS_PRIVATE.txt'
    p.write_bytes(sample.encode())
    expected = run(p)
    print(expected)
    for fragment in ('[unknown] L4 x1 HOUJI_AUDIO', '[history] L7 x2 HOUJI_AUDIO',
                     '[report-current] L10 x1 HOUJI_AUDIO trace=1', 'wsa_ret=0 wsa=0',
                     'stage=read bytes=2 ret=0', 'link=Primary Bus Audio name=TX Codec',
                     'node=/soc/sound@0 dai=TX AUDIO', 'cell=/soc@0/pmic@b100000/sdam@bed00/sku@48',
                     'ALSA listed card #0', 'ALSA no soundcards', 'disagrees about version',
                     'machine probe failed', 'ASoC failed to get nvmem cell', 'wsa_max_devs=0',
                     'init.svc.bootanim=running', 'sys.boot_completed=<empty>',
                     'Watchdog AudioService', 'media.audio_policy unavailable', 'media.audio_policy found',
                     'module=nvmem_qcom_spmi_sdam disagrees about version',
                     'AudioProductStrategy.native_list_audio_product_strategies', 'AudioSystem.setRttEnabled',
                     'ASoC sound deferred probe pending', 'rfkill protected export rejected',
                     'btpower missing rfkill_alloc (-2)', 'cfg80211 missing rfkill_register (-2)',
                     'rfkill module permission denied', 'AGM no online card', 'AGM init failed -5',
                     'STHAL audio HAL init failed -22', 'WCN BT link selected',
                     'x2 media.audio_policy unavailable/wait', 'stage=registered ret=0', 'name=<filtered> node=<filtered>'):
        assert fragment in expected, fragment
    for ret,status in [(-41,'unknown'),(-42,'history'),(-43,'history')]:
        assert any(f'ret={ret}' in row and row.startswith('['+status+']') for row in expected.splitlines())
    p.write_bytes(sample.encode('utf-16'))
    assert run(p)==expected
    q=root/'test.zip'
    with zipfile.ZipFile(q,'w',compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr('main_entry.txt','bugreport-houji-THIS_IS_PRIVATE.txt\n')
        z.writestr('bugreport-houji-THIS_IS_PRIVATE.txt',sample)
        z.writestr('FS/pstore/last_kmsg','HOUJI_AUDIO probe ret=-999')
        z.writestr('bugreport-wrong.txt','HOUJI_AUDIO probe ret=-999')
    assert run(q)==expected
    with zipfile.ZipFile(q,'w') as z:
        z.writestr('bugreport-houji.txt',sample)
        z.writestr('FS/bugreport-wrong.txt','HOUJI_AUDIO probe ret=-999')
    assert run(q)==expected
    with zipfile.ZipFile(q,'a') as z:
        z.writestr('bugreport-another.txt','HOUJI_AUDIO probe ret=-999')
    assert not run(q,False)
    with zipfile.ZipFile(q,'w') as z:
        z.writestr('main_entry.txt','../bugreport.txt')
        z.writestr('../bugreport.txt','HOUJI_AUDIO probe ret=-999')
    assert not run(q,False)
    q.write_bytes(b'not-a-zip')
    assert not run(q,False)
    p.write_text('HOUJI_AUDIO probe ret=-1000 '+'a'*80000+'\n'+
                 ''.join(f'HOUJI_AUDIO probe ret={i}\n' for i in range(130)))
    limited=run(p)
    assert 'unique=96 skipped_or_over_limit=35' in limited
    assert 'ret=-1000' not in limited
    p.write_text('audio user THIS_IS_PRIVATE\n')
    assert run(p)=='unique=0 skipped_or_over_limit=0\n'
    p.write_text('------ KERNEL LOG ------\n/sys/fs/pstore/console-ramoops-0\nHOUJI_AUDIO probe ret=-41\n')
    assert '[history] L3 x1 HOUJI_AUDIO probe ret=-41' in run(p)
    print('PASS: TXT / UTF-16 / ZIP / history / main stream / filters / limits')
