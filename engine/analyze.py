"""Find dead air, find the liveliest moments, and turn speech into timed words."""
import os
from functools import lru_cache
import numpy as np

SR = 16000
HOP = 800  # loudness is measured every 50 ms
TIGHT = {  # shortest pause that gets cut, breathing room kept before / after speech
    "relaxed": (0.80, 0.15, 0.28),
    "normal": (0.45, 0.10, 0.18),
    "tight": (0.25, 0.06, 0.10),
}


def loudness(x):
    n = len(x) // HOP
    out = np.empty(n, np.float32)
    for i in range(0, n, 4000):
        b = np.asarray(x[i * HOP:min(n, i + 4000) * HOP], np.float32).reshape(-1, HOP) / 32768
        out[i:i + len(b)] = np.sqrt((b * b).mean(1))
    return 20 * np.log10(out + 1e-5)


def _runs(mask):
    d = np.diff(np.concatenate([[0], mask.astype(np.int8), [0]]))
    return list(zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1)))


def merge(spans, gap):
    out = []
    for s, e in sorted(spans):
        if out and s - out[-1][1] < gap:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return out


def speech(x, check, progress):
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    opt = VadOptions(threshold=0.5, min_speech_duration_ms=120, min_silence_duration_ms=120, speech_pad_ms=0)
    out, step = [], SR * 120
    for i in range(0, len(x), step):
        check()
        part = np.asarray(x[i:i + step], np.float32) / 32768
        if len(part) >= 1600:
            out += [((i + t["start"]) / SR, (i + t["end"]) / SR) for t in get_speech_timestamps(part, opt)]
        progress(min(1.0, (i + step) / len(x)))
    return out


def keep_spans(x, db, tightness, keep_action, check=lambda: None, progress=lambda p: None):
    """Spans of time worth keeping: talking, plus loud action if asked for."""
    dur = len(x) / SR
    gap, pre, post = TIGHT[tightness]
    talk = speech(x, check, progress)
    t = lambda i: i * HOP / SR
    spans = list(talk)
    if sum(e - s for s, e in talk) < max(1.0, 0.02 * dur):
        # hardly anyone talks: go by volume alone
        top, floor = np.percentile(db, 95), np.percentile(db, 10)
        cut = max(top - 24, min(floor + 6, top - 6), -55)
        spans += [(t(a), t(b)) for a, b in _runs(db > cut)]
    elif keep_action:
        sm = np.convolve(db, np.ones(5) / 5, "same")
        inside = np.zeros(len(db), bool)
        for s, e in talk:
            inside[int(s * SR / HOP):int(e * SR / HOP) + 1] = True
        loud = np.percentile(db[inside], 60) if inside.any() else 0
        spans += [(t(a), t(b)) for a, b in _runs(sm > loud) if t(b - a) >= 0.3]
    padded = [(max(0, s - pre), min(dur, e + post)) for s, e in spans]
    # a gap counts as dead air if the pause, before breathing room was added, was longer than `gap`
    out = merge(padded, max(0.05, gap - pre - post))
    return [(s, e) for s, e in out if e - s >= 0.2]


def moments(db, keeps, count, max_len):
    """Pick the liveliest stretches. Each one is at most max_len seconds after the pauses are gone."""
    units = []
    for s, e in keeps:  # split long talking at its quietest points so clips can start and stop there
        while e - s > 8:
            a, b = int((s + 4) * SR / HOP), int((s + 8) * SR / HOP)
            c = (a + int(np.argmin(db[a:b]))) * HOP / SR if len(db[a:b]) else s + 6
            units.append((s, c))
            s = c
        units.append((s, e))
    total = sum(e - s for s, e in units)
    if not units or total <= max_len:
        return [(units[0][0], units[-1][1])] if units else []
    lev = np.concatenate([db[int(s * SR / HOP):int(e * SR / HOP) + 1] for s, e in units])
    mid, spread = np.median(lev), lev.std() + 1e-3
    heat = []
    for s, e in units:
        z = (db[int(s * SR / HOP):int(e * SR / HOP) + 1] - mid) / spread
        z = z if len(z) else np.zeros(1)
        heat.append(0.5 * z.mean() + 0.5 * np.sort(z)[-max(1, len(z) // 8):].mean() + 0.4 * z.std())
    cands = []
    for i in range(len(units)):
        kept = score = 0.0
        best = None
        for j in range(i, len(units)):
            s, e = units[j]
            if kept + e - s > max_len or e - units[i][0] > max_len * 4:
                break
            kept += e - s
            score += heat[j] * (e - s)
            after = units[j + 1][0] - e if j + 1 < len(units) else 2.0
            if kept >= 0.55 * max_len:
                v = after + 0.5 * kept / max_len  # prefer to end on a real pause
                if best is None or v > best[0]:
                    best = (v, j, score / kept, kept)
        if best:
            before = units[i][0] - units[i - 1][1] if i else 2.0
            _, j, avg, kept = best
            density = kept / (units[j][1] - units[i][0])
            cands.append((avg + 0.35 * heat[i] + 0.25 * min(before, 1.5) + 0.5 * density, units[i][0], units[j][1]))
    if not cands:  # talk so sparse that no window fills up: take the busiest single stretches
        cands = [(h, s, e) for h, (s, e) in zip(heat, units)]
    chosen = []
    for _, s, e in sorted(cands, reverse=True):
        if all(e <= a or s >= b for a, b in chosen):
            chosen.append((s, e))
            if len(chosen) == count:
                break
    return sorted(chosen)


@lru_cache(1)
def _model(size):
    from faster_whisper import WhisperModel
    from .media import ROOT
    # int8 on the CPU: this library can't use AMD cards
    return WhisperModel(size, device="cpu", compute_type="int8", cpu_threads=min(8, max(2, (os.cpu_count() or 4) // 2)),
                        download_root=str(ROOT / "models"))


def transcribe(x, size, check=lambda: None, progress=lambda p: None):
    """16 kHz int16 samples -> [{s, e, w}] in seconds."""
    audio = np.asarray(x, np.float32) / 32768
    segs, info = _model(size).transcribe(audio, word_timestamps=True, vad_filter=True, beam_size=5,
                                         condition_on_previous_text=False)
    out = []
    for sg in segs:
        check()
        for w in sg.words or []:
            if w.word.strip():
                out.append(dict(s=round(float(w.start), 3), e=round(float(w.end), 3), w=w.word.strip()))
        progress(min(1.0, sg.end / (len(audio) / SR)))
    return out
