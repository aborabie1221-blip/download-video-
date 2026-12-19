import os
import queue
import re
import shutil
import threading
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from flask import Flask, abort, jsonify, request, send_file

import yt_dlp

MAX_BYTES = int(float(os.environ.get("MAX_MB", "400")) * 1024 * 1024)
JOB_TTL = int(os.environ.get("JOB_TTL_MIN", "30")) * 60        # life of a job + its file
SERVE_GRACE = int(os.environ.get("SERVE_GRACE_SEC", "600"))    # keep the file this long after he starts downloading
DOWNLOAD_DIR = Path(os.environ.get("DOWNLOAD_DIR", "/tmp/vg"))
MIN_FREE = 600 * 1024 * 1024
MAX_QUEUE = 4
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1")
MEDIA_EXT = (".mp4", ".m4v", ".mov", ".webm", ".mkv", ".ts", ".m3u8",
             ".mp3", ".m4a", ".aac", ".ogg", ".opus")

app = Flask(__name__)


def find_ffmpeg():
    p = shutil.which("ffmpeg")
    if p:
        return p
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


FFMPEG = find_ffmpeg()


def _clean(v, limit):
    v = str(v or "")
    v = v.replace("\r", " ").replace("\n", " ").replace("\x00", "")
    return v.strip()[:limit]


def _http_or_empty(v, limit=2000):
    v = _clean(v, limit)
    return v if re.match(r"^https?://", v, re.I) else ""


def make_ctx(data):
    """Session info sent by the extension: cookies, UA, Referer, Origin."""
    host = _clean(data.get("cookie_host"), 255).lower()
    if not re.match(r"^[a-z0-9.\-]+$", host):
        host = ""
    return {
        "cookies": _clean(data.get("cookies"), 8000),
        "ua": _clean(data.get("user_agent"), 400),
        "referer": _http_or_empty(data.get("referer")),
        "origin": _http_or_empty(data.get("origin"), 300),
        "top": _http_or_empty(data.get("top_page")),
        "host": host,
    }


def cookie_pairs(ctx):
    out = []
    for part in (ctx.get("cookies") or "").split(";"):
        if "=" not in part:
            continue
        name, value = part.split("=", 1)
        name, value = name.strip(), value.strip()
        if name and not re.search(r"[\s;]", name) and "\t" not in value:
            out.append((name, value))
    return out


def build_headers(url, ctx):
    ctx = ctx or {}
    ref = ctx.get("referer") or ctx.get("top") or \
        urllib.parse.urlparse(url)._replace(path="/", query="").geturl()
    h = {"User-Agent": ctx.get("ua") or UA, "Referer": ref}
    if ctx.get("origin"):
        h["Origin"] = ctx["origin"]
    return h


def write_cookiefile(job_id, ctx):
    """Netscape cookie file scoped to the host the cookies came from (not sent to other hosts)."""
    pairs = cookie_pairs(ctx or {})
    host = (ctx or {}).get("host")
    if not pairs or not host:
        return None
    path = DOWNLOAD_DIR / (job_id + ".cookies.txt")
    lines = ["# Netscape HTTP Cookie File"]
    for name, value in pairs:
        lines.append("\t".join([host, "FALSE", "/", "FALSE", "2147483647", name, value]))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path

JOBS = {}
JOBS_LOCK = threading.Lock()
Q = queue.Queue()

MSG_TOO_BIG = "الفيديو أكبر من الحد المسموح ({limit} ميجا). جرّب حاجة أصغر."
MSG_YT = "الموقع رافض التحميل من سيرفر (يوتيوب بيعمل كده مع السيرفرات). جرّب موقع تاني أو لينك مباشر."
MSG_PRIVATE = "اللينك محتاج تسجيل دخول، والسيرفر مش مسجّل. جرّب لينك مباشر أو صفحة مفتوحة."
MSG_UNSUPPORTED = "اللينك ده مش مدعوم."
MSG_TIMEOUT = "الموقع خد وقت طويل ومردّش. جرّب تاني."
MSG_NET = "مش عارف أوصل للموقع. اتأكد إن اللينك شغال."
MSG_GENERIC = "مش قادر أنزّل اللينك ده. اتأكد إنه شغال وبيفتح من غير تسجيل دخول."
MSG_FFMPEG = "السيرفر مش لاقي ffmpeg، فمش قادر يلحم الفيديو."
MSG_DISK = "مساحة السيرفر قربت تخلص. جرّب تاني بعد شوية."
MSG_404 = "اللينك ده مش موجود (404). اتأكد منه وجرب تاني."
MSG_NOFILE = "الموقع مطلعش ملف فيديو من اللينك ده. جرّب لينك مباشر (mp4 أو m3u8)."
MSG_GEO = "الفيديو محجوب جغرافيًا عن السيرفر."
MSG_403 = ("الموقع رفض السيرفر (403). غالبًا لينك الفيديو مربوط بالـIP بتاع تليفونك، "
           "أو محتاج Referer/كوكيز مش واصلين. جرّب والسيرفر على نفس شبكة التليفون.")


class TooBig(Exception):
    pass


class Stopped(Exception):
    pass


def limit_text():
    return str(int(MAX_BYTES / (1024 * 1024)))


def arabic_error(detail, flags=None):
    flags = flags or {}
    d = (detail or "").lower()
    # yt-dlp appends generic hints ("use --cookies...", "please report this issue...");
    # they are not the real cause, so they must not drive the classification.
    d = d.replace("--cookies-from-browser", "").replace("--cookies", "")
    d = d.split("; please report this issue")[0]
    if flags.get("too_big") or "max-filesize" in d or "larger than" in d or "file is larger" in d:
        return MSG_TOO_BIG.format(limit=limit_text())
    if "ffmpeg not found" in d or "ffmpeg is not installed" in d or "ffprobe and ffmpeg not found" in d:
        return MSG_FFMPEG
    if "403" in d and ("forbidden" in d or "http error 403" in d or "returned 403" in d):
        return MSG_403
    if "401" in d and ("unauthorized" in d or "http error 401" in d or "returned 401" in d):
        return MSG_403
    if "unsupported url" in d:
        return MSG_UNSUPPORTED
    if "404" in d and ("not found" in d or "http error 404" in d):
        return MSG_404
    if "no file produced" in d:
        return MSG_NOFILE
    if "not available in your country" in d or "geo" in d and "restrict" in d:
        return MSG_GEO
    if ("sign in" in d or "confirm you" in d or "not a bot" in d
            or "cookies" in d or "logged-in" in d or "login required" in d):
        if "youtube" in d or "youtu" in d:
            return MSG_YT
        return MSG_PRIVATE
    if "private video" in d or "members-only" in d or "requires authentication" in d:
        return MSG_PRIVATE
    if "timed out" in d or "timeout" in d:
        return MSG_TIMEOUT
    if "unable to download" in d or "connection" in d or "resolve" in d or "network" in d:
        return MSG_NET
    return MSG_GENERIC


def set_state(job_id, **kw):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if job is not None:
            job.update(kw)


def worker():
    while True:
        job_id = Q.get()
        try:
            run_job(job_id)
        except TooBig:
            fail(job_id, MSG_TOO_BIG.format(limit=limit_text()), "too big")
        except Stopped:
            fail(job_id, "اتوقف.", "stopped")
        except Exception as e:  # noqa: BLE001
            detail = str(e)
            with JOBS_LOCK:
                flags = dict(JOBS.get(job_id, {}).get("flags") or {})
            fail(job_id, arabic_error(detail, flags), detail)
        finally:
            try:
                (DOWNLOAD_DIR / (job_id + ".cookies.txt")).unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                pass
            Q.task_done()


def fail(job_id, msg, detail):
    clean_detail = re.sub(r"\s+", " ", (detail or "").split("; please report this issue")[0]).strip()
    set_state(job_id, status="error", error=msg, detail=clean_detail[:260],
              finished_at=time.time())
    with JOBS_LOCK:
        job = JOBS.get(job_id)
    if job:
        shutil.rmtree(DOWNLOAD_DIR / job_id, ignore_errors=True)


def estimate_size(info):
    if not info:
        return 0
    total = 0
    for d in (info.get("requested_downloads") or [info]):
        total += d.get("filesize") or d.get("filesize_approx") or 0
    return int(total)


def looks_direct(url):
    path = urllib.parse.urlparse(url).path.lower()
    return path.endswith(MEDIA_EXT)


def direct_download(url, jdir, job_id, ctx=None):
    """Plain HTTP download for direct media links yt-dlp's generic extractor chokes on."""
    hdrs = {"Accept": "*/*", "Accept-Language": "en-US,en;q=0.9"}
    hdrs.update(build_headers(url, ctx))
    host = (ctx or {}).get("host")
    if host and urllib.parse.urlparse(url).hostname == host and cookie_pairs(ctx):
        hdrs["Cookie"] = "; ".join(k + "=" + v for k, v in cookie_pairs(ctx))
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=30) as r:
        total = int(r.headers.get("Content-Length") or 0)
        if total and total > MAX_BYTES:
            raise TooBig()
        ctype = (r.headers.get("Content-Type") or "").lower()
        name = ""
        cd = r.headers.get("Content-Disposition") or ""
        m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)"?', cd)
        if m:
            name = urllib.parse.unquote(m.group(1))
        if not name:
            name = os.path.basename(urllib.parse.urlparse(url).path) or "video.mp4"
        name = re.sub(r"[^\w\s\-\.\(\)\[\]]+", "", name).strip()[:80] or "video.mp4"
        if not os.path.splitext(name)[1]:
            name += ".mp4"
        dest = jdir / ("raw_" + name)
        got = 0
        started = time.time()
        set_state(job_id, status="downloading", percent=0, total=total,
                  title=os.path.splitext(name)[0])
        with open(dest, "wb") as f:
            while True:
                chunk = r.read(1024 * 256)
                if not chunk:
                    break
                got += len(chunk)
                if got > MAX_BYTES:
                    with JOBS_LOCK:
                        if job_id in JOBS:
                            JOBS[job_id]["flags"] = {"too_big": True}
                    raise TooBig()
                f.write(chunk)
                speed = got / max(time.time() - started, 0.001)
                with JOBS_LOCK:
                    j = JOBS.get(job_id)
                    if j is None:
                        raise Stopped()
                    j["got"] = got
                    j["speed"] = speed
                    if total:
                        j["percent"] = min(98, int(100 * got / total))
                        j["eta"] = int((total - got) / speed) if speed else 0
    if not ctype.startswith("video/") and not ctype.startswith("audio/") and not ctype.startswith("application/"):
        raise RuntimeError("not media")
    return dest


def remux(src, dest, ctx=None):
    if not FFMPEG:
        raise RuntimeError("ffmpeg not found")
    import subprocess
    cmd = [FFMPEG, "-y", "-loglevel", "error", "-nostdin"]
    if str(src).startswith(("http://", "https://")):
        hdrs = build_headers(str(src), ctx)
        cmd += ["-user_agent", hdrs.pop("User-Agent")]
        cmd += ["-headers", "".join("%s: %s\r\n" % kv for kv in hdrs.items())]
        host = (ctx or {}).get("host")
        pairs = cookie_pairs(ctx or {})
        if host and pairs:
            cmd += ["-cookies", "".join("%s=%s; path=/; domain=%s;\r\n" % (k, v, host) for k, v in pairs)]
    cmd += ["-i", str(src), "-c", "copy", "-movflags", "+faststart", str(dest)]
    r = subprocess.run(cmd, capture_output=True, timeout=1800)
    if r.returncode != 0 or not dest.exists() or dest.stat().st_size == 0:
        raise RuntimeError("ffmpeg remux failed: " + (r.stderr or b"").decode("utf-8", "ignore")[:300])
    return dest


def pick_file(jdir):
    best = None
    for p in jdir.iterdir():
        if not p.is_file() or p.name.endswith((".part", ".ytdl", ".temp")):
            continue
        if best is None or p.stat().st_size > best.stat().st_size:
            best = p
    return best


def run_job(job_id):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
    if not job or job.get("cancel"):
        return
    url = job["url"]
    ctx = job.get("ctx") or {}
    jdir = DOWNLOAD_DIR / job_id
    jdir.mkdir(parents=True, exist_ok=True)

    free = shutil.disk_usage(str(DOWNLOAD_DIR)).free
    if free < MIN_FREE:
        raise RuntimeError("disk")

    set_state(job_id, status="downloading", started_at=time.time(), percent=0)

    def hook(d):
        with JOBS_LOCK:
            j = JOBS.get(job_id)
        if j is None or j.get("cancel"):
            raise Stopped()
        st = d.get("status")
        if st != "downloading":
            return
        total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
        got = d.get("downloaded_bytes") or 0
        info = d.get("info_dict") or {}
        if got > MAX_BYTES or (total and total > MAX_BYTES):
            with JOBS_LOCK:
                if job_id in JOBS:
                    JOBS[job_id]["flags"] = {"too_big": True}
            raise TooBig()
        pct = int(100 * got / total) if total else 0
        with JOBS_LOCK:
            j = JOBS.get(job_id)
            if j is None:
                return
            if pct > j.get("percent", 0):
                j["percent"] = min(pct, 98)
            if info.get("title"):
                j["title"] = info["title"]
            j["speed"] = d.get("speed") or 0
            j["eta"] = d.get("eta") or 0
            j["got"] = got
            j["total"] = total

    def pp_hook(d):
        if d.get("status") in ("started", "processing"):
            set_state(job_id, status="merging", percent=99)

    opts = {
        "outtmpl": str(jdir / "%(title).70B.%(ext)s"),
        "format": "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b",
        "merge_output_format": "mp4",
        "postprocessors": [{"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"}],
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "retries": 5,
        "fragment_retries": 5,
        "concurrent_fragment_downloads": 3,
        "socket_timeout": 30,
        "progress_hooks": [hook],
        "postprocessor_hooks": [pp_hook],
        "cachedir": False,
        "nopart": False,
        "http_headers": build_headers(url, ctx),
    }
    cf = write_cookiefile(job_id, ctx)
    if cf:
        opts["cookiefile"] = str(cf)
    if FFMPEG:
        opts["ffmpeg_location"] = FFMPEG

    probe_opts = dict(opts)
    for k in ("progress_hooks", "postprocessor_hooks", "postprocessors"):
        probe_opts.pop(k, None)
    probe_opts["extract_flat"] = False

    set_state(job_id, status="probing", percent=0)
    try:
        with yt_dlp.YoutubeDL(probe_opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except yt_dlp.utils.DownloadError as e:
        raise RuntimeError(str(e))

    if info and info.get("entries"):
        entries = [x for x in info["entries"] if x]
        if entries:
            info = entries[0]

    size = estimate_size(info)
    set_state(job_id, title=(info or {}).get("title") or "",
              total=size, status="downloading", percent=0)
    if size and size > MAX_BYTES:
        raise TooBig()

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info2 = ydl.extract_info(url, download=True)
    except yt_dlp.utils.DownloadError as e:
        with JOBS_LOCK:
            flags = dict(JOBS.get(job_id, {}).get("flags") or {})
        if flags.get("too_big"):
            raise TooBig()
        if not looks_direct(url):
            raise RuntimeError(str(e))
        # direct media link the generic extractor could not open: fetch it ourselves
        set_state(job_id, status="downloading", percent=0)
        upath = urllib.parse.urlparse(url).path.lower()
        if upath.endswith(".m3u8"):
            # a playlist has to be read from its own URL so segment links still resolve
            set_state(job_id, status="merging", percent=99, title="فيديو")
            remux(url, jdir / "dl_video.mp4", ctx)
        else:
            raw = direct_download(url, jdir, job_id, ctx)
            ext = raw.suffix.lower()
            if ext in (".mp4", ".m4v", ".mov"):
                raw.rename(jdir / ("dl_" + raw.name[4:]))
            else:
                set_state(job_id, status="merging", percent=99)
                out = jdir / ("dl_" + os.path.splitext(raw.name[4:])[0] + ".mp4")
                remux(raw, out, ctx)
                raw.unlink(missing_ok=True)
        info2 = None

    if info2 and info2.get("entries"):
        entries = [x for x in info2["entries"] if x]
        if entries:
            info2 = entries[0]
    if info2:
        info = info2
    f = pick_file(jdir)
    if f is None:
        raise RuntimeError("no file produced")

    title = (info or {}).get("title") or f.stem
    safe = re.sub(r"[^\w\s\-\.\(\)\[\]]+", "", title, flags=re.UNICODE).strip()
    safe = re.sub(r"\s+", " ", safe)[:70] or "video"
    filename = safe + f.suffix

    set_state(job_id, status="done", percent=100, file=str(f), filename=filename,
              size=f.stat().st_size, finished_at=time.time())


def cleanup_loop():
    while True:
        time.sleep(20)
        now = time.time()
        dead = []
        with JOBS_LOCK:
            for jid, j in JOBS.items():
                created = j.get("created", now)
                status = j.get("status")
                served = j.get("served_at")
                if status == "done" and served and now - served > SERVE_GRACE:
                    dead.append(jid)
                elif status in ("done", "error") and now - created > JOB_TTL:
                    dead.append(jid)
                elif status in ("downloading", "merging", "queued", "uploading") and now - created > 3 * 3600:
                    dead.append(jid)
            for jid in dead:
                JOBS.pop(jid, None)
        for jid in dead:
            shutil.rmtree(DOWNLOAD_DIR / jid, ignore_errors=True)


def startup():
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    for p in DOWNLOAD_DIR.iterdir():
        shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
    threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=cleanup_loop, daemon=True).start()


startup()


@app.get("/")
def index():
    return PAGE, 200, {"Content-Type": "text/html; charset=utf-8"}


@app.after_request
def cors(resp):
    """الإضافة بتنده الـAPI من أصل تاني، فمحتاجة CORS."""
    if request.path.startswith("/api/"):
        resp.headers["Access-Control-Allow-Origin"] = "*"
        resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
        resp.headers["Access-Control-Max-Age"] = "86400"
    return resp


@app.get("/healthz")
def healthz():
    return "ok", 200, {"Content-Type": "text/plain; charset=utf-8"}


@app.post("/api/start")
def start():
    data = request.get_json(silent=True) or {}
    url = (data.get("url") or "").strip()
    if not re.match(r"^https?://", url, re.I):
        return jsonify(error="حط لينك صحيح يبدأ بـ http"), 400
    with JOBS_LOCK:
        active = sum(1 for j in JOBS.values() if j.get("status") in ("queued", "downloading", "merging", "uploading"))
    if active >= MAX_QUEUE:
        return jsonify(error="في طلبات كتير في الطابور دلوقتي. استنى شوية وجرب تاني."), 429
    jid = uuid.uuid4().hex[:12]
    with JOBS_LOCK:
        JOBS[jid] = {
            "id": jid, "url": url, "status": "queued", "percent": 0,
            "created": time.time(), "title": "", "speed": 0, "eta": 0,
            "got": 0, "total": 0, "flags": {}, "ctx": make_ctx(data),
        }
    Q.put(jid)
    return jsonify(id=jid)


# ---------------------------------------------------------------------------
# Phone-side download: the phone fetches the HLS segments itself (so the video
# host sees the phone's IP, which is what tokenised links are tied to) and
# uploads them here piece by piece. The server only remuxes to mp4.
# ---------------------------------------------------------------------------
UP_LOCK = threading.Lock()


def _ext(v):
    return "mp4" if v == "mp4" else "ts"


def finish_upload(jid):
    try:
        import subprocess
        with JOBS_LOCK:
            j = JOBS.get(jid) or {}
            vext, aext, title = j.get("vext", "ts"), j.get("aext"), j.get("title", "")
        if not FFMPEG:
            raise RuntimeError("ffmpeg not found")
        jdir = DOWNLOAD_DIR / jid
        vf = jdir / ("v." + vext)
        af = (jdir / ("a." + aext)) if aext else None
        if af is not None and not (af.exists() and af.stat().st_size > 0):
            af = None
        if not vf.exists() or vf.stat().st_size == 0:
            raise RuntimeError("no file produced")
        out = jdir / "dl_video.mp4"
        cmd = [FFMPEG, "-y", "-loglevel", "error", "-nostdin", "-i", str(vf)]
        if af is not None:
            cmd += ["-i", str(af), "-map", "0:v:0", "-map", "1:a:0"]
        cmd += ["-c", "copy", "-movflags", "+faststart", str(out)]
        r = subprocess.run(cmd, capture_output=True, timeout=1800)
        if r.returncode != 0 or not out.exists() or out.stat().st_size == 0:
            raise RuntimeError("ffmpeg remux failed: " + (r.stderr or b"").decode("utf-8", "ignore")[:300])
        vf.unlink(missing_ok=True)
        if af is not None:
            af.unlink(missing_ok=True)
        safe = re.sub(r"[^\w\s\-\.\(\)\[\]]+", "", title or "", flags=re.UNICODE).strip()
        safe = re.sub(r"\s+", " ", safe)[:70] or "video"
        set_state(jid, status="done", percent=100, file=str(out), filename=safe + ".mp4",
                  size=out.stat().st_size, finished_at=time.time())
    except Exception as e:  # noqa: BLE001
        detail = str(e)
        fail(jid, arabic_error(detail, {}), detail)


@app.post("/api/up/start")
def up_start():
    data = request.get_json(silent=True) or {}
    with JOBS_LOCK:
        active = sum(1 for j in JOBS.values()
                     if j.get("status") in ("queued", "downloading", "merging", "uploading"))
    if active >= MAX_QUEUE:
        return jsonify(error="في طلبات كتير في الطابور دلوقتي. استنى شوية وجرب تاني."), 429
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(str(DOWNLOAD_DIR)).free < MIN_FREE:
        return jsonify(error=MSG_DISK), 507
    jid = uuid.uuid4().hex[:12]
    (DOWNLOAD_DIR / jid).mkdir(parents=True, exist_ok=True)
    with JOBS_LOCK:
        JOBS[jid] = {
            "id": jid, "url": "", "status": "uploading", "percent": 0,
            "created": time.time(), "title": _clean(data.get("title"), 120),
            "speed": 0, "eta": 0, "got": 0, "total": 0, "flags": {}, "ctx": {},
            "vext": _ext(data.get("vext")), "aext": _ext(data.get("aext")) if data.get("aext") else None,
            "up": {"v": 0, "a": 0}, "bytes": 0,
        }
    return jsonify(id=jid)


@app.post("/api/up/<jid>/<track>")
def up_chunk(jid, track):
    if track not in ("v", "a"):
        return jsonify(error="track غلط."), 400
    idx = request.args.get("i", type=int)
    body = request.get_data()
    if idx is None or idx < 0:
        return jsonify(error="رقم الجزء ناقص."), 400
    with UP_LOCK:
        with JOBS_LOCK:
            j = JOBS.get(jid)
            if not j or j.get("status") != "uploading":
                return jsonify(error="الطلب ده خلص أو اتمسح على السيرفر."), 404
            expected = j["up"][track]
            ext = j["vext"] if track == "v" else (j.get("aext") or "ts")
            total = j["bytes"]
        if idx < expected:
            return jsonify(ok=True, next=expected)          # retry of a chunk we already have
        if idx > expected:
            return jsonify(error="جزء ناقص قبل ده.", next=expected), 409
        if total + len(body) > MAX_BYTES:
            fail(jid, MSG_TOO_BIG.format(limit=limit_text()), "too big")
            return jsonify(error=MSG_TOO_BIG.format(limit=limit_text())), 413
        with open(DOWNLOAD_DIR / jid / (track + "." + ext), "ab") as f:
            f.write(body)
        with JOBS_LOCK:
            j = JOBS.get(jid)
            if j is not None:
                j["up"][track] = expected + 1
                j["bytes"] = total + len(body)
    return jsonify(ok=True, next=expected + 1)


@app.post("/api/up/<jid>/finish")
def up_finish(jid):
    with JOBS_LOCK:
        j = JOBS.get(jid)
        if not j or j.get("status") != "uploading":
            return jsonify(error="الطلب ده خلص أو اتمسح على السيرفر."), 404
        if j["up"]["v"] <= 0:
            return jsonify(error="مفيش أجزاء اترفعت."), 400
        j["status"] = "merging"
        j["percent"] = 99
        j["total"] = j.get("bytes", 0)
    threading.Thread(target=finish_upload, args=(jid,), daemon=True).start()
    return jsonify(ok=True)


@app.get("/api/job/<jid>")
def job_state(jid):
    with JOBS_LOCK:
        j = JOBS.get(jid)
        if not j:
            return jsonify(error="الطلب ده خلص واتمسح."), 404
        out = {
            "id": jid, "status": j["status"], "percent": j.get("percent", 0),
            "title": j.get("title", ""), "speed": j.get("speed", 0),
            "eta": j.get("eta", 0), "got": j.get("got", 0), "total": j.get("total", 0),
            "size": j.get("size", 0), "error": j.get("error", ""),
            "detail": j.get("detail", ""),
            "filename": j.get("filename", ""),
        }
    if out["status"] == "done":
        out["url"] = "/api/file/" + jid
    return jsonify(out)


@app.get("/api/file/<jid>")
def serve(jid):
    with JOBS_LOCK:
        j = JOBS.get(jid)
        if not j or j.get("status") != "done":
            abort(404)
        if not j.get("served_at"):
            j["served_at"] = time.time()
        path = Path(j["file"])
        name = j.get("filename") or path.name
    if not path.exists():
        abort(410)
    resp = send_file(str(path), as_attachment=True, download_name=name,
                     conditional=True, max_age=0)
    resp.headers["Accept-Ranges"] = "bytes"
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.post("/api/cancel/<jid>")
def cancel(jid):
    with JOBS_LOCK:
        j = JOBS.get(jid)
        if j:
            j["cancel"] = True
    return jsonify(ok=True)


PAGE = """<!doctype html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>تنزيل فيديو</title>
<style>
:root { color-scheme: dark; }
* { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
body { margin:0; min-height:100vh; background:#0e1116; color:#e8edf3;
  font: 17px/1.5 -apple-system, BlinkMacSystemFont, "SF Arabic", "Segoe UI", system-ui, sans-serif;
  display:flex; justify-content:center; padding:22px 16px 40px; }
.wrap { width:100%; max-width:520px; }
h1 { font-size:22px; margin:6px 0 18px; font-weight:700; letter-spacing:-.2px; }
.card { background:#161b23; border:1px solid #232b36; border-radius:16px; padding:16px; }
label { display:block; font-size:13px; color:#93a1b3; margin-bottom:8px; }
.row { display:flex; gap:8px; }
input { text-align:left; flex:1; min-width:0; background:#0e1116; border:1px solid #2a3441; color:#e8edf3;
  border-radius:12px; padding:14px 12px; font-size:16px; }
input:focus { outline:none; border-color:#3d7dff; }
button { border:0; border-radius:12px; font:inherit; font-weight:600; cursor:pointer; }
.paste { background:#232b36; color:#c9d4e2; padding:0 14px; font-size:14px; }
.go { width:100%; margin-top:12px; padding:16px; background:#3d7dff; color:#fff; font-size:17px; }
.go:disabled { background:#2a3441; color:#7d8a9b; }
.hint { font-size:13px; color:#7d8a9b; margin-top:10px; line-height:1.6; }
.box { margin-top:16px; display:none; }
.box.on { display:block; }
.title { font-size:15px; color:#c9d4e2; margin-bottom:10px; word-break:break-word; }
.bar { height:10px; background:#0e1116; border-radius:99px; overflow:hidden; border:1px solid #2a3441; }
.bar > i { display:block; height:100%; width:0; background:linear-gradient(90deg,#3d7dff,#63a4ff);
  transition:width .35s ease; }
.meta { display:flex; justify-content:space-between; font-size:13px; color:#93a1b3; margin-top:8px; }
.dl { display:block; text-align:center; margin-top:14px; padding:16px; background:#1f9d55;
  color:#fff; border-radius:12px; text-decoration:none; font-weight:700; font-size:17px; }
.err { margin-top:16px; background:#2a1518; border:1px solid #59222a; color:#ffb4b4;
  padding:14px; border-radius:12px; font-size:15px; line-height:1.6; display:none; }
.err.on { display:block; }
.foot { margin-top:18px; font-size:12.5px; color:#6b7787; line-height:1.7; }
</style>
</head>
<body>
<div class="wrap">
  <h1>تنزيل فيديو</h1>
  <div class="card">
    <label for="u">لينك الصفحة أو لينك الفيديو</label>
    <div class="row">
      <input id="u" type="url" inputmode="url" autocomplete="off" autocapitalize="off"
             spellcheck="false" dir="ltr" placeholder="https://...">
      <button class="paste" id="p">لصق</button>
    </div>
    <button class="go" id="g">نزّل</button>
    <div class="hint" id="h">الصق اللينك واضغط نزّل. السيرفر بينزّل الفيديو ويلحمه، وبعدها بتنزّله على تليفونك.</div>
  </div>

  <div class="box" id="box">
    <div class="title" id="t">جاري التحضير…</div>
    <div class="bar"><i id="f"></i></div>
    <div class="meta"><span id="l">0%</span><span id="r"></span></div>
    <a class="dl" id="d" style="display:none" href="#">حمّل الفيديو</a>
  </div>

  <div class="err" id="e"></div>

  <div class="foot">
    الملف بيتشال من السيرفر بعد ما تنزّله أو بعد نص ساعة.<br>
    لو الموقع رافض التحميل من سيرفر (يوتيوب غالبًا) هتلاقي رسالة فوق.
  </div>
</div>
<script>
const u = document.getElementById('u'), g = document.getElementById('g'), p = document.getElementById('p');
const box = document.getElementById('box'), t = document.getElementById('t'), f = document.getElementById('f');
const l = document.getElementById('l'), r = document.getElementById('r'), d = document.getElementById('d');
const e = document.getElementById('e'), h = document.getElementById('h');
let poll = null, cur = null;

p.onclick = async () => {
  try {
    const txt = await navigator.clipboard.readText();
    if (txt) { u.value = txt.trim(); u.focus(); }
  } catch (err) {
    u.focus();
  }
};

function mb(n) { return (n / 1048576).toFixed(n > 104857600 ? 0 : 1) + ' ميجا'; }
function fmtSpeed(s) { return s ? mb(s) + '/ث' : ''; }
function fmtEta(s) {
  if (!s || s < 0) return '';
  if (s < 60) return 'باقي ' + Math.round(s) + ' ث';
  return 'باقي ' + Math.round(s / 60) + ' د';
}

function stop() { if (poll) { clearInterval(poll); poll = null; } }

function showErr(msg) {
  stop();
  e.textContent = msg;
  e.classList.add('on');
  g.disabled = false;
  g.textContent = 'نزّل';
}

async function start() {
  const url = u.value.trim();
  if (!/^https?:\\/\\//i.test(url)) { showErr('حط لينك صحيح يبدأ بـ http'); return; }
  stop();
  e.classList.remove('on');
  d.style.display = 'none';
  box.classList.add('on');
  t.textContent = 'جاري التحضير…';
  f.style.width = '0%'; l.textContent = '0%'; r.textContent = '';
  g.disabled = true; g.textContent = 'بيشتغل…';
  try {
    const res = await fetch('/api/start', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url })
    });
    const js = await res.json();
    if (!res.ok) { showErr(js.error || 'حصلت مشكلة.'); return; }
    cur = js.id;
    tick();
    poll = setInterval(tick, 1200);
  } catch (err) {
    showErr('مش عارف أوصل للسيرفر. جرّب تاني.');
  }
}

async function tick() {
  if (!cur) return;
  try {
    const res = await fetch('/api/job/' + cur, { cache: 'no-store' });
    if (res.status === 404) { showErr('الطلب ده خلص واتمسح. ابدأ من جديد.'); return; }
    const j = await res.json();
    if (j.title) t.textContent = j.title;
    if (j.status === 'queued') { t.textContent = 'في الطابور…'; l.textContent = '0%'; }
    if (j.status === 'probing') { l.textContent = 'بيحضر…'; r.textContent = ''; }
    if (j.status === 'downloading') {
      f.style.width = (j.percent || 0) + '%';
      l.textContent = (j.percent || 0) + '%';
      const parts = [];
      if (j.speed) parts.push(fmtSpeed(j.speed));
      if (j.eta) parts.push(fmtEta(j.eta));
      if (j.total) parts.push(mb(j.total));
      r.textContent = parts.join(' · ');
    }
    if (j.status === 'merging') {
      f.style.width = '99%'; l.textContent = 'بيلحم…'; r.textContent = '';
    }
    if (j.status === 'done') {
      stop();
      f.style.width = '100%'; l.textContent = 'خلص'; r.textContent = mb(j.size);
      d.href = j.url; d.style.display = 'block';
      g.disabled = false; g.textContent = 'نزّل تاني';
    }
    if (j.status === 'error') { showErr(j.error || 'حصلت مشكلة.'); }
  } catch (err) { /* keep polling */ }
}

g.onclick = start;
u.addEventListener('keydown', ev => { if (ev.key === 'Enter') start(); });
</script>
</body>
</html>
"""

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT") or os.environ.get("SERVER_PORT") or "8080"), threaded=True)
