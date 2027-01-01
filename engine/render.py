"""Cut the pauses, apply the editing style, draw the captions, encode."""
import math, os, sys, wave
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import cv2
import numpy as np
from .media import ENCODERS, ROOT, Proc, UserError, encoder, out_fps, pcm

cv2.setNumThreads(1)  # frames are processed in parallel instead
SHAPES = {"9:16": (1080, 1920), "1:1": (1080, 1080), "16:9": (1920, 1080)}

STYLES = {
    "hype": dict(font="Anton", size=196, caps=True, color="FFFFFF", active="FFD91A", outline=11, shadow=5, words=3, chars=16,
                 pop=True, contrast=1.10, sat=1.22, tint=None, bar=((255, 217, 26), (255, 70, 60)), vignette=0),
    "clean": dict(font="Poppins", size=116, caps=False, color="FFFFFF", active="7CF5C4", outline=3, shadow=3, words=4, chars=22,
                  pop=False, contrast=1.03, sat=1.06, tint=None, bar=None, vignette=0),
    "cinematic": dict(font="Poppins Medium", size=86, caps=False, color="FFF4DF", active=None, outline=2, shadow=3, words=6,
                      chars=30, pop=False, contrast=1.08, sat=0.94, tint="teal", bar=None, vignette=0.5),
    "arcade": dict(font="Anton", size=186, caps=True, color="FFFFFF", active="36F1FF", outline=11, shadow=0, words=3, chars=16,
                   pop=True, contrast=1.10, sat=1.25, tint="violet", bar=((54, 241, 255), (255, 60, 210)), vignette=0.3,
                   outline_color="3A0A6B"),
    "retro": dict(font="Anonymous Pro", bold=True, size=112, caps=True, color="FFF6D8", active="FFB02E", outline=5, shadow=5, words=3,
                  chars=17, pop=False, contrast=0.90, sat=0.82, tint="tape", bar=None, vignette=0.45, grain=9, scan=True, bleed=5),
    "comic": dict(font="Comic Relief", bold=True, size=128, caps=True, color="FFFFFF", active="FFE014", outline=12, shadow=7, words=3,
                  chars=15, pop=True, contrast=1.14, sat=1.35, tint=None, bar=None, vignette=0, posterize=7, dots=True, tilt=4),
    "noir": dict(font="Cardo", italic=True, size=104, caps=False, color="F4F1EA", active=None, outline=2, shadow=4, words=5, chars=24,
                 pop=False, contrast=1.24, sat=0.0, tint=None, bar=None, vignette=0.75, grain=9),
    "dream": dict(font="Poppins Medium", size=98, caps=False, color="FFFFFF", active="FFC2E8", outline=4, shadow=0, words=4, chars=22,
                  pop=False, contrast=0.92, sat=1.05, tint="pastel", bar=None, vignette=0, bloom=0.6, outline_color="A2559B"),
    "spotlight": dict(font="Archivo Black", size=190, caps=True, color="FFFFFF", active="FFFFFF", outline=12, shadow=6, words=1, chars=8,
                      pop=True, contrast=1.06, sat=1.12, tint=None, bar=None, vignette=0.25, y=0.64,
                      cycle=("FFFFFF", "FFE14A", "FFFFFF", "5CF2A6", "FFFFFF", "FF7A6B")),
    "horror": dict(font="Anton", size=150, caps=True, color="E9E2DA", active="FF2A2A", outline=6, shadow=6, words=3, chars=18, pop=False,
                   contrast=1.16, sat=0.55, tint="sick", bar=None, vignette=0.95, grain=8, outline_color="1A0000"),
}


def dressed(opts):
    """The chosen style, with the person's own caption colors on top."""
    st, color, active = dict(STYLES[opts["style"]]), opts.get("color"), opts.get("active")
    if color or active:
        st["color"] = color or st["color"]
        if st.get("cycle"):  # one word at a time: take turns between the two colors
            st["cycle"] = (st["color"], active or st["color"])
        st["active"] = active or st["active"]
    return st


# ---------- timeline ----------

def frame_plan(segs, fps, total):
    """Kept spans -> whole-frame spans, so picture and sound are cut at exactly the same places."""
    out = []
    for g in segs:
        if g["keep"]:
            a, b = max(0, round(g["s"] * fps)), min(total, round(g["e"] * fps))
            if out and a <= out[-1][1]:
                out[-1][1] = max(b, out[-1][1])
            elif b - a >= 2:
                out.append([a, b])
    return out


def map_words(words, plan, fps):
    """Move words from source time to the shortened timeline."""
    out, pos = [], 0
    spans = []
    for a, b in plan:
        spans.append((a / fps, b / fps, pos / fps))
        pos += b - a
    for w in words:
        if not w["w"].strip():
            continue
        mid = (w["s"] + w["e"]) / 2
        near = min(spans, key=lambda s: max(s[0] - mid, mid - s[1], 0), default=None)
        if near is None or max(near[0] - mid, mid - near[1], 0) > 0.3:
            continue
        a, b, o = near
        s = min(max(w["s"], a), b - 0.05) - a + o
        e = min(max(w["e"], a), b) - a + o
        out.append(dict(s=s, e=max(e, s + 0.05), w=w["w"].strip()))
    out.sort(key=lambda w: w["s"])
    return out


def shots(plan, fps, words):
    """Output frames where the framing changes: at cuts, and every few seconds in long takes."""
    marks, pos, starts = [0], 0, [round(w["s"] * fps) for w in words]
    for a, b in plan:
        end = pos + b - a
        if pos - marks[-1] >= 0.7 * fps:
            marks.append(pos)
        while end - marks[-1] > 4.6 * fps:
            want = marks[-1] + 3.2 * fps
            near = min(starts, key=lambda s: abs(s - want), default=want)
            marks.append(int(near if abs(near - want) < fps else want))
        pos = end
    return marks


# ---------- sound ----------

def cut_audio(raw, plan, fps, out):
    x = np.memmap(raw, np.int16, "r").reshape(-1, 2) if os.path.getsize(raw) >= 4 else np.zeros((0, 2), np.int16)
    fade = 192  # 4 ms, so cuts never click
    ramp = np.linspace(0, 1, fade, dtype=np.float32)[:, None]
    level = []
    with wave.open(str(out), "wb") as f:
        f.setnchannels(2); f.setsampwidth(2); f.setframerate(48000)
        for a, b in plan:
            i, j = round(a * 48000 / fps), round(b * 48000 / fps)
            p = np.zeros((j - i, 2), np.float32)
            got = x[i:j]
            p[:len(got)] = got
            if len(p) > 2 * fade:
                p[:fade] *= ramp
                p[-fade:] *= ramp[::-1]
            f.writeframes(p.astype("<i2").tobytes())
            step = 48000 // fps
            q = p[:len(p) // step * step].reshape(-1, step * 2) / 32768
            level.append(20 * np.log10(np.sqrt((q * q).mean(1)) + 1e-5))
    return np.concatenate(level) if level else np.zeros(0)


def impacts(level, fps, n):
    """0..1 per frame: jumps up on sudden loud hits, then decays."""
    env = np.zeros(n, np.float32)
    if len(level) < fps:
        return env
    hot, last, back = np.percentile(level, 92), -9 * fps, max(2, int(0.25 * fps))
    for i in range(back, min(n, len(level))):
        if level[i] > hot and level[i] - level[i - back:i].min() > 9 and i - last > 1.4 * fps:
            last = i
            k = np.arange(min(n - i, int(0.5 * fps)))
            env[i:i + len(k)] = np.maximum(env[i:i + len(k)], np.exp(-k / (0.12 * fps)))
    return env


# ---------- captions ----------

def _t(s):
    c = max(0, round(s * 100))
    return f"{c // 360000}:{c // 6000 % 60:02}:{c // 100 % 60:02}.{c % 100:02}"


def _c(rgb):
    return f"&H{rgb[4:6]}{rgb[2:4]}{rgb[0:2]}&"


def write_ass(path, words, st, W, H, length):
    k = 1.0 if H >= 1900 else (0.8 if W == H else 0.75)
    size = round(st["size"] * k)
    y = round(H * (st.get("y", 0.71) if H > W else 0.84))
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: C,{st['font']},{size},{_c(st['color'])[:-1]},&H00FFFFFF,{_c(st.get('outline_color', '000000'))[:-1]},&H80000000,{-1 if st['font'] == 'Poppins' or st.get('bold') else 0},{-1 if st.get('italic') else 0},0,0,100,100,{1 if st['caps'] else 0},0,1,{st['outline'] * k:.1f},{st['shadow'] * k:.1f},5,{round(W * .07)},{round(W * .07)},0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    groups = []
    for w in words:
        g = groups[-1] if groups else None
        if (g and len(g) < st["words"] and w["s"] - g[-1]["e"] < 0.6 and g[-1]["w"][-1] not in ".!?"
                and sum(len(q["w"]) + 1 for q in g) + len(w["w"]) <= st["chars"]):
            g.append(w)
        else:
            groups.append([w])
    clean = lambda s: s.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", " ")
    lines = []
    for gi, g in enumerate(groups):
        limit = groups[gi + 1][0]["s"] if gi + 1 < len(groups) else length
        end = min(limit, g[-1]["e"] + 0.35)
        text = [clean(q["w"].upper() if st["caps"] else q["w"]) for q in g]
        longest = max(len(t) for t in text)
        fit = min(100, round(100 * st["chars"] * 1.05 / longest))
        turn = f"\\frz{st['tilt'] * (1 if gi % 2 else -1)}" if st.get("tilt") else ""
        lit = st["cycle"][gi % len(st["cycle"])] if st.get("cycle") else st["active"]
        base = f"\\pos({W // 2},{y}){turn}\\fscx{fit}\\fscy{fit}"
        if st["active"] is None:
            lines.append((g[0]["s"], end, "{" + base + "\\fad(140,90)}" + " ".join(text)))
            continue
        for i, q in enumerate(g):
            a = g[0]["s"] if i == 0 else q["s"]
            b = g[i + 1]["s"] if i + 1 < len(g) else end
            pre = base
            if i == 0 and st["pop"]:
                pre = f"\\pos({W // 2},{y}){turn}\\fscx{fit * .8:.0f}\\fscy{fit * .8:.0f}\\t(0,90,\\fscx{fit * 1.06:.0f}\\fscy{fit * 1.06:.0f})\\t(90,150,\\fscx{fit}\\fscy{fit})"
            body = " ".join(f"{{\\c{_c(lit)}}}{t}{{\\c{_c(st['color'])}}}" if n == i else t for n, t in enumerate(text))
            lines.append((a, b, "{" + pre + "}" + body))
    ev = "".join(f"Dialogue: 0,{_t(a)},{_t(b)},C,,0,0,0,,{t}\n" for a, b, t in lines if _t(b) > _t(a))
    Path(path).write_text(head + ev, encoding="utf-8")


# ---------- picture ----------

class Painter:
    def __init__(self, st_name, sw, sh, W, H, layout, focus, fps, n, marks, env):
        self.name, self.st = st_name, STYLES[st_name]
        self.sw, self.sh, self.W, self.H, self.fps, self.n, self.env = sw, sh, W, H, fps, n, env
        self.marks = marks
        self.shot = np.searchsorted(marks, np.arange(n), "right") - 1
        # which part of the source goes into which box of the output
        ar = sw / sh
        if layout == "fill" or abs(ar - W / H) < 0.02:
            box = (0, 0, W, H)
        elif layout == "big" and ar > W / H:
            bh = round(max(W / ar, min(H, W / min(ar, 1.0)))) if H > W else H
            bw = W if H > W else min(W, round(H * min(ar, 1.25)))
            box = ((W - bw) // 2, (H - bh) // 2, bw, bh)
        else:
            f = min(W / sw, H / sh)
            bw, bh = round(sw * f), round(sh * f)
            box = ((W - bw) // 2, (H - bh) // 2, bw, bh)
        self.box = box
        bx, by, bw, bh = box
        self.scale = max(bw / sw, bh / sh)
        vw, vh = bw / self.scale, bh / self.scale
        self.cx = vw / 2 + (sw - vw) * {"left": 0.0, "center": 0.5, "right": 1.0}[focus]
        self.cy = sh / 2
        self.full = box == (0, 0, W, H)
        # colour
        r = np.arange(256) / 255.0
        s = np.clip((r - 0.5) * self.st["contrast"] + 0.5, 0, 1)
        ch = [s, s, s]
        if self.st["tint"] == "teal":  # cool shadows, warm highlights
            ch = [s + 0.05 * s - 0.03 * (1 - s), s, s - 0.07 * s + 0.045 * (1 - s)]
        elif self.st["tint"] == "violet":
            ch = [s + 0.03 * (1 - s), s - 0.02 * (1 - s), s + 0.08 * (1 - s)]
        elif self.st["tint"] == "tape":  # faded blacks, warm
            ch = [0.07 + 0.92 * s, 0.05 + 0.90 * s, 0.09 + 0.80 * s]
        elif self.st["tint"] == "pastel":
            ch = [0.07 + 0.93 * s, 0.04 + 0.92 * s, 0.10 + 0.90 * s]
        elif self.st["tint"] == "sick":  # dark, cold green
            ch = [0.72 * s ** 1.15, 0.80 * s ** 1.1, 0.74 * s ** 1.1 + 0.015]
        if self.st.get("posterize"):
            q = self.st["posterize"]
            ch = [0.45 * c + 0.55 * np.round(c * q) / q for c in ch]
        self.lut = np.stack([np.clip(c, 0, 1) * 255 for c in ch], 1).round().astype(np.uint8)[None]
        a, L = self.st["sat"], np.array([0.2126, 0.7152, 0.0722])
        self.mat = (a * np.eye(3) + (1 - a) * np.tile(L, (3, 1))).astype(np.float32)
        self.vig = None
        if self.st["vignette"]:
            yy, xx = np.mgrid[-1:1:H * 1j, -1:1:W * 1j]
            v = 1 - self.st["vignette"] * np.clip((xx ** 2 + yy ** 2) / 2, 0, 1) ** 1.3
            self.vig = cv2.merge([(v * 255).astype(np.uint8)] * 3)
        if self.st.get("scan"):
            rows = np.where(np.arange(H) % 6 < 3, 255, 212).astype(np.uint8)[:, None, None]
            self.vig = cv2.multiply(self.vig, np.tile(rows, (1, W, 3)), scale=1 / 255)
        self.noise = []
        if self.st.get("grain"):
            rng, g = np.random.default_rng(4), self.st["grain"]
            for _ in range(8):
                a = np.clip(rng.normal(g * 2, g, (H // 2, W // 2)), 0, 255).astype(np.uint8)
                self.noise.append(cv2.merge([cv2.resize(a, (W, H), interpolation=cv2.INTER_LINEAR)] * 3))
            self.level = np.full((H, W, 3), g * 2, np.uint8)
        self.dots = None
        if self.st.get("dots"):  # printed-ink dots that grow in the shadows
            p = 12
            yy, xx = np.mgrid[:H, :W].astype(np.float32)
            u, v = (xx + yy) * 0.7071, (yy - xx) * 0.7071
            d = np.hypot(u % p - p / 2, v % p - p / 2) / (p / 2)
            self.dots = (np.clip(1 - d, 0, 1) * 150).astype(np.uint8)
        self.barimg = None
        if self.st["bar"]:
            c0, c1 = map(np.array, self.st["bar"])
            g = np.linspace(0, 1, W)[:, None]
            self.barimg = np.tile((c0 * (1 - g) + c1 * g).astype(np.uint8)[None], (max(10, H // 130), 1, 1))

    @staticmethod
    def split(im, d):
        r = im.copy()
        r[:, d:, 0] = im[:, :-d, 0]
        r[:, :-d, 2] = im[:, d:, 2]
        return r

    def motion(self, i):
        k = self.shot[i]
        t = (i - self.marks[k]) / self.fps
        odd, e, dx, dy = k % 2, float(self.env[i]), 0.0, 0.0
        if self.name == "hype":
            z = (1.15 if odd else 1.0) + 0.012 * t + 0.07 * e
            if k:
                z += 0.09 * max(0, 1 - t / 0.16) ** 3  # snap in on the cut
        elif self.name == "clean":
            z = 1.08 if odd else 1.0
        elif self.name == "cinematic":
            z = 1.02 + 0.018 * min(t, 6) if not odd else 1.13 - 0.018 * min(t, 6)
        elif self.name in ("noir", "dream"):
            z = 1.02 + 0.014 * min(t, 6) if not odd else 1.10 - 0.014 * min(t, 6)
        elif self.name == "retro":  # a hand-held camcorder
            z = (1.10 if odd else 1.03)
            dx, dy = 4 * math.sin(i / self.fps * 1.7), 3 * math.sin(i / self.fps * 2.3)
        elif self.name == "comic":
            z = (1.18 if odd else 1.0) + 0.08 * e
            if k:
                z += 0.14 * max(0, 1 - t / 0.2) ** 3
        elif self.name == "spotlight":
            z = (1.12 if odd else 1.0) + 0.05 * e
        elif self.name == "horror":  # creeps closer the whole time
            z = 1.03 + 0.03 * min(t, 6) + 0.05 * e
            dx = 14 * e * math.sin(i * 2.9) + 3 * math.sin(i / self.fps * 1.1)
            dy = 12 * e * math.cos(i * 3.7)
        else:
            z = (1.12 if odd else 1.0) + 0.05 * e
            dx, dy = 10 * e * math.sin(i * 2.4), 8 * e * math.cos(i * 3.1)
            if e > 0.05:
                z += 0.02
        return max(1.0, z), dx, dy

    def __call__(self, i, src):
        W, H, (bx, by, bw, bh) = self.W, self.H, self.box
        z, dx, dy = self.motion(i)
        s = self.scale * z
        vw, vh = bw / s, bh / s
        cx = min(max(self.cx + dx / s, vw / 2), self.sw - vw / 2)
        cy = min(max(self.cy - (self.sh - vh) * 0.08 + dy / s, vh / 2), self.sh - vh / 2)
        M = np.array([[s, 0, bw / 2 - cx * s], [0, s, bh / 2 - cy * s]], np.float64)
        fg = cv2.warpAffine(src, M, (bw, bh), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        if self.full:
            im = fg
        else:
            q = max(W / self.sw, H / self.sh)
            cw, chh = int(W / q), int(H / q)
            x0, y0 = (self.sw - cw) // 2, (self.sh - chh) // 2
            sm = cv2.resize(src[y0:y0 + chh, x0:x0 + cw], (W // 12, H // 12), interpolation=cv2.INTER_AREA)
            sm = cv2.convertScaleAbs(cv2.GaussianBlur(sm, (0, 0), 5), alpha=0.55)
            im = cv2.resize(sm, (W, H), interpolation=cv2.INTER_LINEAR)
            im[by:by + bh, bx:bx + bw] = fg
        if self.st["sat"] != 1:
            im = cv2.transform(im, self.mat)
        im = cv2.LUT(im, self.lut)
        if self.st.get("bloom"):  # highlights glow; done small because blur hides it
            g = cv2.resize(im, (W // 8, H // 8), interpolation=cv2.INTER_AREA)
            g = cv2.GaussianBlur(cv2.subtract(g, (95, 95, 95, 0)), (0, 0), 7)
            im = cv2.addWeighted(im, 1, cv2.resize(g, (W, H), interpolation=cv2.INTER_LINEAR), self.st["bloom"], 0)
        if self.dots is not None:
            ink = cv2.compare(cv2.cvtColor(im, cv2.COLOR_RGB2GRAY), self.dots, cv2.CMP_LT)
            cv2.copyTo(cv2.convertScaleAbs(im, alpha=0.35), ink, im)
        if self.st.get("bleed"):
            im = self.split(im, self.st["bleed"])
        if self.vig is not None:
            im = cv2.multiply(im, self.vig, scale=1 / 255)
        if self.noise:  # new grain every 1/24 s, like film
            im = cv2.subtract(cv2.add(im, self.noise[int(i / self.fps * 24) * 5 % 8]), self.level)
        k = self.shot[i]
        since = i - self.marks[k]
        if k and self.name == "arcade" and since < 0.13 * self.fps:  # colour split on the cut
            d = int(16 * (1 - since / (0.13 * self.fps))) + 2
            im = self.split(im, d)
        if k and self.name == "retro" and since < 0.2 * self.fps:  # tape tracking slip on the cut
            f = 1 - since / (0.2 * self.fps)
            y0, hh = int(H * (0.75 - 0.5 * f)), H // 9
            for n in range(6):
                a = y0 + n * hh // 6
                im[a:a + hh // 6] = np.roll(im[a:a + hh // 6], int(60 * f * math.sin(n * 2 + i)), axis=1)
        if k and self.name == "hype" and k % 3 == 0 and since < 0.12 * self.fps:  # soft, widely spaced flash
            a = 0.32 * (1 - since / (0.12 * self.fps))
            im = cv2.convertScaleAbs(im, alpha=1 - a, beta=255 * a)
        if self.barimg is not None:
            w, h = max(1, round(W * (i + 1) / self.n)), self.barimg.shape[0]
            im[H - h:] = im[H - h:] // 3
            im[H - h:, :w] = self.barimg[:, :w]
        return im


def render(media, info, clip, opts, folder, out, check=lambda: None, progress=lambda p: None):
    """clip: {start, end, segs, words}; segs and words use seconds from clip['start']."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    W, H = SHAPES[opts["shape"]]
    fps = out_fps(info["fps"])
    span = clip["end"] - clip["start"]
    plan = frame_plan(clip["segs"], fps, int(span * fps + 0.5))
    n = sum(b - a for a, b in plan)
    if n < 5:
        raise UserError("There's nothing left in this clip. Turn some of the cut parts back on.")
    words = map_words(clip["words"], plan, fps) if opts["captions"] else []
    raw, wav, ass = folder / "sound.raw", folder / "sound.wav", folder / "captions.ass"
    level = np.zeros(0)
    if info["audio"]:
        pcm(media, raw, 48000, 2, clip["start"], span, check)
        level = cut_audio(raw, plan, fps, wav)
        raw.unlink(missing_ok=True)
    st = dressed(opts)
    write_ass(ass, words, st, W, H, n / fps)
    marks = shots(plan, fps, words)
    # decode no larger than the output can use
    sw, sh = info["w"], info["h"]
    need = max(W / sw, H / sh) if opts["layout"] == "fill" else max(min(W / sw, H / sh), min(W, H) / min(sw, sh))
    f = min(1.0, need * 1.1)
    sw, sh = max(2, round(sw * f / 2) * 2), max(2, round(sh * f / 2) * 2)
    paint = Painter(opts["style"], sw, sh, W, H, opts["layout"], opts["focus"], fps, n, marks, impacts(level, fps, n))
    first = encoder()
    for enc in dict.fromkeys([first, "libx264"]):
        try:
            _encode(media, clip["start"], span, info, fps, plan, n, paint, sw, sh, W, H, ass, wav, enc, folder, out, check, progress)
            break
        except BrokenPipeError as e:
            print(e, file=sys.stderr)
            if enc == "libx264":
                raise UserError("The video couldn't be saved. Check that your drive isn't full, then try again.")
    wav.unlink(missing_ok=True)
    return dict(duration=n / fps, encoder=enc, removed=max(0.0, span - n / fps))


def _encode(media, start, span, info, fps, plan, n, paint, sw, sh, W, H, ass, wav, enc, folder, out, check, progress):
    cm = ":in_color_matrix=bt709" if info["h"] >= 720 else ""
    dec = Proc(["-nostdin", "-ss", f"{start:.4f}", "-t", f"{span:.4f}", "-i", media, "-map", "0:v:0", "-an", "-sn",
                "-vf", f"fps={fps}:start_time=0,scale={sw}:{sh}:flags=bicubic{cm},setsar=1", "-pix_fmt", "rgb24",
                "-f", "rawvideo", "-"], stdout=subprocess.PIPE, bufsize=1 << 20)
    # relative paths: Windows drive letters break ffmpeg's filter syntax
    fonts = os.path.relpath(ROOT / "fonts", folder).replace("\\", "/")
    tmp = Path(out).with_suffix(".part.mp4").resolve()
    a = ["-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", fps, "-i", "pipe:0"]
    if info["audio"]:
        a += ["-i", wav.name]
    a += ["-vf", f"ass={ass.name}:fontsdir='{fonts}',scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-map", "0:v"]
    if info["audio"]:
        a += ["-map", "1:a", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", "48000", "-c:a", "aac", "-b:a", "192k"]
    a += ["-c:v", enc, *ENCODERS[enc], "-g", fps * 2, "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
          "-color_range", "tv", "-t", f"{n / fps:.4f}", "-movflags", "+faststart", tmp]
    e = Proc(a, cwd=folder, stdin=subprocess.PIPE, bufsize=0)
    workers = min(8, max(2, (os.cpu_count() or 4) - 1))
    size, jobs, pool, ok = sw * sh * 3, deque(), ThreadPoolExecutor(workers), False

    def put(im):
        mv = memoryview(im).cast("B")
        try:
            while len(mv):
                mv = mv[e.p.stdin.write(mv):]
        except OSError:
            e.p.wait()
            raise BrokenPipeError(f"{enc} stopped: " + e.tail())

    try:
        idx = k = seg = 0
        frame = None
        while k < n:
            buf = dec.p.stdout.read(size)
            if len(buf) == size:
                frame = np.frombuffer(buf, np.uint8).reshape(sh, sw, 3)
            elif frame is None:
                print(dec.tail(), file=sys.stderr)
                raise UserError("The picture in that video couldn't be read.")
            # past the last picture the final frame is held, so sound never loses its place
            while seg < len(plan) and idx >= plan[seg][1]:
                seg += 1
            if seg < len(plan) and idx >= plan[seg][0]:
                jobs.append(pool.submit(paint, k, frame))
                k += 1
            idx += 1
            if len(jobs) >= workers * 2:
                put(np.ascontiguousarray(jobs.popleft().result()))
            if k % 10 == 0:
                check()
                progress(k / n)
        while jobs:
            put(np.ascontiguousarray(jobs.popleft().result()))
        e.p.stdin.close()
        if e.p.wait():
            raise BrokenPipeError(f"{enc} failed: " + e.tail())
        ok = True
    finally:
        for j in jobs:
            j.cancel()
        pool.shutdown(wait=True)
        dec.kill()
        e.kill()
        if not ok:
            tmp.unlink(missing_ok=True)
    os.replace(tmp, out)
    progress(1.0)
