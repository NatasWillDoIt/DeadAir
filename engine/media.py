"""ffmpeg helpers: find it, probe files, decode audio, pick an encoder, fetch links."""
import os, re, shutil, subprocess, sys, tempfile
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NOWIN = {"creationflags": 0x08000000} if os.name == "nt" else {}


class UserError(Exception):
    """An error whose text is meant to be shown to the person."""


class Cancelled(Exception):
    pass


@lru_cache(None)
def ffmpeg():
    exe = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    local = ROOT / "bin" / exe
    cands = [str(local)] if local.exists() else []
    try:
        import imageio_ffmpeg
        cands.append(imageio_ffmpeg.get_ffmpeg_exe())
    except Exception:
        pass
    if shutil.which("ffmpeg"):
        cands.append(shutil.which("ffmpeg"))
    for c in cands:
        try:
            out = subprocess.run([c, "-hide_banner", "-filters"], capture_output=True, text=True,
                                 errors="replace", **NOWIN).stdout
        except OSError:
            continue
        if " ass " in out:  # needed to draw captions
            # yt-dlp wants a program literally named ffmpeg
            if Path(c).name.lower() != exe:
                local.parent.mkdir(exist_ok=True)
                shutil.copy2(c, local)
                c = str(local)
            return c
    raise UserError("ffmpeg wasn't found. Close the app and run start.bat again so it can be installed.")


def run(args, cwd=None):
    p = subprocess.run([ffmpeg(), "-hide_banner", "-nostdin", *map(str, args)], capture_output=True, cwd=cwd, **NOWIN)
    return p.returncode, p.stdout, p.stderr.decode("utf8", "replace")


def probe(path):
    """Size as displayed (rotation and pixel shape applied), fps, duration, has audio."""
    _, _, err = run(["-i", path])
    v = re.search(r"Stream #.*?Video: (?!.*attached pic).*", err)
    if not v:
        raise UserError("That file doesn't have a video picture in it that I can read.")
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", err)
    dur = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0.0
    f = re.search(r"([\d.]+) fps", v[0]) or re.search(r"([\d.]+) tbr", v[0])
    fps = float(f[1]) if f else 30.0
    code, png, err2 = run(["-i", path, "-frames:v", "1", "-vf", "scale=iw*sar:ih,setsar=1", "-f", "image2pipe",
                           "-c:v", "png", "-"])
    if len(png) < 24:
        raise UserError("That video couldn't be opened. It may be damaged or still being saved.")
    w, h = int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")
    return dict(w=w, h=h, fps=fps, duration=dur, audio=bool(re.search(r"Stream #.*?Audio:", err)))


def out_fps(src):
    if src >= 55:
        return 60
    if src >= 45:
        return 50
    return min((24, 25, 30), key=lambda f: abs(f - src))


class Proc:
    """A running ffmpeg whose log goes to a file, so its pipes can never jam."""

    def __init__(self, args, cwd=None, **kw):
        self.log = tempfile.TemporaryFile()
        self.p = subprocess.Popen([ffmpeg(), "-hide_banner", *map(str, args)], stderr=self.log, cwd=cwd, **kw, **NOWIN)

    def tail(self):
        self.log.seek(0)
        return self.log.read().decode("utf8", "replace")[-1500:]

    def kill(self):
        if self.p.poll() is None:
            self.p.kill()
        self.p.wait()
        for s in (self.p.stdin, self.p.stdout):
            try:
                s and s.close()
            except OSError:
                pass


def pcm(path, out, rate, ch, start=0.0, dur=None, check=lambda: None):
    """Decode audio to raw 16-bit samples, padded so that sample 0 is video time `start`."""
    a = ["-y", "-nostdin"]
    if start:
        a += ["-ss", f"{start:.4f}"]
    if dur:
        a += ["-t", f"{dur:.4f}"]
    a += ["-i", path, "-map", "0:a:0", "-vn", "-af", f"aresample={rate}:async=1:first_pts=0", "-ac", ch, "-f", "s16le", out]
    p = Proc(a)
    try:
        while True:
            check()
            try:
                p.p.wait(0.2)
                break
            except subprocess.TimeoutExpired:
                pass
        if p.p.returncode:
            print(p.tail(), file=sys.stderr)
            raise UserError("The sound in that video couldn't be read.")
    finally:
        p.kill()


ENCODERS = {
    "h264_amf": ["-quality", "quality", "-rc", "cqp", "-qp_i", "19", "-qp_p", "21"],
    "h264_nvenc": ["-preset", "p5", "-rc", "vbr", "-cq", "20", "-b:v", "0"],
    "h264_qsv": ["-global_quality", "20"],
    "libx264": ["-preset", "veryfast", "-crf", "19"],
}


@lru_cache(None)
def encoder():
    """First graphics-card encoder that really works here, otherwise the CPU."""
    for name in ("h264_amf", "h264_nvenc", "h264_qsv"):
        code, _, _ = run(["-f", "lavfi", "-i", "color=c=red:s=1080x1920:r=30:d=0.3", "-pix_fmt", "yuv420p",
                          "-c:v", name, *ENCODERS[name], "-f", "null", "-"])
        if code == 0:
            return name
    return "libx264"


# ---------- links ----------

def _ydl(url, folder, name, check, progress, **extra):
    import yt_dlp

    def hook(d):
        check()
        if d.get("status") == "downloading":
            tot = d.get("total_bytes") or d.get("total_bytes_estimate")
            if tot:
                progress(min(1.0, d.get("downloaded_bytes", 0) / tot))

    opts = dict(quiet=True, no_warnings=True, noprogress=True, noplaylist=True, ffmpeg_location=ffmpeg(),
                outtmpl=str(Path(folder) / f"{name}.%(ext)s"), progress_hooks=[hook], overwrites=True,
                format="bv*[height<=1080]+ba/b[height<=1080]/bv*+ba/b", format_sort=["res:1080", "vcodec:h264"],
                merge_output_format="mkv", concurrent_fragment_downloads=6, retries=5, **extra)
    fmt = opts.pop("fmt", None)
    if fmt:
        opts["format"] = fmt
    # yt-dlp looks for the bundled "deno" helper on PATH; YouTube needs it
    scripts = str(Path(sys.executable).parent)
    if scripts not in os.environ.get("PATH", ""):
        os.environ["PATH"] = scripts + os.pathsep + os.environ.get("PATH", "")
    try:
        with yt_dlp.YoutubeDL(opts) as y:
            info = y.extract_info(url, download=not extra.get("skip_download"))
            if info.get("entries") is not None:
                info = next(iter(info["entries"]), None) or {}
            return info
    except Cancelled:
        raise
    except Exception as e:
        check()
        msg = re.sub(r"\x1b\[[\d;]*m", "", str(e)).replace("ERROR: ", "")
        low = msg.lower()
        if "sign in" in low or "log in" in low or "login" in low or "private" in low or "cookies" in low:
            msg = "That site wants a signed-in account for this video. Download it yourself and drop the file in instead."
        elif "unsupported url" in low:
            msg = "I can't find a video at that link. Use the link of the video's own page."
        elif "unavailable" in low or "404" in low:
            msg = "That video isn't available. Check that the link opens in your browser."
        elif any(k in low for k in ("unable to connect", "timed out", "getaddrinfo", "name resolution", "connection refused")):
            msg = "That site couldn't be reached. Check your internet connection and try again."
        else:
            msg = "The link couldn't be downloaded: " + msg[:220]
        raise UserError(msg)


def link_info(url, folder, check):
    i = _ydl(url, folder, "info", check, lambda p: None, skip_download=True)
    if i.get("is_live"):
        raise UserError("That stream is still live. Try again once the recording is posted.")
    return dict(title=i.get("title") or "Video", duration=float(i.get("duration") or 0))


def _found(folder, name):
    skip = {".part", ".ytdl", ".json", ".temp"}
    fs = [f for f in Path(folder).glob(name + ".*") if f.suffix not in skip and f.stat().st_size]
    if not fs:
        raise UserError("The download finished without a video file. Try the link again.")
    return max(fs, key=lambda f: f.stat().st_size)


def link_audio(url, folder, check, progress):
    _ydl(url, folder, "sound", check, progress, fmt="ba/b[height<=1080]/b")
    return _found(folder, "sound")


def link_video(url, folder, check, progress):
    _ydl(url, folder, "source", check, progress)
    return _found(folder, "source")


def link_section(url, folder, name, start, end, check):
    from yt_dlp.utils import download_range_func
    _ydl(url, folder, name, check, lambda p: None, download_ranges=download_range_func(None, [(start, end)]),
         force_keyframes_at_cuts=True)
    return _found(folder, name)
