"""Sign in to YouTube, upload clips, and post the links to Discord. Details are remembered per YouTube account."""
import base64, ctypes, hashlib, json, os, re, secrets, threading, time
from pathlib import Path
from urllib.parse import urlencode
import requests
from .media import ROOT, UserError

FILE = ROOT / "private" / "accounts.dat"
AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
REVOKE = "https://oauth2.googleapis.com/revoke"
API = "https://www.googleapis.com/youtube/v3"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos"
OEMBED = "https://www.youtube.com/oembed"
HOOK = re.compile(r"https://(?:(?:ptb|canary)\.)?discord(?:app)?\.com/api/(?:v\d+/)?webhooks/\d+/[\w-]+")
SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly"]
PREFS = dict(webhook="", webhook_name="", privacy="public", discord=True, auto=False, look=None)
CHUNK = 8 * 1024 * 1024
lock, pending, state = threading.RLock(), {}, None


# ---------- storage: on Windows only this Windows user can read the file ----------

def _dpapi(data, seal):
    class Blob(ctypes.Structure):
        _fields_ = [("n", ctypes.c_uint32), ("p", ctypes.POINTER(ctypes.c_char))]
    c32, k32 = ctypes.WinDLL("crypt32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    k32.LocalFree.argtypes = [ctypes.c_void_p]
    fn = c32.CryptProtectData if seal else c32.CryptUnprotectData
    buf = ctypes.create_string_buffer(data, len(data))
    src, out = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), Blob()
    if not fn(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(out)):
        raise OSError("Windows couldn't protect the saved sign-in")
    try:
        return ctypes.string_at(out.p, out.n)
    finally:
        k32.LocalFree(ctypes.cast(out.p, ctypes.c_void_p))


def db():
    global state
    with lock:
        if state is None:
            state = dict(client=None, active="local", accounts={})
            if FILE.exists():
                try:
                    raw = FILE.read_bytes()
                    state.update(json.loads(_dpapi(raw, False) if os.name == "nt" else raw))
                except (OSError, ValueError):
                    print("The saved accounts couldn't be read, so you'll need to sign in again.")
            state["accounts"].setdefault("local", dict(title="", prefs=dict(PREFS)))
            if state["active"] not in state["accounts"]:
                state["active"] = "local"
        return state


def save():
    with lock:
        FILE.parent.mkdir(exist_ok=True)
        raw = json.dumps(state).encode()
        t = FILE.with_suffix(".tmp")
        fd = os.open(t, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(_dpapi(raw, True) if os.name == "nt" else raw)
        os.replace(t, FILE)


def current():
    d = db()
    return d["active"], d["accounts"][d["active"]]


def summary():
    """What the page may see: never a token, a secret or the webhook address."""
    d = db()
    aid, a = current()
    p = {**PREFS, **a["prefs"]}
    return dict(ready=bool(d["client"]), active=aid, expired=bool(a.get("expired")),
                accounts=[dict(id=k, title=v["title"]) for k, v in d["accounts"].items() if k != "local"],
                webhook=p["webhook_name"] if p["webhook"] else "", privacy=p["privacy"], discord=p["discord"], auto=p["auto"], look=p["look"])


# ---------- web ----------

def _http(method, url, **kw):
    try:
        return requests.request(method, url, timeout=kw.pop("timeout", 30), **kw)
    except requests.RequestException:
        raise UserError("Couldn't connect. Check your internet connection and try again.")


def _json(r):
    try:
        j = r.json()
        return j if isinstance(j, dict) else {}
    except ValueError:
        return {}


def _explain(r):
    e = _json(r).get("error")
    e = e if isinstance(e, dict) else {}
    why = (e.get("errors") or [{}])[0].get("reason", "")
    known = {
        "quotaExceeded": "Your Google project has used up today's uploads. Try again tomorrow.",
        "uploadLimitExceeded": "This YouTube channel has reached its upload limit for now. Try again tomorrow.",
        "youtubeSignupRequired": "This Google account doesn't have a YouTube channel yet. Make one on YouTube, then sign in again.",
        "accessNotConfigured": "YouTube Data API v3 isn't turned on in your Google project. Turn it on, then try again.",
        "invalidTitle": "YouTube didn't accept that title. Try a shorter, simpler one.",
    }
    return known.get(why) or f"YouTube said no: {(e.get('message') or 'error ' + str(r.status_code))[:200]}"


# ---------- YouTube sign-in ----------

def set_client(data):
    c = data.get("installed") if isinstance(data, dict) else None
    if not isinstance(c, dict) or not str(c.get("client_id", "")).endswith(".apps.googleusercontent.com"):
        if isinstance(data, dict) and "web" in data:
            raise UserError("That file is for a website. In Google, make a client with the type \"Desktop app\" and use its file.")
        raise UserError("That isn't the file Google gives you for a desktop app. Its name starts with client_secret.")
    db()["client"] = dict(id=c["client_id"], secret=c.get("client_secret", ""))
    save()


def begin(redirect):
    c = db()["client"]
    if not c:
        raise UserError("Add your Google file first.")
    for k in [k for k, v in pending.items() if time.time() - v[2] > 900]:
        pending.pop(k, None)
    st, ver = secrets.token_urlsafe(24), secrets.token_urlsafe(64)
    pending[st] = (ver, redirect, time.time())
    ch = base64.urlsafe_b64encode(hashlib.sha256(ver.encode()).digest()).decode().rstrip("=")
    return AUTH + "?" + urlencode(dict(client_id=c["id"], redirect_uri=redirect, response_type="code", scope=" ".join(SCOPES),
                                       state=st, code_challenge=ch, code_challenge_method="S256", access_type="offline",
                                       prompt="consent select_account"))


def finish(st, code, error):
    got = pending.pop(st or "", None)
    if not got or time.time() - got[2] > 900:
        raise UserError("That sign-in timed out. Try again.")
    if error or not code:
        raise UserError("The YouTube sign-in was cancelled.")
    c = db()["client"]
    r = _http("POST", TOKEN, data=dict(client_id=c["id"], client_secret=c["secret"], code=code, code_verifier=got[0],
                                       grant_type="authorization_code", redirect_uri=got[1]))
    t = _json(r)
    if r.status_code != 200 or not t.get("refresh_token"):
        raise UserError("Google didn't finish the sign-in. Try again.")
    if any(s not in t.get("scope", "").split() for s in SCOPES):
        raise UserError("DeadAir needs both YouTube boxes ticked on Google's page. Sign in again and tick them.")
    r = _http("GET", API + "/channels", params=dict(part="snippet", mine="true"), headers={"Authorization": "Bearer " + t["access_token"]})
    if r.status_code != 200:
        raise UserError(_explain(r))
    items = _json(r).get("items") or []
    if not items:
        raise UserError("This Google account doesn't have a YouTube channel yet. Make one on YouTube, then sign in again.")
    cid = items[0]["id"]
    with lock:
        d = db()
        old = d["accounts"].get(cid)
        # a returning channel gets its own saved details back; a new one starts with what was set before signing in
        prefs = old["prefs"] if old else dict(d["accounts"]["local"]["prefs"])
        d["accounts"][cid] = dict(title=items[0]["snippet"]["title"], prefs=prefs, refresh=t["refresh_token"],
                                  access=t["access_token"], until=time.time() + int(t.get("expires_in", 3600)) - 60)
        d["active"] = cid
        save()


def token(aid, fresh=False):
    with lock:
        a, c = db()["accounts"].get(aid), db()["client"]
        if not a or not a.get("refresh"):
            raise UserError("Sign in to YouTube first.")
        if not fresh and time.time() < a.get("until", 0):
            return a["access"]
        r = _http("POST", TOKEN, data=dict(client_id=c["id"], client_secret=c["secret"], refresh_token=a["refresh"], grant_type="refresh_token"))
        t = _json(r)
        if r.status_code != 200:
            if t.get("error") == "invalid_grant":
                a["expired"] = True
                save()
                raise UserError("Your YouTube sign-in has ended. Open Accounts and sign in again.")
            raise UserError("Google couldn't renew your sign-in just now. Try again in a minute.")
        a.update(access=t["access_token"], until=time.time() + int(t.get("expires_in", 3600)) - 60)
        save()
        return a["access"]


def use(aid):
    if aid not in db()["accounts"]:
        raise UserError("That account isn't saved here any more.")
    db()["active"] = aid
    save()


def sign_out(aid):
    with lock:
        a = db()["accounts"].get(aid)
        if aid == "local" or not a:
            return
        try:
            _http("POST", REVOKE, data=dict(token=a["refresh"]), timeout=10)
        except UserError:
            pass
        db()["accounts"].pop(aid)
        db()["active"] = next((k for k in db()["accounts"] if k != "local"), "local")
        save()


# ---------- saved choices ----------

def set_prefs(d):
    a = db()["accounts"].get(d.get("id")) or current()[1]
    p = a["prefs"]
    if isinstance(d.get("look"), dict):
        from .pipeline import settings
        s = settings(d["look"])
        p["look"] = {k: s[k] for k in ("style", "color", "active")}
    if d.get("privacy") in ("public", "unlisted", "private"):
        p["privacy"] = d["privacy"]
    for k in ("discord", "auto"):
        if k in d:
            p[k] = bool(d[k])
    if "webhook" in d:
        u = str(d["webhook"] or "").strip()
        if not u:
            p.update(webhook="", webhook_name="")
        else:
            if not HOOK.fullmatch(u):
                raise UserError("That isn't a Discord webhook link. It should start with https://discord.com/api/webhooks/")
            r = _http("GET", u)  # looks it up without posting anything
            if r.status_code != 200:
                raise UserError("Discord doesn't recognize that webhook. Copy it again, or make a new one.")
            p.update(webhook=u, webhook_name=str(_json(r).get("name") or "Webhook")[:80])
    save()


# ---------- uploading ----------

def upload(aid, path, title, text, privacy, kids, progress, check):
    title = re.sub(r"[<>\r\n]", " ", title).strip()[:100]
    if not title:
        raise UserError("Give the video a title first.")
    text = re.sub(r"[<>]", " ", text).encode()[:4900].decode("utf8", "ignore")
    size = Path(path).stat().st_size
    body = dict(snippet=dict(title=title, description=text, categoryId="22"),
                status=dict(privacyStatus=privacy, selfDeclaredMadeForKids=bool(kids)))
    for n in range(2):
        r = _http("POST", UPLOAD, params=dict(uploadType="resumable", part="snippet,status"), json=body,
                  headers={"Authorization": "Bearer " + token(aid, n > 0), "X-Upload-Content-Type": "video/mp4",
                           "X-Upload-Content-Length": str(size)})
        if r.status_code != 401:
            break
    if r.status_code != 200 or "Location" not in r.headers:
        raise UserError(_explain(r))
    where, at, tries = r.headers["Location"], 0, 0
    with open(path, "rb") as f:
        while True:
            check()
            f.seek(at)
            part = f.read(CHUNK)
            try:
                r = requests.put(where, data=part, timeout=300, headers={
                    "Authorization": "Bearer " + token(aid), "Content-Range": f"bytes {at}-{at + len(part) - 1}/{size}"})
                code = r.status_code
            except requests.RequestException:
                code = 0
            if code not in (200, 201, 308) and (code == 0 or code >= 500):
                tries += 1
                if tries > 6:
                    raise UserError("The connection kept dropping during the upload. Check YouTube Studio, then try again.")
                time.sleep(min(30, 2 ** tries))
                try:  # ask how much arrived, so nothing is sent or posted twice
                    r = requests.put(where, timeout=30, headers={"Authorization": "Bearer " + token(aid), "Content-Range": f"bytes */{size}"})
                    code = r.status_code
                except requests.RequestException:
                    continue
                if code >= 500:
                    continue
            if code in (200, 201):
                j = _json(r)
                if not j.get("id"):
                    raise UserError("YouTube took the video but didn't send its link. Look for it in YouTube Studio.")
                progress(1.0)
                return j["id"]
            if code != 308:
                raise UserError(_explain(r))
            m = re.search(r"-(\d+)$", r.headers.get("Range", ""))
            new = int(m[1]) + 1 if m else 0
            if new > at:
                tries = 0
            at = new
            progress(at / size)


def video_id(link):
    m = re.search(r"(?:youtu\.be/|youtube\.com/(?:shorts/|live/|embed/|watch\?(?:[^#\s]*&)?v=))([\w-]{11})(?![\w-])", link or "")
    if not m:
        raise UserError("That isn't a YouTube video link.")
    return m[1]


def watchable(vid):
    """Can someone who isn't signed in see it? YouTube only answers this for public and unlisted videos."""
    r = _http("GET", OEMBED, params=dict(url="https://www.youtube.com/watch?v=" + vid, format="json"))
    return r.status_code == 200


def discord(aid, title, vid):
    hook = db()["accounts"].get(aid, {}).get("prefs", {}).get("webhook")
    if not hook:
        raise UserError("Add your Discord webhook on the Accounts page first.")
    title = re.sub(r"\s+", " ", title).strip()[:200]
    r = _http("POST", hook, params=dict(wait="true"), json=dict(
        content=f"{title}\nhttps://www.youtube.com/watch?v={vid}".strip(), allowed_mentions=dict(parse=[])))
    if r.status_code == 404:
        raise UserError("That Discord webhook was deleted. Make a new one and add it on the Accounts page.")
    if r.status_code == 429:
        raise UserError("Discord asked to slow down. Try again in a minute.")
    if r.status_code not in (200, 204):
        raise UserError("Discord didn't accept the message. Check the webhook on the Accounts page.")
