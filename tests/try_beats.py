import sys, numpy as np
sys.path.insert(0, '/home/claude/glowbeat_project'); sys.path.insert(0, '/home/claude/glowbeat_project/tests')
from synth import make_track
from glowbeat.analysis import BeatAnalyzer
for bpm in (90, 120, 128, 150, 174):
    x, kicks = make_track(bpm=bpm)
    a = BeatAnalyzer(48000)
    blk = 480
    levels = []
    for i in range(0, x.size, blk):
        a.feed(x[i:i+blk]); levels.append((a.stream_time, a.level, a.bass))
    det = np.array([b[0] for b in a.beats] if len(a.beats) < 64 else [])
    # beats deque capped; recompute with large deque
    a = BeatAnalyzer(48000); a.beats = __import__('collections').deque(maxlen=10000)
    for i in range(0, x.size, blk): a.feed(x[i:i+blk])
    det = np.array([b[0] for b in a.beats])
    tol = 0.07
    hit = sum(1 for k in kicks if det.size and np.min(np.abs(det - k)) < tol)
    fp = sum(1 for d in det if np.min(np.abs(kicks - d)) >= tol)
    lat = [np.min(np.abs(det - k)) for k in kicks if det.size and np.min(np.abs(det - k)) < tol]
    print(f"bpm {bpm}: kicks {len(kicks)} detected {len(det)} recall {hit/len(kicks):.2f} false {fp} mean_offset {np.mean(lat)*1000:.0f}ms")
    # false positives in breakdown
    brk = [d for d in det if 8.0 <= d < 12.0]
    print("   in breakdown:", len(brk), " quiet part detections:", sum(1 for d in det if d >= 16))
