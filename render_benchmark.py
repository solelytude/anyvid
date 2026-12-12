"""Isolated browser-upload benchmark using AnyVid's real profile-1 encoder."""
from __future__ import annotations
import asyncio, ipaddress, os, shutil, socket, subprocess, tempfile, threading, time, uuid
from urllib.parse import urljoin, urlsplit
from pathlib import Path
from typing import Any
from fastapi import FastAPI, HTTPException, Request
from starlette.datastructures import UploadFile as StarletteUploadFile
import httpx
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from encoder import EncodingError, encode_profile1, probe_video

MAX_UPLOAD_BYTES = 25 * 1024 * 1024
UPLOAD_ROOT = Path("/tmp/anyvid-benchmark/uploads")
JOB_ROOT = Path("/tmp/anyvid-benchmark/jobs")
UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)
JOB_ROOT.mkdir(parents=True, exist_ok=True)
TOKEN = os.environ.get("BENCHMARK_TOKEN", "").strip()
if len(TOKEN) < 24:
    raise RuntimeError("BENCHMARK_TOKEN is required and must contain at least 24 characters.")
app = FastAPI(title="AnyVid Render Benchmark", docs_url=None, redoc_url=None)
lock = threading.Lock()
uploads: dict[str, dict[str, Any]] = {}
jobs: dict[str, dict[str, Any]] = {}
active_job_id: str | None = None

PAGE = r"""<!doctype html>
<html lang="fa" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>AnyVid Render Benchmark</title>
<style>
:root{color-scheme:dark;font-family:Segoe UI,Tahoma,sans-serif;background:#17191c;color:#e8e9eb}*{box-sizing:border-box}body{margin:0;padding:28px 16px;display:flex;justify-content:center}main{width:min(720px,100%)}h1{font-size:23px}.panel{background:#22262b;border:1px solid #383e46;border-radius:12px;padding:18px;margin:16px 0}p{color:#aeb4bc;line-height:1.8}.small{font-size:12px;color:#929ba6}label{display:block;margin:10px 0 7px}input{width:100%;padding:12px;border:1px solid #444c56;border-radius:8px;background:#171a1e;color:#eee}button{border:0;border-radius:8px;padding:11px 16px;background:#a9e7a2;color:#142014;font-weight:650;cursor:pointer;margin:8px 5px 0 0}button.secondary{background:#3a424c;color:#f1f3f5}button:disabled{opacity:.45}.status{white-space:pre-wrap;line-height:1.8;margin-top:12px}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}.metric{background:#191d21;padding:12px;border-radius:8px}.metric span{display:block;color:#9da6b1;font-size:12px}.metric strong{display:block;font-size:18px;margin-top:5px}.hidden{display:none}.or{text-align:center;color:#8f98a3;margin:14px 0}.diag{background:#191d21;border-radius:8px;padding:12px;margin-top:12px;white-space:pre-wrap;direction:ltr;text-align:left;font:12px/1.7 Consolas,monospace;overflow-wrap:anywhere}.download-link{display:inline-block;margin-top:12px;color:#a9e7a2;direction:ltr;overflow-wrap:anywhere}
</style></head><body><main>
<h1>AnyVid — آزمایش قدرت پردازش Render</h1>
<p>ویدئو را یا از کامپیوتر انتخاب کن یا لینک مستقیم آن را وارد کن. فایل فقط موقتاً روی Render ذخیره می‌شود.</p>
<div class="panel">
<label>رمز آزمایش (BENCHMARK_TOKEN)</label><input id="token" type="password" autocomplete="off" placeholder="رمز تنظیم‌شده در Render">
<label>آپلود از کامپیوتر (حداکثر ۲۵ مگابایت)</label><input id="file" type="file" accept="video/*,.mp4,.mov,.mkv,.webm,.m4v">
<button id="upload">آپلود فایل انتخاب‌شده</button>
<div class="or">— یا —</div>
<label>لینک مستقیم ویدئو (HTTPS)</label><input id="remoteUrl" type="url" inputmode="url" placeholder="https://example.com/video.mp4" dir="ltr">
<button id="remote" class="secondary">دریافت ویدئو از لینک</button>
<div id="uploadStatus" class="status"></div><div id="diagnostics" class="diag hidden"></div>
<p class="small">لینک باید بدون نیاز به ورود به حساب کاربری، مستقیماً فایل را ارائه کند. لینک‌های دارای توکن محرمانه، به‌ویژه لینک دانلود تلگرام که Bot Token داخل آن است، وارد نکن.</p>
</div>
<div id="videoPanel" class="panel hidden"><strong>مشخصات ویدئوی دریافت‌شده</strong><div id="videoInfo" class="status"></div>
<p class="small">هر دو آزمایش از تابع واقعی encode_profile1 در encoder.py استفاده می‌کنند و تنظیمات اصلی انکودر تغییر نمی‌کنند.</p>
<button id="single">آزمایش تک‌گذره‌ای</button><button id="two" class="secondary">آزمایش دوگذره‌ای</button><button id="delete" class="secondary">حذف فایل ورودی</button>
<div id="jobStatus" class="status"></div><div id="metrics" class="grid hidden"></div></div>
<div class="panel"><strong>نکات</strong><p class="small">صفحه را تا پایان دریافت و انکود باز نگه دار؛ هر سه ثانیه وضعیت بررسی می‌شود. Restart سرویس رایگان ممکن است آزمایش را متوقف کند.</p><p class="small">RAM به‌صورت نمونه‌برداری‌شده و CPU از آمار cgroup محاسبه می‌شود.</p></div>
<script>
const $=id=>document.getElementById(id);let uploadId=null,jobId=null;
function auth(){return {'Authorization':'Bearer '+$('token').value.trim()};}
function showUpload(j){uploadId=j.upload_id;if(j.diagnostics){$('diagnostics').textContent=formatDiagnostics(j.diagnostics);$('diagnostics').classList.remove('hidden');}else{$('diagnostics').classList.add('hidden');}$('videoInfo').textContent=j.filename+'\nحجم: '+(j.size_bytes/1048576).toFixed(2)+' MiB\nمدت: '+j.duration_seconds.toFixed(2)+' ثانیه\nابعاد: '+j.width+' × '+j.height+'\nصدا: '+(j.has_audio?'دارد':'ندارد');$('videoPanel').classList.remove('hidden');$('uploadStatus').textContent='دریافت و بررسی ویدئو موفق بود.';}
function formatDiagnostics(d){const lines=['گزارش تشخیصی دریافت از URL',`زمان کل: ${d.total_seconds.toFixed(2)} s`,`حجم دریافت‌شده: ${(d.bytes_received/1048576).toFixed(2)} MiB`,`سرعت متوسط: ${d.average_kib_per_second.toFixed(1)} KiB/s`,`زمان تا اولین بایت: ${d.time_to_first_byte_seconds===null?'—':d.time_to_first_byte_seconds.toFixed(2)+' s'}`,`مهلت کل: ${d.deadline_seconds} s`];for(const h of d.hops){lines.push('',`Hop ${h.number}: ${h.host}`,`DNS validation: ${h.dns_validation_seconds.toFixed(3)} s`,`Request → response headers: ${h.request_to_headers_seconds===null?'—':h.request_to_headers_seconds.toFixed(3)+' s'}`,`Status: ${h.status??'—'}`,`Body transfer: ${h.transfer_seconds.toFixed(2)} s`,`Bytes: ${h.bytes_received}`,`Average: ${h.average_kib_per_second.toFixed(1)} KiB/s`);}return lines.join('\n');}
async function responseJson(r){let j={};try{j=await r.json();}catch{}if(!r.ok)throw Error(j.detail||('HTTP '+r.status));return j;}
$('upload').onclick=async()=>{const f=$('file').files[0];if(!f){$('uploadStatus').textContent='ابتدا فایل را انتخاب کن.';return;}if(f.size>25*1024*1024){$('uploadStatus').textContent='حداکثر حجم ۲۵ مگابایت است.';return;}if(!$('token').value.trim()){$('uploadStatus').textContent='رمز را وارد کن.';return;}
$('upload').disabled=true;$('remote').disabled=true;$('uploadStatus').textContent='در حال آپلود فایل به Render…';try{const d=new FormData();d.append('file',f);const r=await fetch('/api/upload',{method:'POST',headers:auth(),body:d});showUpload(await responseJson(r));}catch(e){$('uploadStatus').textContent='خطا: '+e.message;}finally{$('upload').disabled=false;$('remote').disabled=false;}};
$('remote').onclick=async()=>{const url=$('remoteUrl').value.trim();if(!url){$('uploadStatus').textContent='لینک مستقیم را وارد کن.';return;}if(!$('token').value.trim()){$('uploadStatus').textContent='رمز را وارد کن.';return;}
$('upload').disabled=true;$('remote').disabled=true;$('uploadStatus').textContent='Render در حال دریافت فایل از لینک است…';try{const r=await fetch('/api/remote-upload',{method:'POST',headers:{...auth(),'Content-Type':'application/json'},body:JSON.stringify({url})});showUpload(await responseJson(r));}catch(e){$('uploadStatus').textContent='خطا: '+e.message;}finally{$('upload').disabled=false;$('remote').disabled=false;}};
async function start(mode){if(!uploadId)return;$('single').disabled=$('two').disabled=true;$('jobStatus').textContent='در حال شروع…';$('metrics').classList.add('hidden');try{const r=await fetch('/api/run/'+uploadId,{method:'POST',headers:{...auth(),'Content-Type':'application/json'},body:JSON.stringify({mode})});const j=await responseJson(r);jobId=j.job_id;poll();}catch(e){$('jobStatus').textContent='خطا: '+e.message;$('single').disabled=$('two').disabled=false;}}
$('single').onclick=()=>start('single');$('two').onclick=()=>start('two');
function showMetrics(m,j){const a=[['زمان انکود',m.wall_seconds.toFixed(2)+' ثانیه'],['سرعت نسبت به زمان ویدئو',m.realtime_factor.toFixed(2)+'×'],['میانگین CPU',m.average_cpu_one_core_percent.toFixed(1)+'% از یک هسته'],['زمان CPU',m.cpu_seconds.toFixed(2)+' ثانیه'],['بیشترین RAM',m.peak_ram_mb.toFixed(1)+' MiB'],['حجم خروجی',(m.output_bytes/1048576).toFixed(2)+' MiB']];$('metrics').innerHTML=a.map(x=>'<div class="metric"><span>'+x[0]+'</span><strong>'+x[1]+'</strong></div>').join('')+'<div class="metric"><span>لینک بررسی خروجی (۳۰ دقیقه)</span><a class="download-link" href="'+j.output_url+'" target="_blank" rel="noopener">Open encoded video</a></div>';$('metrics').classList.remove('hidden');}
async function poll(){if(!jobId)return;try{const r=await fetch('/api/job/'+jobId,{headers:auth()});const j=await responseJson(r);$('jobStatus').textContent=j.message||j.status;if(j.status==='completed'){showMetrics(j.metrics,j);$('single').disabled=$('two').disabled=false;jobId=null;return;}if(j.status==='failed'){$('jobStatus').textContent='آزمایش ناموفق:\n'+j.error;$('single').disabled=$('two').disabled=false;jobId=null;return;}}catch(e){$('jobStatus').textContent='خطا در دریافت وضعیت: '+e.message;}setTimeout(poll,3000);}
$('delete').onclick=async()=>{if(!uploadId||!confirm('فایل ورودی حذف شود؟'))return;try{const r=await fetch('/api/delete/'+uploadId,{method:'DELETE',headers:auth()});await responseJson(r);uploadId=null;$('videoPanel').classList.add('hidden');$('uploadStatus').textContent='فایل موقت حذف شد.';}catch(e){$('jobStatus').textContent='خطا: '+e.message;}};
</script></main></body></html>"""

def authorize(request: Request) -> None:
    if request.headers.get("authorization", "") != f"Bearer {TOKEN}":
        raise HTTPException(status_code=401, detail="رمز آزمایش صحیح نیست.")

def cg(path: str) -> int | None:
    try: return int(Path(path).read_text().strip())
    except (OSError, ValueError): return None

def cpu_usec() -> int | None:
    try:
        for line in Path("/sys/fs/cgroup/cpu.stat").read_text().splitlines():
            key, value = line.split()
            if key == "usage_usec": return int(value)
    except (OSError, ValueError): pass
    return None

def cpu_quota() -> float | None:
    try:
        q, p = Path("/sys/fs/cgroup/cpu.max").read_text().split()
        return None if q == "max" else int(q) / int(p)
    except (OSError, ValueError, ZeroDivisionError): return None

def ffmpeg_version() -> str:
    try:
        r = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True, timeout=10)
        return r.stdout.splitlines()[0] if r.stdout else "unavailable"
    except Exception: return "unavailable"

@app.get("/", response_class=HTMLResponse)
async def home() -> str: return PAGE

@app.get("/health")
async def health() -> dict[str, Any]:
    return {"status":"ok","ffmpeg":ffmpeg_version(),"cpu_quota_cores":cpu_quota(),
            "memory_limit_bytes":cg("/sys/fs/cgroup/memory.max")}


def validate_remote_url(url: str) -> str:
    try:
        parts = urlsplit(url.strip())
        if parts.scheme.lower() != "https" or not parts.hostname:
            raise ValueError("فقط لینک مستقیم HTTPS پذیرفته می‌شود.")
        if parts.username or parts.password:
            raise ValueError("لینک نباید شامل نام کاربری یا رمز باشد.")
        if parts.port not in (None, 443):
            raise ValueError("فقط پورت استاندارد HTTPS پذیرفته می‌شود.")
        host = parts.hostname.rstrip(".").lower()
        if host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
            raise ValueError("آدرس محلی مجاز نیست.")
        addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        if not addresses:
            raise ValueError("دامنه به IP عمومی قابل دسترسی تبدیل نشد.")
        for item in addresses:
            address = ipaddress.ip_address(item[4][0].split("%")[0])
            if not address.is_global:
                raise ValueError("آدرس‌های خصوصی یا داخلی مجاز نیستند.")
        return url.strip()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, f"لینک معتبر نیست یا میزبان عمومی نیست: {exc}") from exc


async def download_remote_video(url: str, destination: Path) -> tuple[int, str, dict[str, Any]]:
    started = time.monotonic()
    deadline_seconds = 1200
    total = 0
    filename = "remote-video"
    hops: list[dict[str, Any]] = []
    first_byte_seconds = None
    try:
        async with asyncio.timeout(deadline_seconds):
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(30.0, connect=15.0),
                follow_redirects=False, trust_env=False
            ) as client:
                current_url = url.strip()
                for redirect_count in range(6):
                    dns_started = time.monotonic()
                    current_url = validate_remote_url(current_url)
                    dns_elapsed = time.monotonic() - dns_started
                    host = (urlsplit(current_url).hostname or "")[:200]
                    hop = {
                        "number": redirect_count + 1, "host": host,
                        "dns_validation_seconds": dns_elapsed,
                        "request_to_headers_seconds": None, "status": None,
                        "transfer_seconds": 0.0, "bytes_received": 0,
                        "average_kib_per_second": 0.0,
                    }
                    request_started = time.monotonic()
                    async with client.stream("GET", current_url, headers={
                        "User-Agent": "AnyVid-Render-Benchmark/1.0",
                        "Accept": "video/*,application/octet-stream;q=0.9,*/*;q=0.1"
                    }) as response:
                        headers_elapsed = time.monotonic() - request_started
                        hop["request_to_headers_seconds"] = headers_elapsed
                        hop["status"] = response.status_code
                        if first_byte_seconds is None:
                            first_byte_seconds = time.monotonic() - started
                        if response.status_code in (301, 302, 303, 307, 308):
                            hops.append(hop)
                            location = response.headers.get("location")
                            if not location or redirect_count >= 5:
                                raise HTTPException(400, "تعداد تغییرمسیرهای لینک بیش از حد مجاز است.")
                            current_url = urljoin(current_url, location)
                            continue
                        if response.status_code != 200:
                            hops.append(hop)
                            raise HTTPException(400, f"سرور لینک، وضعیت HTTP {response.status_code} برگرداند.")
                        declared = response.headers.get("content-length")
                        if declared:
                            try:
                                if int(declared) > MAX_UPLOAD_BYTES:
                                    raise HTTPException(413, "حجم فایل لینک‌شده بیشتر از ۲۵ مگابایت است.")
                            except ValueError:
                                pass
                        disposition = response.headers.get("content-disposition", "")
                        if "filename=" in disposition:
                            filename = disposition.split("filename=", 1)[1].strip().strip('"').split(";")[0]
                        else:
                            filename = Path(urlsplit(current_url).path).name or filename
                        transfer_started = time.monotonic()
                        with destination.open("wb") as target:
                            async for chunk in response.aiter_bytes(256 * 1024):
                                total += len(chunk)
                                hop["bytes_received"] += len(chunk)
                                if total > MAX_UPLOAD_BYTES:
                                    raise HTTPException(413, "حجم فایل لینک‌شده بیشتر از ۲۵ مگابایت است.")
                                target.write(chunk)
                        hop["transfer_seconds"] = time.monotonic() - transfer_started
                        hop["average_kib_per_second"] = (
                            hop["bytes_received"] / 1024 / max(hop["transfer_seconds"], .001)
                        )
                        hops.append(hop)
                        if total == 0:
                            raise HTTPException(400, "فایل دریافتی خالی است.")
                        elapsed = max(time.monotonic() - started, .001)
                        diagnostics = {
                            "total_seconds": elapsed, "bytes_received": total,
                            "average_kib_per_second": total / 1024 / elapsed,
                            "time_to_first_byte_seconds": first_byte_seconds,
                            "deadline_seconds": deadline_seconds, "hops": hops,
                        }
                        return total, Path(filename).name[:180], diagnostics
                raise HTTPException(400, "لینک پس از چند تغییرمسیر به فایل نرسید.")
    except TimeoutError as exc:
        destination.unlink(missing_ok=True)
        raise HTTPException(408, f"مهلت کل دریافت ({deadline_seconds} ثانیه) به پایان رسید.") from exc
    except HTTPException:
        destination.unlink(missing_ok=True)
        raise
    except httpx.TimeoutException as exc:
        destination.unlink(missing_ok=True)
        raise HTTPException(408, "اتصال یا دریافت داده برای بیش از ۳۰ ثانیه متوقف ماند.") from exc
    except Exception as exc:
        destination.unlink(missing_ok=True)
        raise HTTPException(400, f"دریافت فایل از لینک ناموفق بود: {type(exc).__name__}") from exc

@app.post("/api/remote-upload")
async def remote_upload(request: Request) -> dict[str, Any]:
    authorize(request)
    try:
        body = await request.json()
        source_url = body.get("url", "")
    except Exception as exc:
        raise HTTPException(400, "درخواست نامعتبر است.") from exc
    if not isinstance(source_url, str) or not source_url.strip():
        raise HTTPException(400, "لینک مستقیم را وارد کنید.")
    validate_remote_url(source_url)
    uid = uuid.uuid4().hex
    destination = UPLOAD_ROOT / f"{uid}.video"
    size, filename, diagnostics = await download_remote_video(source_url, destination)
    try:
        info = await probe_video(str(destination))
    except Exception as exc:
        destination.unlink(missing_ok=True)
        raise HTTPException(400, f"فایل لینک‌شده ویدئوی معتبر نیست: {exc}") from exc
    with lock:
        uploads[uid] = {"path": str(destination), "filename": filename,
                        "size_bytes": size, "info": info}
    return {"upload_id": uid, "filename": filename, "size_bytes": size,
            "duration_seconds": info.duration_seconds, "width": info.width,
            "height": info.height, "has_audio": info.has_audio, "diagnostics": diagnostics}


@app.post("/api/upload")
async def upload(request: Request) -> dict[str, Any]:
    authorize(request)
    length = request.headers.get("content-length")
    if length:
        try:
            if int(length) > MAX_UPLOAD_BYTES + 1024*1024:
                raise HTTPException(413, "حجم درخواست بیش از حد مجاز است.")
        except ValueError as exc: raise HTTPException(400, "Content-Length نامعتبر است.") from exc
    form = await request.form()
    file = form.get("file")
    if not isinstance(file, StarletteUploadFile):
        raise HTTPException(400, "فایل آپلودشده دریافت نشد.")
    uid = uuid.uuid4().hex
    ext = Path(file.filename or "video.mp4").suffix.lower()
    if ext not in {".mp4",".m4v",".mov",".mkv",".webm",".avi",".3gp"}: ext = ".video"
    dest = UPLOAD_ROOT / (uid + ext)
    size = 0
    try:
        with dest.open("wb") as out:
            while True:
                chunk = await file.read(1024*1024)
                if not chunk: break
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES: raise HTTPException(413, "حداکثر حجم فایل ۲۵ مگابایت است.")
                out.write(chunk)
        info = await probe_video(str(dest))
    except HTTPException:
        dest.unlink(missing_ok=True); raise
    except Exception as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(400, f"فایل ویدئویی معتبر نیست: {exc}") from exc
    finally: await file.close()
    with lock:
        uploads[uid] = {"path":str(dest),"filename":Path(file.filename or dest.name).name,
                        "size_bytes":size,"info":info}
    return {"upload_id":uid,"filename":Path(file.filename or dest.name).name,"size_bytes":size,
            "duration_seconds":info.duration_seconds,"width":info.width,"height":info.height,
            "has_audio":info.has_audio}

def worker(jid: str, uid: str, mode: str) -> None:
    global active_job_id
    with lock:
        item = uploads.get(uid)
        if not item:
            jobs[jid].update(status="failed",error="فایل ورودی پیدا نشد.")
            active_job_id = None
            return
        src, info = item["path"], item["info"]
    outdir = Path(tempfile.mkdtemp(prefix=jid+"-",dir=JOB_ROOT))
    output = outdir / "encoded.mp4"
    stop = threading.Event()
    sampled = {"peak":0}
    cpu0, start = cpu_usec(), time.monotonic()
    def sample() -> None:
        while not stop.is_set():
            value = cg("/sys/fs/cgroup/memory.current")
            if value is not None: sampled["peak"] = max(sampled["peak"],value)
            stop.wait(.25)
    monitor = threading.Thread(target=sample,daemon=True); monitor.start()
    with lock: jobs[jid].update(status="running",message=f"در حال انکود ({mode})…")
    try:
        asyncio.run(encode_profile1(input_path=src,output_path=str(output),use_two_pass=(mode=="two")))
        wall = max(time.monotonic()-start,.001)
        cpu1 = cpu_usec()
        cpu_s = max(cpu1-cpu0,0)/1_000_000 if cpu0 is not None and cpu1 is not None else 0.0
        result = {"wall_seconds":wall,"cpu_seconds":cpu_s,
                  "average_cpu_one_core_percent":cpu_s/wall*100,
                  "peak_ram_mb":sampled["peak"]/(1024*1024),
                  "output_bytes":output.stat().st_size,
                  "realtime_factor":info.duration_seconds/wall,"cpu_quota_cores":cpu_quota()}
        public_output = JOB_ROOT / f"{jid}.mp4"
        shutil.move(str(output), str(public_output))
        output_key = uuid.uuid4().hex + uuid.uuid4().hex
        expiry_timer = threading.Timer(1800, lambda: public_output.unlink(missing_ok=True))
        expiry_timer.daemon = True
        expiry_timer.start()
        with lock:
            jobs[jid].update(
                status="completed", message=f"آزمایش {mode} با موفقیت پایان یافت.",
                metrics=result, output_path=str(public_output), output_key=output_key,
                output_expires_at=time.time() + 1800,
                output_url=f"/api/output/{jid}/{output_key}"
            )
    except Exception as exc:
        with lock: jobs[jid].update(status="failed",error=str(exc)[-4000:])
    finally:
        stop.set(); monitor.join(timeout=2); shutil.rmtree(outdir,ignore_errors=True)
        with lock: active_job_id = None

@app.post("/api/run/{uid}")
async def start(uid: str, request: Request) -> JSONResponse:
    global active_job_id
    authorize(request)
    try: body = await request.json()
    except Exception as exc: raise HTTPException(400,"درخواست نامعتبر است.") from exc
    mode = body.get("mode")
    if mode not in {"single","two"}: raise HTTPException(400,"نوع آزمایش نامعتبر است.")
    with lock:
        if uid not in uploads: raise HTTPException(404,"فایل آپلودشده پیدا نشد.")
        if active_job_id is not None: raise HTTPException(409,"یک آزمایش دیگر در حال اجراست.")
        jid = uuid.uuid4().hex
        jobs[jid] = {"status":"queued","mode":mode,"created_at":time.time()}
        active_job_id = jid
    threading.Thread(target=worker,args=(jid,uid,mode),daemon=True).start()
    return JSONResponse({"job_id":jid,"status":"queued"})

@app.get("/api/job/{jid}")
async def status(jid: str, request: Request) -> dict[str, Any]:
    authorize(request)
    with lock:
        item = jobs.get(jid)
        if not item: raise HTTPException(404,"شناسه آزمایش پیدا نشد.")
        return dict(item)

@app.delete("/api/delete/{uid}")
async def delete(uid: str, request: Request) -> dict[str,str]:
    authorize(request)
    with lock:
        if active_job_id is not None: raise HTTPException(409,"تا پایان آزمایش امکان حذف وجود ندارد.")
        item = uploads.pop(uid,None)
    if not item: raise HTTPException(404,"فایل پیدا نشد.")
    Path(item["path"]).unlink(missing_ok=True)
    return {"status":"deleted"}


@app.get("/api/output/{jid}/{key}")
async def output_video(jid: str, key: str) -> FileResponse:
    import hmac
    with lock:
        item = jobs.get(jid)
        if not item or item.get("status") != "completed":
            raise HTTPException(404, "فایل خروجی پیدا نشد.")
        if not hmac.compare_digest(str(item.get("output_key", "")), key):
            raise HTTPException(404, "فایل خروجی پیدا نشد.")
        if time.time() > float(item.get("output_expires_at", 0)):
            Path(item.get("output_path", "")).unlink(missing_ok=True)
            raise HTTPException(410, "مهلت لینک فایل خروجی به پایان رسیده است.")
        path = Path(item["output_path"])
        if not path.is_file():
            raise HTTPException(404, "فایل خروجی دیگر روی سرور موجود نیست.")
    return FileResponse(path, media_type="video/mp4", filename="anyvid-encoded.mp4")
