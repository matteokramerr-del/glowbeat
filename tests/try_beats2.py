import sys, numpy as np, collections
sys.path.insert(0, '.'); sys.path.insert(0, 'tests')
from synth import make_track
from glowbeat.analysis import BeatAnalyzer
tp_s, fp_s = [], []
for bpm in (90, 120, 128, 150, 174):
    for seed in (1,2):
        x, kicks = make_track(bpm=bpm, seed=seed)
        a = BeatAnalyzer(48000); a.beats = collections.deque(maxlen=10000)
        for i in range(0, x.size, 441): a.feed(x[i:i+441])
        for t, s in a.beats:
            (tp_s if np.min(np.abs(kicks - t)) < 0.07 else fp_s).append(s)
print("true strengths  p10 %.2f median %.2f" % (np.percentile(tp_s,10), np.median(tp_s)))
print("false strengths p90 %.2f median %.2f n=%d" % (np.percentile(fp_s,90), np.median(fp_s), len(fp_s)))
