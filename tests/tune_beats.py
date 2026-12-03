import sys, numpy as np, collections, itertools
sys.path.insert(0, '.'); sys.path.insert(0, 'tests')
from synth import make_track
from glowbeat.analysis import BeatAnalyzer
tracks = [make_track(bpm=b, seed=s) for b in (90,120,128,150,174) for s in (1,2)]
def run(mw, k, gate, hl):
    BeatAnalyzer.MID_WEIGHT, BeatAnalyzer.K_STD, BeatAnalyzer.REF_GATE, BeatAnalyzer.REF_HALF_LIFE = mw, k, gate, hl
    R=F=K=0; brk=0
    for x,kicks in tracks:
        a = BeatAnalyzer(48000); a.beats = collections.deque(maxlen=10000)
        for i in range(0, x.size, 441): a.feed(x[i:i+441])
        det = np.array([b[0] for b in a.beats])
        R += sum(1 for kk in kicks if det.size and np.min(np.abs(det-kk))<0.07)
        F += sum(1 for d in det if np.min(np.abs(kicks-d))>=0.07)
        brk += sum(1 for d in det if 8<=d<12)
        K += len(kicks)
    return R/K, F, brk
for args in itertools.product((0.0,0.1,0.25),(1.5,2.0),(0.3,0.45,0.6),(2.0,4.0)):
    r,f,b = run(*args)
    print(args, f"recall {r:.3f} false {f} breakdown {b}")
