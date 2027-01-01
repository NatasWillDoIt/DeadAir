"""One project = one video in, one or more finished shorts out."""
import json, queue, re, shutil, threading, time, traceback, uuid
from pathlib import Path
import numpy as np
from . import accounts, analyze, media, render
from .media import ROOT, Cancelled, UserError

WORK, OUT = ROOT / "work", ROOT / "My Shorts"
CHOICES = dict(style=list(render.STYLES), shape=list(render.SHAPES), layout=["big", "fit", "fill"],
               focus=["left", "center", "right"], tightness=list(analyze.TIGHT), mode=["auto", "whole", "moments"],
               model=["base", "small", "medium"])
DEFAULTS = dict(style="hype", shape="9:16", layout="big", focus="center", tightness="normal", mode="auto", model="small",
                captions=True, keep_action=True, count=3, max_len=45, color=None, active=None)
projects, jobs, lock = {}, queue.Queue(), threading.RLock()


def settings(d, base=DEFAULTS):
    s = dict(base)
    for k, v in (d or {}).items():
        if k in CHOICES and v in CHOICES[k]:
            s[k] = v
        elif k in ("color", "active"):  # None means the style's own color
            s[k] = v.upper() if isinstance(v, str) and re.fullmatch("[0-9A-Fa-f]{6}", v) else None
        elif k in ("captions", "keep_action"):
            s[k] = bool(v)
        elif k == "count":
            s[k] = min(10, max(1, int(v)))
        elif k == "max_len":
            s[k] = min(180, max(10, int(v)))
    return s


def public(p):
    return {k: v for k, v in p.items() if not k.startswith("_")}


def save(p):
    d = WORK / p["id"]
    if d.exists():
        t = d / "project.tmp"
        t.write_text(json.dumps(public(p)), encoding="utf-8")
        t.replace(d / "project.json")


def load():
    for f in WORK.glob("*/project.json"):
        try:
            p = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if p["status"] in ("queued", "working"):
            p.update(status="error", stage="", error="The app was closed before this finished. Start it again.")
        for c in p["clips"]:
            if c.get("share", {}).get("busy"):
                c["share"].update(busy=False, error="The app was closed during this. Check YouTube Studio before trying again.")
            if c["status"] != "done":
                c["status"] = "done" if c.get("file") and (OUT / c["file"]).exists() else "error"
        projects[p["id"]] = p


def create(opts, url=None, file=None, title="Video"):
    pid = uuid.uuid4().hex[:10]
    (WORK / pid).mkdir(parents=True)
    p = dict(id=pid, title=title, url=url, file=str(file) if file else None, created=time.time(), status="queued",
             stage="Waiting for its turn", pct=None, error="", note="", settings=opts, clips=[])
    projects[pid] = p
    save(p)
    jobs.put((p, None, None))
    return p


def cancel(p):
    p["_stop"] = True


def rerender(p, c, opts, segs, words):
    with lock:
        if c.get("share", {}).get("busy"):
            raise UserError("Wait until this clip has finished uploading.")
        if c["status"] in ("queued", "working"):
            raise UserError("This clip is already being made.")
        if len(segs) == len(c["segs"]):
            for g, on in zip(c["segs"], segs):
                g["keep"] = bool(on)
        if len(words) == len(c["words"]):
            for w, t in zip(c["words"], words):
                w["w"] = str(t)[:60]
        c.update(settings=opts, status="queued", pct=0, error="")
        p["_stop"] = False
    jobs.put((p, c, None))


def remove(p):
    cancel(p)
    projects.pop(p["id"], None)
    p["_gone"] = True
    if p["status"] not in ("working",) and all(c["status"] not in ("working",) for c in p["clips"]):
        shutil.rmtree(WORK / p["id"], ignore_errors=True)


def worker():
    while True:
        p, c, _ = jobs.get()
        try:
            if p.get("_gone"):
                continue
            if c is None:
                _guard(p, p, lambda: process(p))
            else:
                _guard(p, c, lambda: make(p, c))
        finally:
            if p.get("_gone"):
                shutil.rmtree(WORK / p["id"], ignore_errors=True)
            else:
                save(p)


def _guard(p, target, fn):
    try:
        fn()
    except Cancelled:
        target.update(status="cancelled", error="", stage="Stopped")
    except UserError as e:
        target.update(status="error", error=str(e), stage="")
    except Exception as e:
        traceback.print_exc()
        target.update(status="error", stage="", error=f"Something went wrong: {type(e).__name__}: {e}"[:300])
    if target.get("status") in ("cancelled", "error"):
        for c in p["clips"] if target is p else [target]:
            if c["status"] in ("queued", "working"):
                c["status"] = "cancelled"
            if target is c and c.get("file"):  # a failed remake leaves the earlier version usable
                c["status"] = "done"


def _tools(p):
    def check():
        if p.get("_stop"):
            raise Cancelled()

    def stage(text, pct=None):
        check()
        p.update(stage=text, pct=pct)

    return check, stage, lambda v: p.update(pct=v)


def listen(p, path, folder, check, stage, prog, info):
    """Decode the sound and find what to keep. -> samples, loudness, keep spans"""
    stage("Listening to the sound")
    raw = folder / "listen.raw"
    media.pcm(path, raw, analyze.SR, 1, check=check)
    if raw.stat().st_size < 3200:
        return None, None, None
    x = np.fromfile(raw, np.int16)
    raw.unlink(missing_ok=True)
    s = p["settings"]
    stage("Finding the dead air", 0)
    db = analyze.loudness(x)
    keeps = analyze.keep_spans(x, db, s["tightness"], s["keep_action"], check, prog)
    return x, db, keeps


def process(p):
    p.update(status="working", stage="Opening the video", error="", clips=[])
    s, folder = p["settings"], WORK / p["id"]
    check, stage, prog = _tools(p)
    source, remote = p["file"], None
    if p["url"]:
        stage("Opening the link")
        i = media.link_info(p["url"], folder, check)
        p["title"] = i["title"]
        if i["duration"] > 480 and s["mode"] != "whole":
            # long video: fetch the sound first, then only the parts that get used
            stage("Getting the sound (the picture comes later, only for the best parts)", 0)
            source = remote = media.link_audio(p["url"], folder, check, prog)
        else:
            stage("Downloading the video", 0)
            source = media.link_video(p["url"], folder, check, prog)
            p["file"] = str(source)
    if remote:
        try:
            info = media.probe(remote)  # some sites only offer sound and picture together
            p["file"], remote = str(remote), None
        except UserError:
            info = dict(audio=True)
    else:
        info = media.probe(source)
    if info["audio"]:
        x, db, keeps = listen(p, source, folder, check, stage, prog, info)
    else:
        x = None
    if x is None:
        info["audio"] = False
        if not info.get("duration"):
            raise UserError("This video has no sound, and its length couldn't be read.")
        p["note"] = "This video has no sound, so there was no dead air to find. The editing style was still applied."
        end = info["duration"] if s["mode"] == "whole" else min(info["duration"], s["max_len"])
        p["clips"] = [new_clip(p, 0, source, info, 0, end, [(0, end)], [], [])]
    else:
        total = max(len(x) / analyze.SR, info.get("duration") or 0)
        if not keeps:
            raise UserError("This video is quiet the whole way through, so everything would be cut.")
        whole = s["mode"] == "whole" or (s["mode"] == "auto" and total <= 180)
        picks = [(keeps[0][0], keeps[-1][1])] if whole else analyze.moments(db, keeps, s["count"], s["max_len"])
        if not whole and len(picks) < s["count"]:
            p["note"] = f"There was enough good material for {len(picks)} clip{'s' if len(picks) != 1 else ''}."
        if remote:
            clips = []
            for n, (a, b) in enumerate(picks):
                stage(f"Downloading part {n + 1} of {len(picks)}")
                a0 = max(0, a - 0.4)
                path = media.link_section(p["url"], folder, f"part{n + 1}", a0, b + 0.6, check)
                inf = media.probe(path)
                # listen again to the downloaded part, so cuts line up with it exactly
                x2, _, k2 = listen(p, path, folder, check, stage, prog, inf)
                if not k2:
                    continue
                clips.append((path, inf, k2[0][0], k2[-1][1], k2, x2))
        else:
            clips = [(source, info, a, b, keeps, x) for a, b in picks]
        for n, (path, inf, a, b, ks, xs) in enumerate(clips):
            words = []
            if s["captions"]:
                stage(f"Writing captions for clip {n + 1} of {len(clips)}" +
                      ("" if any((ROOT / "models").rglob("model.bin")) else " (first time only: downloading the speech model)"), 0)
                try:
                    words = analyze.transcribe(xs[int(a * analyze.SR):int(b * analyze.SR)], s["model"], check, prog)
                except (Cancelled, UserError):
                    raise
                except Exception as e:
                    print("captions:", repr(e))
                    p["note"] = "Captions couldn't be made. The speech model needs internet the first time it's used. Check your connection and add the video again."
            peaks = xs[int(a * analyze.SR):int(b * analyze.SR)]
            step = max(1, len(peaks) // 400)
            wave = np.abs(peaks[:len(peaks) // step * step].astype(np.int32)).reshape(-1, step).max(1)
            wave = (wave / max(1, wave.max())).round(2).tolist()
            p["clips"].append(new_clip(p, n, path, inf, a, b, ks, words, wave))
    save(p)
    for n, c in enumerate(p["clips"]):
        stage(f"Editing clip {n + 1} of {len(p['clips'])}", 0)
        make(p, c, prog)
    p.update(status="done", stage="", pct=1)


def new_clip(p, n, path, info, a, b, keeps, words, wave):
    segs, t = [], 0.0
    for s, e in keeps:
        s, e = max(s, a) - a, min(e, b) - a
        if e - s < 0.05:
            continue
        if s - t > 0.02:
            segs.append(dict(s=round(t, 3), e=round(s, 3), keep=False))
        segs.append(dict(s=round(max(t, s) if s - t > 0.02 else t, 3), e=round(e, 3), keep=True))
        t = e
    return dict(id=str(n + 1), status="queued", pct=0, error="", media=str(path), info=info, start=a, end=b, segs=segs,
                words=words, wave=wave, settings={k: p["settings"][k] for k in ("style", "shape", "layout", "focus", "captions", "color", "active")},
                file=None, version=0, duration=0, removed=0)


def make(p, c, prog=None):
    check, _, _ = _tools(p)
    if not Path(c["media"]).exists():
        raise UserError("The original video isn't here any more, so this clip can't be remade.")
    c.update(status="working", pct=0)

    def on(v):
        c["pct"] = v
        prog and prog(v)

    OUT.mkdir(exist_ok=True)
    name = re.sub(r"[^\w\s.-]", "", p["title"]).strip(" .")[:60].strip(" .") or "Video"
    out = OUT / (c["file"] or f"{name} - {p['id'][:4]} - {c['id']}.mp4")
    tmp = OUT / f"{p['id']}-{c['id']}.new.mp4"
    try:
        r = render.render(c["media"], c["info"], c, c["settings"], WORK / p["id"] / f"clip{c['id']}", tmp, check, on)
        for _ in range(20):  # Windows won't replace a file that a player still has open
            try:
                tmp.replace(out)
                break
            except PermissionError:
                time.sleep(0.25)
        else:
            out = OUT / f"{out.stem} v{c['version'] + 1}.mp4"
            tmp.replace(out)
    finally:
        tmp.unlink(missing_ok=True)
    c.update(status="done", pct=1, file=out.name, version=c["version"] + 1, duration=r["duration"], removed=r["removed"],
             encoder=r["encoder"])
    aid, a = accounts.current()
    if c["version"] == 1 and aid != "local" and a["prefs"].get("auto"):
        many = f" #{c['id']}" if len(p["clips"]) > 1 else ""
        share(p, c, dict(title=p["title"][:95] + many))


# ---------- sharing ----------

def share(p, c, d):
    """Upload to YouTube, or take a link that's already up, and then post the link to Discord."""
    aid, a = accounts.current()
    prefs = {**accounts.PREFS, **a["prefs"]}
    with lock:
        old = c.get("share", {})
        if old.get("busy"):
            raise UserError("This clip is already being shared.")
        vid = accounts.video_id(d["link"]) if d.get("link") else None
        if d.get("again"):
            vid = old.get("video")
        if vid and not prefs["webhook"]:
            raise UserError("Add your Discord webhook on the Accounts page first.")
        if not vid and aid == "local":
            raise UserError("Sign in to YouTube on the Accounts page first.")
        if not c["file"] or c["status"] != "done":
            raise UserError("Wait until this clip is finished.")
        if not vid and not (OUT / c["file"]).is_file():
            raise UserError("That clip's file was moved or deleted.")
        title = str(d.get("title") or old.get("title") or p["title"])[:100]
        s = c["share"] = dict(busy=True, step="Starting", pct=None, error="", video=vid, title=title, posted=False, private=False)
    privacy = d["privacy"] if d.get("privacy") in ("public", "unlisted", "private") else prefs["privacy"]
    to_discord = bool(vid) or (bool(d.get("discord", prefs["discord"])) and bool(prefs["webhook"]) and privacy != "private")

    def check():
        if p.get("_gone"):
            raise Cancelled()

    def go():
        try:
            if not s["video"]:
                s.update(step="Uploading to YouTube", pct=0)
                s["video"] = accounts.upload(aid, OUT / c["file"], title, str(d.get("text") or ""), privacy, d.get("kids"),
                                             lambda v: s.update(pct=v), check)
                save(p)
            if privacy != "private" or vid:
                # a link nobody can open is never posted; new uploads can take a little while to appear
                s.update(step="Checking that people can watch it", pct=None)
                for n in range(1 if vid else 13):
                    if n:
                        time.sleep(15)
                    check()
                    if accounts.watchable(s["video"]):
                        break
                else:
                    s["private"] = True
                    raise UserError("Nobody else can watch this video, so its link wasn't posted to Discord." if vid else
                                    "It's on YouTube, but nobody else can watch it yet. If YouTube emailed you that it's locked as "
                                    "private, your Google project hasn't passed YouTube's check. Upload this clip by hand instead.")
            if to_discord:
                s.update(step="Posting to Discord", pct=None)
                accounts.discord(aid, title, s["video"])
                s["posted"] = True
        except Cancelled:
            pass
        except UserError as e:
            s["error"] = str(e)
        except Exception as e:
            traceback.print_exc()
            s["error"] = f"Something went wrong: {type(e).__name__}"
        finally:
            s.update(busy=False, step="")
            if not p.get("_gone"):
                save(p)

    threading.Thread(target=go, daemon=True).start()
