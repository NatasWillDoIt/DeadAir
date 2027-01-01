"""DeadAir - run with start.bat (Windows) or ./start.sh, then use it in your browser."""
import os, socket, subprocess, sys, threading, uuid, webbrowser
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote, urlparse
import uvicorn
from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from engine import accounts, pipeline as pl
from engine.media import ROOT, UserError


@asynccontextmanager
async def life(app):
    pl.WORK.mkdir(exist_ok=True)
    pl.OUT.mkdir(exist_ok=True)
    pl.load()
    threading.Thread(target=pl.worker, daemon=True).start()
    yield


app = FastAPI(lifespan=life, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])  # only this computer


@app.middleware("http")
async def own_page_only(request: Request, call_next):
    """Other websites open in the same browser must not be able to press buttons here."""
    o = request.headers.get("origin")
    if request.method != "GET" and o and urlparse(o).netloc != request.headers.get("host"):
        return JSONResponse({"detail": "Not allowed."}, 403)
    r = await call_next(request)
    if not request.url.path.startswith("/api/"):
        r.headers["Cache-Control"] = "no-cache"  # always show the newest page after an update
    return r


@app.exception_handler(UserError)
async def friendly(request, e):
    return JSONResponse({"detail": str(e)}, 409)


UPLOADS = ROOT / "work" / "uploads"


def get(pid):
    if pid not in pl.projects:
        raise HTTPException(404, "That video isn't in the list any more.")
    return pl.projects[pid]


def clip(pid, cid):
    p = get(pid)
    for c in p["clips"]:
        if c["id"] == cid:
            return p, c
    raise HTTPException(404, "That clip isn't there any more.")


@app.put("/api/upload")
async def upload(request: Request, name: str = "video.mp4"):
    UPLOADS.mkdir(parents=True, exist_ok=True)
    ext = "".join(ch for ch in Path(name).suffix if ch.isalnum() or ch == ".")[:8] or ".mp4"
    f = UPLOADS / (uuid.uuid4().hex + ext)
    try:
        with open(f, "wb") as h:
            async for part in request.stream():
                h.write(part)
    except BaseException:
        f.unlink(missing_ok=True)
        raise
    if not f.stat().st_size:
        f.unlink()
        raise HTTPException(400, "That file is empty.")
    return {"token": f.name}


@app.post("/api/projects")
def create(d: dict = Body(...)):
    try:
        opts = pl.settings(d.get("settings"))
    except (TypeError, ValueError):
        raise HTTPException(400, "One of the settings isn't valid.")
    if d.get("token"):
        f = UPLOADS / Path(str(d["token"])).name
        if not f.is_file():
            raise HTTPException(400, "The upload didn't arrive. Drop the file in again.")
        return pl.public(pl.create(opts, file=f, title=Path(str(d.get("name") or "Video")).stem))
    url = str(d.get("url") or "").strip()
    if url and "://" not in url:
        url = "https://" + url
    u = urlparse(url)
    if u.scheme not in ("http", "https") or "." not in (u.hostname or "") or " " in url:
        raise HTTPException(400, "Paste a full video link, or drop in a file.")
    return pl.public(pl.create(opts, url=url, title=u.hostname))


@app.get("/api/projects")
def listing():
    ps = sorted(pl.projects.values(), key=lambda p: -p["created"])
    return [{k: p[k] for k in ("id", "title", "status", "created")} | {"clips": len(p["clips"])} for p in ps]


@app.get("/api/projects/{pid}")
def one(pid: str):
    return pl.public(get(pid))


@app.delete("/api/projects/{pid}")
def delete(pid: str):
    p = get(pid)
    pl.remove(p)
    if p["file"] and Path(p["file"]).parent == UPLOADS:
        try:
            Path(p["file"]).unlink(missing_ok=True)
        except OSError:
            pass
    return {"ok": True}


@app.post("/api/projects/{pid}/stop")
def stop(pid: str, d: dict = Body(...)):
    pl.cancel(get(pid))
    return {"ok": True}


@app.post("/api/projects/{pid}/clips/{cid}")
def remake(pid: str, cid: str, d: dict = Body(...)):
    p, c = clip(pid, cid)
    if p["status"] in ("queued", "working"):
        raise HTTPException(409, "Wait until all the clips are finished, then change this one.")
    try:
        pl.rerender(p, c, pl.settings(d.get("settings"), c["settings"]), d.get("segs") or [], d.get("words") or [])
    except UserError as e:
        raise HTTPException(409, str(e))
    return pl.public(p)


@app.get("/api/projects/{pid}/clips/{cid}/video")
def video(pid: str, cid: str, download: int = 0):
    _, c = clip(pid, cid)
    f = pl.OUT / (c["file"] or "-")
    if not f.is_file():
        raise HTTPException(404, "That clip's file was moved or deleted.")
    return FileResponse(f, media_type="video/mp4", filename=f.name if download else None, headers={"Cache-Control": "no-store"})


@app.post("/api/projects/{pid}/clips/{cid}/share")
def share(pid: str, cid: str, d: dict = Body(...)):
    p, c = clip(pid, cid)
    pl.share(p, c, d)
    return pl.public(p)


@app.get("/api/accounts")
def account_info():
    return accounts.summary()


@app.post("/api/accounts/client")
def account_client(d: dict = Body(...)):
    accounts.set_client(d)
    return accounts.summary()


@app.post("/api/accounts/connect")
def account_connect(request: Request, d: dict = Body(...)):
    return {"url": accounts.begin(f"http://127.0.0.1:{request.url.port}/authorize/")}


@app.get("/authorize/")
def account_back(state: str = "", code: str = "", error: str = ""):
    try:
        accounts.finish(state, code, error)
        return RedirectResponse("/#accounts", 303)
    except UserError as e:
        return RedirectResponse("/?signin=" + quote(str(e)) + "#accounts", 303)


@app.post("/api/accounts/use")
def account_use(d: dict = Body(...)):
    accounts.use(str(d.get("id")))
    return accounts.summary()


@app.post("/api/accounts/signout")
def account_out(d: dict = Body(...)):
    accounts.sign_out(str(d.get("id")))
    return accounts.summary()


@app.post("/api/accounts/prefs")
def account_prefs(d: dict = Body(...)):
    accounts.set_prefs(d)
    return accounts.summary()


@app.post("/api/folder")
def folder(d: dict = Body(...)):
    if os.name == "nt":
        os.startfile(pl.OUT)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(pl.OUT)])
    return {"ok": True}


app.mount("/fonts", StaticFiles(directory=ROOT / "fonts"))
app.mount("/", StaticFiles(directory=ROOT / "static", html=True))

if __name__ == "__main__":
    port = 8765
    while port < 8800:
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)):
                break
        port += 1
    link = f"http://127.0.0.1:{port}"
    print(f"\n  DeadAir is running at {link}\n  Keep this window open while you use it. Close it to quit.\n")
    if "--no-browser" not in sys.argv:
        threading.Timer(1.2, webbrowser.open, [f"{link}/?v={int((ROOT / 'static' / 'index.html').stat().st_mtime)}"]).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
