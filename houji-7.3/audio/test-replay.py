#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Regression: the userspace serial console can overtake deferred printk."""
from pathlib import Path
import runpy

validate = runpy.run_path(str(Path(__file__).with_name("replay.py")))["validate"]
graph = "[ 1] CI_GRAPH graphs=4 subgraphs=4 containers=4 modules=15"
card = "[ 2] CI_GRAPH card instantiated=1"
remove = "[ 3] CI_GRAPH removed"
pcm = ["[ 4] CI_PCM 00-00: MultiMedia1 Playback (*) :  : playback 1",
       "[ 5] CI_PCM 00-02: MultiMedia3 Capture (*) :  : capture 1", "[ 6] AUDIO_PCM registered"]
end = ["AUDIO_OK", "reboot: Power down"]
first = [graph, card, *pcm, remove]
second = [graph, *pcm, card, remove]
for seq in (first, second):
    validate("\n".join(first + seq + end))

for bad in (first[:-1], first[1:], first + [remove], [card, graph, *pcm, remove],
            [graph, card, *pcm[1:], remove], [graph, card, *pcm, *pcm, remove],
            [line.replace("00-00", "00-03") for line in first],
            first + ["ALSA: Control name 'abc' truncated to 'ab'"],
            first + ["fixture: module verification failed"], first + ["WARNING: error"],
            [graph, pcm[0] + card, *pcm[1:], remove],
            first + ["AUDIO_FAIL"], first + ["ASoC: route not found"]):
    try:
        validate("\n".join(first + bad + end))
    except ValueError:
        continue
    raise RuntimeError(bad)
print("PASS 2 console interleavings, rejected 13 invalid sequences")
