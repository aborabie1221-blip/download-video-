<!doctype html><html><head><meta charset=utf8><meta name=viewport content="width=device-width,initial-scale=1,viewport-fit=cover"><meta name=claude:viewport-fit-sides content=cover><style>:root{box-sizing:border-box;padding-top:env(safe-area-inset-top,0px);padding-right:env(safe-area-inset-right,0px);padding-bottom:env(safe-area-inset-bottom,0px);padding-left:env(safe-area-inset-left,0px)}html{scroll-padding-top:env(safe-area-inset-top,0px)}</style><style>.md-table{overflow-x:auto}@media print{.md-table{overflow-x:visible}}</style><style>:root{color-scheme:light dark;--md-bg:#fff;--md-text:rgba(0,0,0,.8);--md-muted:rgba(0,0,0,.6);--md-fill:rgba(0,0,0,.04);--md-fill-strong:rgba(0,0,0,.06);--md-rule:rgba(0,0,0,.1);--md-rule-strong:rgba(0,0,0,.16);--md-link:hsl(210 100% 45%)}@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])){--md-bg:#0d0d0d;--md-text:rgba(255,255,255,.85);--md-muted:rgba(255,255,255,.6);--md-fill:rgba(255,255,255,.06);--md-fill-strong:rgba(255,255,255,.09);--md-rule:rgba(255,255,255,.14);--md-rule-strong:rgba(255,255,255,.22);--md-link:hsl(210 100% 72%)}}:root[data-theme="dark"]{color-scheme:dark;--md-bg:#0d0d0d;--md-text:rgba(255,255,255,.85);--md-muted:rgba(255,255,255,.6);--md-fill:rgba(255,255,255,.06);--md-fill-strong:rgba(255,255,255,.09);--md-rule:rgba(255,255,255,.14);--md-rule-strong:rgba(255,255,255,.22);--md-link:hsl(210 100% 72%)}:root[data-theme="light"]{color-scheme:light}@media print{:root,:root[data-theme="dark"]{color-scheme:light;--md-bg:#fff;--md-text:rgba(0,0,0,.8);--md-muted:rgba(0,0,0,.6);--md-fill:rgba(0,0,0,.04);--md-fill-strong:rgba(0,0,0,.06);--md-rule:rgba(0,0,0,.1);--md-rule-strong:rgba(0,0,0,.16);--md-link:hsl(210 100% 45%)}}body{background:var(--md-bg);color:var(--md-text);max-width:720px;margin:0 auto;padding:32px;display:flex;flex-direction:column;gap:10px;font:14px/1.55 -apple-system,BlinkMacSystemFont,'SF Pro','Segoe UI',sans-serif;overflow-wrap:break-word}body>:first-child{margin-top:0}h1,h2,h3,h4,h5,h6{margin:6px 0 0;line-height:1.25;font-weight:600;text-wrap:balance}h1{font-size:1.35em}h2{font-size:1.15em;color:var(--md-muted)}h3,h4,h5,h6{font-size:1em}p,ul,ol,blockquote,table,pre,hr{margin:0}strong{font-weight:600}a{color:var(--md-link);text-decoration:none}a:hover{text-decoration:underline}ul,ol{display:flex;flex-direction:column;gap:6px;padding-inline-start:22px}ul{list-style:disc}ol{list-style:decimal}li[dir]{text-align:start}:is(li,td,th)>*+:is(p,ul,ol,blockquote){margin-top:6px}blockquote{display:flex;flex-direction:column;gap:10px;border-inline-start:2px solid var(--md-rule);padding-inline-start:10px;color:var(--md-muted)}:not(pre)>code{background:var(--md-fill);padding:1px 3px;border-radius:4px;font:.92em 'SF Mono',ui-monospace,Menlo,Consolas,monospace}a>code{background:none;color:inherit}pre{background:var(--md-fill);padding:10px 12px;border-radius:6px;overflow-x:auto;font:12px/1.5 'SF Mono',ui-monospace,Menlo,Consolas,monospace;margin-block:4px}pre code{background:none;padding:0;font:inherit}[dir=rtl] pre{direction:ltr;text-align:left}[dir=rtl] code{direction:ltr;unicode-bidi:isolate}table{width:100%;border-collapse:separate;border-spacing:2px;font:inherit}th,td{padding:6px 8px;border-radius:3px;text-align:start;vertical-align:top}th{background:var(--md-fill-strong);font-weight:600}td{background:var(--md-fill)}:is(th,td) :not(pre)>code{background:transparent}hr{border:0;border-top:1px solid var(--md-rule-strong);margin-block:10px}img{max-width:100%;height:auto;border-radius:4px}</style>
</head><body>
<pre><code class="language-python">import os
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

MAX_BYTES = int(float(os.environ.get(&#34;MAX_MB&#34;, &#34;400&#34;)) * 1024 * 1024)
JOB_TTL = int(os.environ.get(&#34;JOB_TTL_MIN&#34;, &#34;30&#34;)) * 60        # life of a job + its file
SERVE_GRACE = int(os.environ.get(&#34;SERVE_GRACE_SEC&#34;, &#34;600&#34;))    # keep the file this long after he starts downloading
DOWNLOAD_DIR = Path(os.environ.get(&#34;DOWNLOAD_DIR&#34;, &#34;/tmp/vg&#34;))
MIN_FREE = 600 * 1024 * 1024
MAX_QUEUE = 4
UA = (&#34;Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 &#34;
      &#34;(KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1&#34;)
MEDIA_EXT = (&#34;.mp4&#34;, &#34;.m4v&#34;, &#34;.mov&#34;, &#34;.webm&#34;, &#34;.mkv&#34;, &#34;.ts&#34;, &#34;.m3u8&#34;,
             &#34;.mp3&#34;, &#34;.m4a&#34;, &#34;.aac&#34;, &#34;.ogg&#34;, &#34;.opus&#34;)

app = Flask(__name__)


def find_ffmpeg():
    p = shutil.which(&#34;ffmpeg&#34;)
    if p:
        return p
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


FFMPEG = find_ffmpeg()


def _clean(v, limit):
    v = str(v or &#34;&#34;)
    v = v.replace(&#34;\r&#34;, &#34; &#34;).replace(&#34;\n&#34;, &#34; &#34;).replace(&#34;\x00&#34;, &#34;&#34;)
    return v.strip()[:limit]


def _http_or_empty(v, limit=2000):
    v = _clean(v, limit)
    return v if re.match(r&#34;^https?://&#34;, v, re.I) else &#34;&#34;


def make_ctx(data):
    &#34;&#34;&#34;Session info sent by the extension: cookies, UA, Referer, Origin.&#34;&#34;&#34;
    host = _clean(data.get(&#34;cookie_host&#34;), 255).lower()
    if not re.match(r&#34;^[a-z0-9.\-]+$&#34;, host):
        host = &#34;&#34;
    return {
        &#34;cookies&#34;: _clean(data.get(&#34;cookies&#34;), 8000),
        &#34;ua&#34;: _clean(data.get(&#34;user_agent&#34;), 400),
        &#34;referer&#34;: _http_or_empty(data.get(&#34;referer&#34;)),
        &#34;origin&#34;: _http_or_empty(data.get(&#34;origin&#34;), 300),
        &#34;top&#34;: _http_or_empty(data.get(&#34;top_page&#34;)),
        &#34;host&#34;: host,
    }


def cookie_pairs(ctx):
    out = []
    for part in (ctx.get(&#34;cookies&#34;) or &#34;&#34;).split(&#34;;&#34;):
        if &#34;=&#34; not in part:
            continue
        name, value = part.split(&#34;=&#34;, 1)
        name, value = name.strip(), value.strip()
        if name and not re.search(r&#34;[\s;]&#34;, name) and &#34;\t&#34; not in value:
            out.append((name, value))
    return out


def build_headers(url, ctx):
    ctx = ctx or {}
    ref = ctx.get(&#34;referer&#34;) or ctx.get(&#34;top&#34;) or \
        urllib.parse.urlparse(url)._replace(path=&#34;/&#34;, query=&#34;&#34;).geturl()
    h = {&#34;User-Agent&#34;: ctx.get(&#34;ua&#34;) or UA, &#34;Referer&#34;: ref}
    if ctx.get(&#34;origin&#34;):
        h[&#34;Origin&#34;] = ctx[&#34;origin&#34;]
    return h


def write_cookiefile(job_id, ctx):
    &#34;&#34;&#34;Netscape cookie file scoped to the host the cookies came from (not sent to other hosts).&#34;&#34;&#34;
    pairs = cookie_pairs(ctx or {})
    host = (ctx or {}).get(&#34;host&#34;)
    if not pairs or not host:
        return None
    path = DOWNLOAD_DIR / (job_id + &#34;.cookies.txt&#34;)
    lines = [&#34;# Netscape HTTP Cookie File&#34;]
    for name, value in pairs:
        lines.append(&#34;\t&#34;.join([host, &#34;FALSE&#34;, &#34;/&#34;, &#34;FALSE&#34;, &#34;2147483647&#34;, name, value]))
    path.write_text(&#34;\n&#34;.join(lines) + &#34;\n&#34;, encoding=&#34;utf-8&#34;)
    return path

JOBS = {}
JOBS_LOCK = threading.Lock()
Q = queue.Queue()

MSG_TOO_BIG = &#34;الفيديو أكبر من الحد المسموح ({limit} ميجا). جرّب حاجة أصغر.&#34;
MSG_YT = &#34;الموقع رافض التحميل من سيرفر (يوتيوب بيعمل كده مع السيرفرات). جرّب موقع تاني أو لينك مباشر.&#34;
MSG_PRIVATE = &#34;اللينك محتاج تسجيل دخول، والسيرفر مش مسجّل. جرّب لينك مباشر أو صفحة مفتوحة.&#34;
MSG_UNSUPPORTED = &#34;اللينك ده مش مدعوم.&#34;
MSG_TIMEOUT = &#34;الموقع خد وقت طويل ومردّش. جرّب تاني.&#34;
MSG_NET = &#34;مش عارف أوصل للموقع. اتأكد إن اللينك شغال.&#34;
MSG_GENERIC = &#34;مش قادر أنزّل اللينك ده. اتأكد إنه شغال وبيفتح من غير تسجيل دخول.&#34;
MSG_FFMPEG = &#34;السيرفر مش لاقي ffmpeg، فمش قادر يلحم الفيديو.&#34;
MSG_DISK = &#34;مساحة السيرفر قربت تخلص. جرّب تاني بعد شوية.&#34;
MSG_404 = &#34;اللينك ده مش موجود (404). اتأكد منه وجرب تاني.&#34;
MSG_NOFILE = &#34;الموقع مطلعش ملف فيديو من اللينك ده. جرّب لينك مباشر (mp4 أو m3u8).&#34;
MSG_GEO = &#34;الفيديو محجوب جغرافيًا عن السيرفر.&#34;
MSG_403 = (&#34;الموقع رفض السيرفر (403). غالبًا لينك الفيديو مربوط بالـIP بتاع تليفونك، &#34;
           &#34;أو محتاج Referer/كوكيز مش واصلين. جرّب والسيرفر على نفس شبكة التليفون.&#34;)


class TooBig(Exception):
    pass


class Stopped(Exception):
    pass


def limit_text():
    return str(int(MAX_BYTES / (1024 * 1024)))


def arabic_error(detail, flags=None):
    flags = flags or {}
    d = (detail or &#34;&#34;).lower()
    if flags.get(&#34;too_big&#34;) or &#34;max-filesize&#34; in d or &#34;larger than&#34; in d or &#34;file is larger&#34; in d:
        return MSG_TOO_BIG.format(limit=limit_text())
    if &#34;ffmpeg not found&#34; in d or &#34;ffmpeg is not installed&#34; in d or &#34;ffprobe and ffmpeg not found&#34; in d:
        return MSG_FFMPEG
    if &#34;403&#34; in d and (&#34;forbidden&#34; in d or &#34;http error 403&#34; in d or &#34;returned 403&#34; in d):
        return MSG_403
    if &#34;401&#34; in d and (&#34;unauthorized&#34; in d or &#34;http error 401&#34; in d or &#34;returned 401&#34; in d):
        return MSG_403
    if &#34;unsupported url&#34; in d:
        return MSG_UNSUPPORTED
    if &#34;404&#34; in d and (&#34;not found&#34; in d or &#34;http error 404&#34; in d):
        return MSG_404
    if &#34;no file produced&#34; in d:
        return MSG_NOFILE
    if &#34;not available in your country&#34; in d or &#34;geo&#34; in d and &#34;restrict&#34; in d:
        return MSG_GEO
    if (&#34;sign in&#34; in d or &#34;confirm you&#34; in d or &#34;not a bot&#34; in d
            or &#34;cookies&#34; in d or &#34;logged-in&#34; in d or &#34;login required&#34; in d):
        if &#34;youtube&#34; in d or &#34;youtu&#34; in d:
            return MSG_YT
        return MSG_PRIVATE
    if &#34;private video&#34; in d or &#34;members-only&#34; in d or &#34;requires authentication&#34; in d:
        return MSG_PRIVATE
    if &#34;timed out&#34; in d or &#34;timeout&#34; in d:
        return MSG_TIMEOUT
    if &#34;unable to download&#34; in d or &#34;connection&#34; in d or &#34;resolve&#34; in d or &#34;network&#34; in d:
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
            fail(job_id, MSG_TOO_BIG.format(limit=limit_text()), &#34;too big&#34;)
        except Stopped:
            fail(job_id, &#34;اتوقف.&#34;, &#34;stopped&#34;)
        except Exception as e:  # noqa: BLE001
            detail = str(e)
            with JOBS_LOCK:
                flags = dict(JOBS.get(job_id, {}).get(&#34;flags&#34;) or {})
            fail(job_id, arabic_error(detail, flags), detail)
        finally:
            try:
                (DOWNLOAD_DIR / (job_id + &#34;.cookies.txt&#34;)).unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                pass
            Q.task_done()


def fail(job_id, msg, detail):
    set_state(job_id, status=&#34;error&#34;, error=msg, detail=(detail or &#34;&#34;)[:600],
              finished_at=time.time())
    with JOBS_LOCK:
        job = JOBS.get(job_id)
    if job:
        shutil.rmtree(DOWNLOAD_DIR / job_id, ignore_errors=True)


def estimate_size(info):
    if not info:
        return 0
    total = 0
    for d in (info.get(&#34;requested_downloads&#34;) or [info]):
        total += d.get(&#34;filesize&#34;) or d.get(&#34;filesize_approx&#34;) or 0
    return int(total)


def looks_direct(url):
    path = urllib.parse.urlparse(url).path.lower()
    return path.endswith(MEDIA_EXT)


def direct_download(url, jdir, job_id, ctx=None):
    &#34;&#34;&#34;Plain HTTP download for direct media links yt-dlp&#39;s generic extractor chokes on.&#34;&#34;&#34;
    hdrs = {&#34;Accept&#34;: &#34;*/*&#34;, &#34;Accept-Language&#34;: &#34;en-US,en;q=0.9&#34;}
    hdrs.update(build_headers(url, ctx))
    host = (ctx or {}).get(&#34;host&#34;)
    if host and urllib.parse.urlparse(url).hostname == host and cookie_pairs(ctx):
        hdrs[&#34;Cookie&#34;] = &#34;; &#34;.join(k + &#34;=&#34; + v for k, v in cookie_pairs(ctx))
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=30) as r:
        total = int(r.headers.get(&#34;Content-Length&#34;) or 0)
        if total and total &gt; MAX_BYTES:
            raise TooBig()
        ctype = (r.headers.get(&#34;Content-Type&#34;) or &#34;&#34;).lower()
        name = &#34;&#34;
        cd = r.headers.get(&#34;Content-Disposition&#34;) or &#34;&#34;
        m = re.search(r&#39;filename\*?=(?:UTF-8\&#39;\&#39;)?&#34;?([^&#34;;]+)&#34;?&#39;, cd)
        if m:
            name = urllib.parse.unquote(m.group(1))
        if not name:
            name = os.path.basename(urllib.parse.urlparse(url).path) or &#34;video.mp4&#34;
        name = re.sub(r&#34;[^\w\s\-\.\(\)\[\]]+&#34;, &#34;&#34;, name).strip()[:80] or &#34;video.mp4&#34;
        if not os.path.splitext(name)[1]:
            name += &#34;.mp4&#34;
        dest = jdir / (&#34;raw_&#34; + name)
        got = 0
        started = time.time()
        set_state(job_id, status=&#34;downloading&#34;, percent=0, total=total,
                  title=os.path.splitext(name)[0])
        with open(dest, &#34;wb&#34;) as f:
            while True:
                chunk = r.read(1024 * 256)
                if not chunk:
                    break
                got += len(chunk)
                if got &gt; MAX_BYTES:
                    with JOBS_LOCK:
                        if job_id in JOBS:
                            JOBS[job_id][&#34;flags&#34;] = {&#34;too_big&#34;: True}
                    raise TooBig()
                f.write(chunk)
                speed = got / max(time.time() - started, 0.001)
                with JOBS_LOCK:
                    j = JOBS.get(job_id)
                    if j is None:
                        raise Stopped()
                    j[&#34;got&#34;] = got
                    j[&#34;speed&#34;] = speed
                    if total:
                        j[&#34;percent&#34;] = min(98, int(100 * got / total))
                        j[&#34;eta&#34;] = int((total - got) / speed) if speed else 0
    if not ctype.startswith(&#34;video/&#34;) and not ctype.startswith(&#34;audio/&#34;) and not ctype.startswith(&#34;application/&#34;):
        raise RuntimeError(&#34;not media&#34;)
    return dest


def remux(src, dest, ctx=None):
    if not FFMPEG:
        raise RuntimeError(&#34;ffmpeg not found&#34;)
    import subprocess
    cmd = [FFMPEG, &#34;-y&#34;, &#34;-loglevel&#34;, &#34;error&#34;, &#34;-nostdin&#34;]
    if str(src).startswith((&#34;http://&#34;, &#34;https://&#34;)):
        hdrs = build_headers(str(src), ctx)
        cmd += [&#34;-user_agent&#34;, hdrs.pop(&#34;User-Agent&#34;)]
        cmd += [&#34;-headers&#34;, &#34;&#34;.join(&#34;%s: %s\r\n&#34; % kv for kv in hdrs.items())]
        host = (ctx or {}).get(&#34;host&#34;)
        pairs = cookie_pairs(ctx or {})
        if host and pairs:
            cmd += [&#34;-cookies&#34;, &#34;&#34;.join(&#34;%s=%s; path=/; domain=%s;\r\n&#34; % (k, v, host) for k, v in pairs)]
    cmd += [&#34;-i&#34;, str(src), &#34;-c&#34;, &#34;copy&#34;, &#34;-movflags&#34;, &#34;+faststart&#34;, str(dest)]
    r = subprocess.run(cmd, capture_output=True, timeout=1800)
    if r.returncode != 0 or not dest.exists() or dest.stat().st_size == 0:
        raise RuntimeError(&#34;ffmpeg remux failed: &#34; + (r.stderr or b&#34;&#34;).decode(&#34;utf-8&#34;, &#34;ignore&#34;)[:300])
    return dest


def pick_file(jdir):
    best = None
    for p in jdir.iterdir():
        if not p.is_file() or p.name.endswith((&#34;.part&#34;, &#34;.ytdl&#34;, &#34;.temp&#34;)):
            continue
        if best is None or p.stat().st_size &gt; best.stat().st_size:
            best = p
    return best


def run_job(job_id):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
    if not job or job.get(&#34;cancel&#34;):
        return
    url = job[&#34;url&#34;]
    ctx = job.get(&#34;ctx&#34;) or {}
    jdir = DOWNLOAD_DIR / job_id
    jdir.mkdir(parents=True, exist_ok=True)

    free = shutil.disk_usage(str(DOWNLOAD_DIR)).free
    if free &lt; MIN_FREE:
        raise RuntimeError(&#34;disk&#34;)

    set_state(job_id, status=&#34;downloading&#34;, started_at=time.time(), percent=0)

    def hook(d):
        with JOBS_LOCK:
            j = JOBS.get(job_id)
        if j is None or j.get(&#34;cancel&#34;):
            raise Stopped()
        st = d.get(&#34;status&#34;)
        if st != &#34;downloading&#34;:
            return
        total = d.get(&#34;total_bytes&#34;) or d.get(&#34;total_bytes_estimate&#34;) or 0
        got = d.get(&#34;downloaded_bytes&#34;) or 0
        info = d.get(&#34;info_dict&#34;) or {}
        if got &gt; MAX_BYTES or (total and total &gt; MAX_BYTES):
            with JOBS_LOCK:
                if job_id in JOBS:
                    JOBS[job_id][&#34;flags&#34;] = {&#34;too_big&#34;: True}
            raise TooBig()
        pct = int(100 * got / total) if total else 0
        with JOBS_LOCK:
            j = JOBS.get(job_id)
            if j is None:
                return
            if pct &gt; j.get(&#34;percent&#34;, 0):
                j[&#34;percent&#34;] = min(pct, 98)
            if info.get(&#34;title&#34;):
                j[&#34;title&#34;] = info[&#34;title&#34;]
            j[&#34;speed&#34;] = d.get(&#34;speed&#34;) or 0
            j[&#34;eta&#34;] = d.get(&#34;eta&#34;) or 0
            j[&#34;got&#34;] = got
            j[&#34;total&#34;] = total

    def pp_hook(d):
        if d.get(&#34;status&#34;) in (&#34;started&#34;, &#34;processing&#34;):
            set_state(job_id, status=&#34;merging&#34;, percent=99)

    opts = {
        &#34;outtmpl&#34;: str(jdir / &#34;%(title).70B.%(ext)s&#34;),
        &#34;format&#34;: &#34;bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b&#34;,
        &#34;merge_output_format&#34;: &#34;mp4&#34;,
        &#34;postprocessors&#34;: [{&#34;key&#34;: &#34;FFmpegVideoRemuxer&#34;, &#34;preferedformat&#34;: &#34;mp4&#34;}],
        &#34;noplaylist&#34;: True,
        &#34;quiet&#34;: True,
        &#34;no_warnings&#34;: True,
        &#34;noprogress&#34;: True,
        &#34;retries&#34;: 5,
        &#34;fragment_retries&#34;: 5,
        &#34;concurrent_fragment_downloads&#34;: 3,
        &#34;socket_timeout&#34;: 30,
        &#34;progress_hooks&#34;: [hook],
        &#34;postprocessor_hooks&#34;: [pp_hook],
        &#34;cachedir&#34;: False,
        &#34;nopart&#34;: False,
        &#34;http_headers&#34;: build_headers(url, ctx),
    }
    cf = write_cookiefile(job_id, ctx)
    if cf:
        opts[&#34;cookiefile&#34;] = str(cf)
    if FFMPEG:
        opts[&#34;ffmpeg_location&#34;] = FFMPEG

    probe_opts = dict(opts)
    for k in (&#34;progress_hooks&#34;, &#34;postprocessor_hooks&#34;, &#34;postprocessors&#34;):
        probe_opts.pop(k, None)
    probe_opts[&#34;extract_flat&#34;] = False

    set_state(job_id, status=&#34;probing&#34;, percent=0)
    try:
        with yt_dlp.YoutubeDL(probe_opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except yt_dlp.utils.DownloadError as e:
        raise RuntimeError(str(e))

    if info and info.get(&#34;entries&#34;):
        entries = [x for x in info[&#34;entries&#34;] if x]
        if entries:
            info = entries[0]

    size = estimate_size(info)
    set_state(job_id, title=(info or {}).get(&#34;title&#34;) or &#34;&#34;,
              total=size, status=&#34;downloading&#34;, percent=0)
    if size and size &gt; MAX_BYTES:
        raise TooBig()

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info2 = ydl.extract_info(url, download=True)
    except yt_dlp.utils.DownloadError as e:
        with JOBS_LOCK:
            flags = dict(JOBS.get(job_id, {}).get(&#34;flags&#34;) or {})
        if flags.get(&#34;too_big&#34;):
            raise TooBig()
        if not looks_direct(url):
            raise RuntimeError(str(e))
        # direct media link the generic extractor could not open: fetch it ourselves
        set_state(job_id, status=&#34;downloading&#34;, percent=0)
        upath = urllib.parse.urlparse(url).path.lower()
        if upath.endswith(&#34;.m3u8&#34;):
            # a playlist has to be read from its own URL so segment links still resolve
            set_state(job_id, status=&#34;merging&#34;, percent=99, title=&#34;فيديو&#34;)
            remux(url, jdir / &#34;dl_video.mp4&#34;, ctx)
        else:
            raw = direct_download(url, jdir, job_id, ctx)
            ext = raw.suffix.lower()
            if ext in (&#34;.mp4&#34;, &#34;.m4v&#34;, &#34;.mov&#34;):
                raw.rename(jdir / (&#34;dl_&#34; + raw.name[4:]))
            else:
                set_state(job_id, status=&#34;merging&#34;, percent=99)
                out = jdir / (&#34;dl_&#34; + os.path.splitext(raw.name[4:])[0] + &#34;.mp4&#34;)
                remux(raw, out, ctx)
                raw.unlink(missing_ok=True)
        info2 = None

    if info2 and info2.get(&#34;entries&#34;):
        entries = [x for x in info2[&#34;entries&#34;] if x]
        if entries:
            info2 = entries[0]
    if info2:
        info = info2
    f = pick_file(jdir)
    if f is None:
        raise RuntimeError(&#34;no file produced&#34;)

    title = (info or {}).get(&#34;title&#34;) or f.stem
    safe = re.sub(r&#34;[^\w\s\-\.\(\)\[\]]+&#34;, &#34;&#34;, title, flags=re.UNICODE).strip()
    safe = re.sub(r&#34;\s+&#34;, &#34; &#34;, safe)[:70] or &#34;video&#34;
    filename = safe + f.suffix

    set_state(job_id, status=&#34;done&#34;, percent=100, file=str(f), filename=filename,
              size=f.stat().st_size, finished_at=time.time())


def cleanup_loop():
    while True:
        time.sleep(20)
        now = time.time()
        dead = []
        with JOBS_LOCK:
            for jid, j in JOBS.items():
                created = j.get(&#34;created&#34;, now)
                status = j.get(&#34;status&#34;)
                served = j.get(&#34;served_at&#34;)
                if status == &#34;done&#34; and served and now - served &gt; SERVE_GRACE:
                    dead.append(jid)
                elif status in (&#34;done&#34;, &#34;error&#34;) and now - created &gt; JOB_TTL:
                    dead.append(jid)
                elif status in (&#34;downloading&#34;, &#34;merging&#34;, &#34;queued&#34;) and now - created &gt; 3 * 3600:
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


@app.get(&#34;/&#34;)
def index():
    return PAGE, 200, {&#34;Content-Type&#34;: &#34;text/html; charset=utf-8&#34;}


@app.after_request
def cors(resp):
    &#34;&#34;&#34;الإضافة بتنده الـAPI من أصل تاني، فمحتاجة CORS.&#34;&#34;&#34;
    if request.path.startswith(&#34;/api/&#34;):
        resp.headers[&#34;Access-Control-Allow-Origin&#34;] = &#34;*&#34;
        resp.headers[&#34;Access-Control-Allow-Methods&#34;] = &#34;GET, POST, OPTIONS&#34;
        resp.headers[&#34;Access-Control-Allow-Headers&#34;] = &#34;Content-Type&#34;
        resp.headers[&#34;Access-Control-Max-Age&#34;] = &#34;86400&#34;
    return resp


@app.get(&#34;/healthz&#34;)
def healthz():
    return &#34;ok&#34;, 200, {&#34;Content-Type&#34;: &#34;text/plain; charset=utf-8&#34;}


@app.post(&#34;/api/start&#34;)
def start():
    data = request.get_json(silent=True) or {}
    url = (data.get(&#34;url&#34;) or &#34;&#34;).strip()
    if not re.match(r&#34;^https?://&#34;, url, re.I):
        return jsonify(error=&#34;حط لينك صحيح يبدأ بـ http&#34;), 400
    with JOBS_LOCK:
        active = sum(1 for j in JOBS.values() if j.get(&#34;status&#34;) in (&#34;queued&#34;, &#34;downloading&#34;, &#34;merging&#34;))
    if active &gt;= MAX_QUEUE:
        return jsonify(error=&#34;في طلبات كتير في الطابور دلوقتي. استنى شوية وجرب تاني.&#34;), 429
    jid = uuid.uuid4().hex[:12]
    with JOBS_LOCK:
        JOBS[jid] = {
            &#34;id&#34;: jid, &#34;url&#34;: url, &#34;status&#34;: &#34;queued&#34;, &#34;percent&#34;: 0,
            &#34;created&#34;: time.time(), &#34;title&#34;: &#34;&#34;, &#34;speed&#34;: 0, &#34;eta&#34;: 0,
            &#34;got&#34;: 0, &#34;total&#34;: 0, &#34;flags&#34;: {}, &#34;ctx&#34;: make_ctx(data),
        }
    Q.put(jid)
    return jsonify(id=jid)


@app.get(&#34;/api/job/&lt;jid&gt;&#34;)
def job_state(jid):
    with JOBS_LOCK:
        j = JOBS.get(jid)
        if not j:
            return jsonify(error=&#34;الطلب ده خلص واتمسح.&#34;), 404
        out = {
            &#34;id&#34;: jid, &#34;status&#34;: j[&#34;status&#34;], &#34;percent&#34;: j.get(&#34;percent&#34;, 0),
            &#34;title&#34;: j.get(&#34;title&#34;, &#34;&#34;), &#34;speed&#34;: j.get(&#34;speed&#34;, 0),
            &#34;eta&#34;: j.get(&#34;eta&#34;, 0), &#34;got&#34;: j.get(&#34;got&#34;, 0), &#34;total&#34;: j.get(&#34;total&#34;, 0),
            &#34;size&#34;: j.get(&#34;size&#34;, 0), &#34;error&#34;: j.get(&#34;error&#34;, &#34;&#34;),
            &#34;detail&#34;: j.get(&#34;detail&#34;, &#34;&#34;),
            &#34;filename&#34;: j.get(&#34;filename&#34;, &#34;&#34;),
        }
    if out[&#34;status&#34;] == &#34;done&#34;:
        out[&#34;url&#34;] = &#34;/api/file/&#34; + jid
    return jsonify(out)


@app.get(&#34;/api/file/&lt;jid&gt;&#34;)
def serve(jid):
    with JOBS_LOCK:
        j = JOBS.get(jid)
        if not j or j.get(&#34;status&#34;) != &#34;done&#34;:
            abort(404)
        if not j.get(&#34;served_at&#34;):
            j[&#34;served_at&#34;] = time.time()
        path = Path(j[&#34;file&#34;])
        name = j.get(&#34;filename&#34;) or path.name
    if not path.exists():
        abort(410)
    resp = send_file(str(path), as_attachment=True, download_name=name,
                     conditional=True, max_age=0)
    resp.headers[&#34;Accept-Ranges&#34;] = &#34;bytes&#34;
    resp.headers[&#34;Cache-Control&#34;] = &#34;no-store&#34;
    return resp


@app.post(&#34;/api/cancel/&lt;jid&gt;&#34;)
def cancel(jid):
    with JOBS_LOCK:
        j = JOBS.get(jid)
        if j:
            j[&#34;cancel&#34;] = True
    return jsonify(ok=True)


PAGE = &#34;&#34;&#34;&lt;!doctype html&gt;
&lt;html lang=&#34;ar&#34; dir=&#34;rtl&#34;&gt;
&lt;head&gt;
&lt;meta charset=&#34;utf-8&#34;&gt;
&lt;meta name=&#34;viewport&#34; content=&#34;width=device-width, initial-scale=1, viewport-fit=cover&#34;&gt;
&lt;title&gt;تنزيل فيديو&lt;/title&gt;
&lt;style&gt;
:root { color-scheme: dark; }
* { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
body { margin:0; min-height:100vh; background:#0e1116; color:#e8edf3;
  font: 17px/1.5 -apple-system, BlinkMacSystemFont, &#34;SF Arabic&#34;, &#34;Segoe UI&#34;, system-ui, sans-serif;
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
.bar &gt; i { display:block; height:100%; width:0; background:linear-gradient(90deg,#3d7dff,#63a4ff);
  transition:width .35s ease; }
.meta { display:flex; justify-content:space-between; font-size:13px; color:#93a1b3; margin-top:8px; }
.dl { display:block; text-align:center; margin-top:14px; padding:16px; background:#1f9d55;
  color:#fff; border-radius:12px; text-decoration:none; font-weight:700; font-size:17px; }
.err { margin-top:16px; background:#2a1518; border:1px solid #59222a; color:#ffb4b4;
  padding:14px; border-radius:12px; font-size:15px; line-height:1.6; display:none; }
.err.on { display:block; }
.foot { margin-top:18px; font-size:12.5px; color:#6b7787; line-height:1.7; }
&lt;/style&gt;
&lt;/head&gt;
&lt;body&gt;
&lt;div class=&#34;wrap&#34;&gt;
  &lt;h1&gt;تنزيل فيديو&lt;/h1&gt;
  &lt;div class=&#34;card&#34;&gt;
    &lt;label for=&#34;u&#34;&gt;لينك الصفحة أو لينك الفيديو&lt;/label&gt;
    &lt;div class=&#34;row&#34;&gt;
      &lt;input id=&#34;u&#34; type=&#34;url&#34; inputmode=&#34;url&#34; autocomplete=&#34;off&#34; autocapitalize=&#34;off&#34;
             spellcheck=&#34;false&#34; dir=&#34;ltr&#34; placeholder=&#34;https://...&#34;&gt;
      &lt;button class=&#34;paste&#34; id=&#34;p&#34;&gt;لصق&lt;/button&gt;
    &lt;/div&gt;
    &lt;button class=&#34;go&#34; id=&#34;g&#34;&gt;نزّل&lt;/button&gt;
    &lt;div class=&#34;hint&#34; id=&#34;h&#34;&gt;الصق اللينك واضغط نزّل. السيرفر بينزّل الفيديو ويلحمه، وبعدها بتنزّله على تليفونك.&lt;/div&gt;
  &lt;/div&gt;

  &lt;div class=&#34;box&#34; id=&#34;box&#34;&gt;
    &lt;div class=&#34;title&#34; id=&#34;t&#34;&gt;جاري التحضير…&lt;/div&gt;
    &lt;div class=&#34;bar&#34;&gt;&lt;i id=&#34;f&#34;&gt;&lt;/i&gt;&lt;/div&gt;
    &lt;div class=&#34;meta&#34;&gt;&lt;span id=&#34;l&#34;&gt;0%&lt;/span&gt;&lt;span id=&#34;r&#34;&gt;&lt;/span&gt;&lt;/div&gt;
    &lt;a class=&#34;dl&#34; id=&#34;d&#34; style=&#34;display:none&#34; href=&#34;#&#34;&gt;حمّل الفيديو&lt;/a&gt;
  &lt;/div&gt;

  &lt;div class=&#34;err&#34; id=&#34;e&#34;&gt;&lt;/div&gt;

  &lt;div class=&#34;foot&#34;&gt;
    الملف بيتشال من السيرفر بعد ما تنزّله أو بعد نص ساعة.&lt;br&gt;
    لو الموقع رافض التحميل من سيرفر (يوتيوب غالبًا) هتلاقي رسالة فوق.
  &lt;/div&gt;
&lt;/div&gt;
&lt;script&gt;
const u = document.getElementById(&#39;u&#39;), g = document.getElementById(&#39;g&#39;), p = document.getElementById(&#39;p&#39;);
const box = document.getElementById(&#39;box&#39;), t = document.getElementById(&#39;t&#39;), f = document.getElementById(&#39;f&#39;);
const l = document.getElementById(&#39;l&#39;), r = document.getElementById(&#39;r&#39;), d = document.getElementById(&#39;d&#39;);
const e = document.getElementById(&#39;e&#39;), h = document.getElementById(&#39;h&#39;);
let poll = null, cur = null;

p.onclick = async () =&gt; {
  try {
    const txt = await navigator.clipboard.readText();
    if (txt) { u.value = txt.trim(); u.focus(); }
  } catch (err) {
    u.focus();
  }
};

function mb(n) { return (n / 1048576).toFixed(n &gt; 104857600 ? 0 : 1) + &#39; ميجا&#39;; }
function fmtSpeed(s) { return s ? mb(s) + &#39;/ث&#39; : &#39;&#39;; }
function fmtEta(s) {
  if (!s || s &lt; 0) return &#39;&#39;;
  if (s &lt; 60) return &#39;باقي &#39; + Math.round(s) + &#39; ث&#39;;
  return &#39;باقي &#39; + Math.round(s / 60) + &#39; د&#39;;
}

function stop() { if (poll) { clearInterval(poll); poll = null; } }

function showErr(msg) {
  stop();
  e.textContent = msg;
  e.classList.add(&#39;on&#39;);
  g.disabled = false;
  g.textContent = &#39;نزّل&#39;;
}

async function start() {
  const url = u.value.trim();
  if (!/^https?:\\/\\//i.test(url)) { showErr(&#39;حط لينك صحيح يبدأ بـ http&#39;); return; }
  stop();
  e.classList.remove(&#39;on&#39;);
  d.style.display = &#39;none&#39;;
  box.classList.add(&#39;on&#39;);
  t.textContent = &#39;جاري التحضير…&#39;;
  f.style.width = &#39;0%&#39;; l.textContent = &#39;0%&#39;; r.textContent = &#39;&#39;;
  g.disabled = true; g.textContent = &#39;بيشتغل…&#39;;
  try {
    const res = await fetch(&#39;/api/start&#39;, {
      method: &#39;POST&#39;, headers: { &#39;Content-Type&#39;: &#39;application/json&#39; },
      body: JSON.stringify({ url })
    });
    const js = await res.json();
    if (!res.ok) { showErr(js.error || &#39;حصلت مشكلة.&#39;); return; }
    cur = js.id;
    tick();
    poll = setInterval(tick, 1200);
  } catch (err) {
    showErr(&#39;مش عارف أوصل للسيرفر. جرّب تاني.&#39;);
  }
}

async function tick() {
  if (!cur) return;
  try {
    const res = await fetch(&#39;/api/job/&#39; + cur, { cache: &#39;no-store&#39; });
    if (res.status === 404) { showErr(&#39;الطلب ده خلص واتمسح. ابدأ من جديد.&#39;); return; }
    const j = await res.json();
    if (j.title) t.textContent = j.title;
    if (j.status === &#39;queued&#39;) { t.textContent = &#39;في الطابور…&#39;; l.textContent = &#39;0%&#39;; }
    if (j.status === &#39;probing&#39;) { l.textContent = &#39;بيحضر…&#39;; r.textContent = &#39;&#39;; }
    if (j.status === &#39;downloading&#39;) {
      f.style.width = (j.percent || 0) + &#39;%&#39;;
      l.textContent = (j.percent || 0) + &#39;%&#39;;
      const parts = [];
      if (j.speed) parts.push(fmtSpeed(j.speed));
      if (j.eta) parts.push(fmtEta(j.eta));
      if (j.total) parts.push(mb(j.total));
      r.textContent = parts.join(&#39; · &#39;);
    }
    if (j.status === &#39;merging&#39;) {
      f.style.width = &#39;99%&#39;; l.textContent = &#39;بيلحم…&#39;; r.textContent = &#39;&#39;;
    }
    if (j.status === &#39;done&#39;) {
      stop();
      f.style.width = &#39;100%&#39;; l.textContent = &#39;خلص&#39;; r.textContent = mb(j.size);
      d.href = j.url; d.style.display = &#39;block&#39;;
      g.disabled = false; g.textContent = &#39;نزّل تاني&#39;;
    }
    if (j.status === &#39;error&#39;) { showErr(j.error || &#39;حصلت مشكلة.&#39;); }
  } catch (err) { /* keep polling */ }
}

g.onclick = start;
u.addEventListener(&#39;keydown&#39;, ev =&gt; { if (ev.key === &#39;Enter&#39;) start(); });
&lt;/script&gt;
&lt;/body&gt;
&lt;/html&gt;
&#34;&#34;&#34;

if __name__ == &#34;__main__&#34;:
    app.run(host=&#34;0.0.0.0&#34;, port=int(os.environ.get(&#34;PORT&#34;) or os.environ.get(&#34;SERVER_PORT&#34;) or &#34;8080&#34;), threaded=True)
</code></pre>

</body></html>