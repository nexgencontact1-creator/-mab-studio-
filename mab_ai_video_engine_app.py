from __future__ import annotations

import json
import mimetypes
import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional
from urllib.parse import parse_qs, unquote, urlparse

try:
    from PIL import Image, ImageDraw, ImageFont
except Exception:
    Image = None
    ImageDraw = None
    ImageFont = None

try:
    import imageio.v2 as imageio
except Exception:
    imageio = None

try:
    from pydantic import BaseModel, Field
except Exception:
    class BaseModel:
        def __init__(self, **kwargs):
            annotations = getattr(self, "__annotations__", {})
            for key in annotations:
                setattr(self, key, kwargs.get(key, getattr(self.__class__, key, None)))
        def model_dump(self):
            return dict(self.__dict__)
    def Field(default=None, **_):
        return default

try:
    from fastapi import FastAPI, HTTPException
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.responses import FileResponse, HTMLResponse
    FASTAPI_AVAILABLE = True
except Exception:
    FastAPI = None
    HTTPException = Exception
    CORSMiddleware = None
    HTMLResponse = None
    FileResponse = None
    FASTAPI_AVAILABLE = False

VideoMode = Literal["text_to_video", "image_to_video", "avatar_video"]
AspectRatio = Literal["16:9", "9:16", "1:1"]
ProviderName = Literal["mock", "local"]
AvatarStyle = Literal["ultra_real", "anime"]

def resolve_base_dir() -> Path:
    file_name = globals().get("__file__")
    if file_name:
        return Path(file_name).resolve().parent
    return Path(os.getcwd()).resolve()

BASE_DIR = resolve_base_dir()
OUTPUT_DIR = BASE_DIR / "outputs"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

AVATAR_LIBRARY = {f"real_avatar_{i}": {"style": "ultra_real", "name": f"Real Avatar {i}"} for i in range(1, 1001)}
AVATAR_LIBRARY.update({f"anime_avatar_{i}": {"style": "anime", "name": f"Anime Avatar {i}"} for i in range(1, 1001)})

class JobStatus(str, Enum):
    queued = "queued"
    running = "running"
    completed = "completed"
    failed = "failed"

class CreateVideoRequest(BaseModel):
    prompt: str = Field(...)
    mode: VideoMode = "avatar_video"
    aspect_ratio: AspectRatio = "9:16"
    duration_seconds: int = 5
    provider: ProviderName = "local"
    image_url: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    avatar_id: Optional[str] = "real_avatar_1"
    avatar_style: Optional[AvatarStyle] = None
    script: Optional[str] = None

class JobView(BaseModel):
    id: str
    status: str
    provider: str
    mode: str
    prompt: str
    progress: int
    created_at: float
    updated_at: float
    output_url: Optional[str] = None
    error: Optional[str] = None
    avatar_id: Optional[str] = None
    avatar_style: Optional[str] = None

from dataclasses import dataclass

@dataclass
class Job:
    id: str
    request: CreateVideoRequest
    status: JobStatus = JobStatus.queued
    progress: int = 0
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    output_url: Optional[str] = None
    error: Optional[str] = None

    def to_view(self):
        return {
            "id": self.id,
            "status": self.status.value,
            "provider": self.request.provider,
            "mode": self.request.mode,
            "prompt": self.request.prompt,
            "progress": self.progress,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "output_url": self.output_url,
            "error": self.error,
            "avatar_id": self.request.avatar_id,
            "avatar_style": self.request.avatar_style,
        }

JOBS: Dict[str, Job] = {}

class ProviderError(Exception): pass
class ValidationError(Exception): pass

def get_canvas_size(aspect_ratio: str):
    if aspect_ratio == "9:16":
        return 720, 1280
    if aspect_ratio == "1:1":
        return 1024, 1024
    return 1280, 720

def build_text_lines(text: str, max_chars: int = 26):
    words = (text or "").split()
    if not words:
        return [""]
    lines, current = [], ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if len(candidate) <= max_chars:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines[:5]

def render_demo_video(job: Job) -> str:
    if Image is None or ImageDraw is None or imageio is None:
        raise ProviderError("Installe pillow et imageio")
    width, height = get_canvas_size(job.request.aspect_ratio)
    avatar = AVATAR_LIBRARY.get(job.request.avatar_id or "", {"name": "MAB Avatar", "style": "ultra_real"})
    font = ImageFont.load_default() if ImageFont is not None else None
    output_gif = OUTPUT_DIR / f"{job.id}.gif"
    title_lines = build_text_lines(job.request.prompt, 24)
    script_lines = build_text_lines(job.request.script or "Marketing video generated locally", 28)
    frames = []
    total_frames = max(24, int(job.request.duration_seconds * 8))
    for index in range(total_frames):
        t = index / max(1, total_frames - 1)
        image = Image.new("RGB", (width, height), (int(30 + 90*t), int(20 + 110*(1-t)), int(70 + 140*t)))
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((40, 40, width - 40, height - 40), radius=36, outline=(255,255,255), width=3)
        draw.rounded_rectangle((60, int(height*0.58), width-60, height-60), radius=28, fill=(10,10,20))
        cx = width // 2
        top = int(height*0.15)
        r = min(width, height)//7
        draw.ellipse((cx-r, top, cx+r, top+r*2), fill=(240,210,190), outline=(255,255,255), width=3)
        draw.rounded_rectangle((80,80,420,130), radius=18, fill=(255,255,255))
        draw.text((100,96), f"{avatar['name']} · {avatar['style']}"[:30], fill=(0,0,0), font=font)
        y = int(height*0.62)
        for line in title_lines:
            draw.text((90,y), line, fill=(255,255,255), font=font)
            y += 26
        y += 16
        for line in script_lines[:3]:
            draw.text((90,y), line, fill=(190,220,255), font=font)
            y += 22
        frames.append(image)
        if index % max(1, total_frames//6) == 0:
            job.progress = min(95, max(10, int(((index+1)/total_frames) * 95)))
            job.updated_at = time.time()
    imageio.mimsave(output_gif, frames, fps=8)
    return f"/outputs/{output_gif.name}"

def validate_create_video_request(request: CreateVideoRequest):
    if not request.prompt or len(request.prompt.strip()) < 3:
        raise ValidationError("prompt must contain at least 3 characters")
    if request.duration_seconds < 3 or request.duration_seconds > 15:
        raise ValidationError("duration_seconds must be between 3 and 15")
    if request.mode == "image_to_video" and not request.image_url:
        raise ValidationError("image_url is required for image_to_video")
    if request.mode == "avatar_video":
        if not request.avatar_id:
            raise ValidationError("avatar_id required for avatar_video")
        if request.avatar_id not in AVATAR_LIBRARY:
            raise ValidationError("avatar not found")
        request.avatar_style = AVATAR_LIBRARY[request.avatar_id]["style"]

def create_job(request: CreateVideoRequest):
    validate_create_video_request(request)
    job_id = str(uuid.uuid4())
    job = Job(id=job_id, request=request)
    JOBS[job_id] = job
    return job.to_view()

def run_job(job_id: str):
    job = JOBS[job_id]
    job.status = JobStatus.running
    job.updated_at = time.time()
    try:
        job.output_url = render_demo_video(job)
        job.status = JobStatus.completed
        job.progress = 100
    except Exception as exc:
        job.status = JobStatus.failed
        job.error = str(exc)
    finally:
        job.updated_at = time.time()

def process_job_async(job_id: str):
    threading.Thread(target=run_job, args=(job_id,), daemon=True).start()

def list_avatars(style=None, limit=24):
    items = []
    safe_limit = max(1, min(limit, 200))
    for avatar_id, avatar in AVATAR_LIBRARY.items():
        if style and avatar["style"] != style:
            continue
        items.append({"id": avatar_id, "name": avatar["name"], "style": avatar["style"]})
        if len(items) >= safe_limit:
            break
    return items

def get_health():
    return {
        "status": "ok",
        "app": "MAB AI Video Engine",
        "version": "0.7.1-beautiful-pack",
        "providers": ["local", "mock"],
        "avatars_total": len(AVATAR_LIBRARY),
        "framework": "fastapi" if FASTAPI_AVAILABLE else "stdlib_http_server",
        "output_dir": str(OUTPUT_DIR),
    }

def html_home():
    return '''<!doctype html>
<html lang="fr">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>MAB AI Pro Starter</title>
  <style>
    :root { color-scheme: dark; }
    * { box-sizing: border-box; }
    body { margin: 0; font-family: Arial, sans-serif; background: linear-gradient(180deg, #080810, #111827); color: #fff; }
    .wrap { max-width: 1220px; margin: 0 auto; padding: 28px 20px 60px; }
    .nav { display:flex; justify-content:space-between; align-items:center; margin-bottom: 24px; }
    .brand { display:flex; align-items:center; gap:12px; font-weight:700; }
    .logo { width:40px; height:40px; border-radius:14px; background: linear-gradient(135deg,#8b5cf6,#22d3ee); }
    .nav-links { display:flex; gap:18px; color:#cbd5e1; font-size:14px; }
    .hero { display:grid; grid-template-columns: 1.05fr .95fr; gap:24px; align-items:start; }
    .card { background: rgba(255,255,255,.06); border: 1px solid rgba(255,255,255,.12); border-radius: 24px; padding: 22px; box-shadow: 0 10px 40px rgba(0,0,0,.25); }
    .pill { display:inline-block; padding:8px 12px; border-radius:999px; background:rgba(255,255,255,.08); border:1px solid rgba(255,255,255,.08); font-size:12px; margin-bottom:14px; }
    h1 { font-size: 58px; line-height: 1; margin: 0 0 14px; }
    h2 { font-size: 20px; margin: 0 0 12px; }
    p, .muted { color: rgba(255,255,255,.72); }
    .cta-row { display:flex; gap:12px; margin-top:18px; }
    .btn { border:0; padding:14px 18px; border-radius:16px; cursor:pointer; font-weight:700; }
    .btn-primary { background:#fff; color:#000; }
    .btn-secondary { background:rgba(255,255,255,.08); color:#fff; border:1px solid rgba(255,255,255,.1); }
    .kpis { display:grid; grid-template-columns: repeat(4,1fr); gap:12px; margin-top: 20px; }
    .kpi { background: rgba(255,255,255,.05); border: 1px solid rgba(255,255,255,.08); border-radius: 18px; padding: 14px; }
    label { display:block; font-size: 13px; margin: 14px 0 8px; color: rgba(255,255,255,.72); }
    input, select, textarea, button { width: 100%; border-radius: 16px; border: 1px solid rgba(255,255,255,.10); background: rgba(255,255,255,.05); color: #fff; padding: 14px 16px; }
    textarea { min-height: 120px; resize: vertical; }
    .grid { display:grid; grid-template-columns: 1fr 1fr; gap: 12px; }
    .actions { display:grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-top: 16px; }
    .progress { width: 100%; height: 10px; border-radius: 999px; background: rgba(255,255,255,.08); overflow: hidden; margin-top: 8px; }
    .bar { height: 100%; width: 0%; background: linear-gradient(90deg,#8b5cf6,#22d3ee); transition: width .35s ease; }
    .job { margin-top: 16px; padding: 16px; border-radius: 18px; background: rgba(255,255,255,.04); border: 1px solid rgba(255,255,255,.08); }
    .panel-grid { display:grid; grid-template-columns: 1fr 1fr; gap: 24px; margin-top: 24px; }
    .avatar-item { padding:10px 0; border-bottom:1px solid rgba(255,255,255,.06); }
    video, img.preview { width: 100%; margin-top: 14px; border-radius: 18px; background: #000; }
    a { color:#8be9fd; }
    code { background: rgba(255,255,255,.08); padding: 2px 8px; border-radius: 8px; }
    @media (max-width: 900px) { .hero, .panel-grid { grid-template-columns: 1fr; } .kpis { grid-template-columns: 1fr 1fr; } .nav { flex-direction:column; gap:12px; align-items:flex-start; } }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="nav">
      <div class="brand"><div class="logo"></div><div>MAB AI</div></div>
      <div class="nav-links"><span>Accueil</span><span>Avatars</span><span>Génération</span><span>Admin</span></div>
    </div>

    <div class="hero">
      <div>
        <div class="pill">MAB AI · belle interface locale</div>
        <h1>Crée tes vidéos IA dans ton propre site</h1>
        <p>Tu peux déjà voir l'interface de ton site maintenant. Cette version affiche une vraie landing page locale avec moteur intégré, bibliothèque avatars, suivi des jobs et aperçu des rendus.</p>
        <div class="cta-row">
          <button class="btn btn-primary" onclick="document.getElementById('prompt').focus()">Tester maintenant</button>
          <button class="btn btn-secondary" onclick="window.open('/health','_blank')">Voir l'API</button>
        </div>
        <div class="kpis">
          <div class="kpi"><strong>2000+</strong><br><span class="muted">avatars</span></div>
          <div class="kpi"><strong>local</strong><br><span class="muted">moteur maison</span></div>
          <div class="kpi"><strong>outputs</strong><br><span class="muted">rendus réels</span></div>
          <div class="kpi"><strong>admin</strong><br><span class="muted">prêt à évoluer</span></div>
        </div>
      </div>

      <div class="card">
        <h2>Studio de génération</h2>
        <label>Prompt</label>
        <textarea id="prompt">Create a viral TikTok skincare ad with a realistic avatar, luxury bathroom, bold captions and strong CTA.</textarea>
        <div class="grid">
          <div>
            <label>Mode</label>
            <select id="mode">
              <option value="avatar_video">Avatar vidéo</option>
              <option value="text_to_video">Texte vers vidéo</option>
              <option value="image_to_video">Image vers vidéo</option>
            </select>
          </div>
          <div>
            <label>Provider</label>
            <select id="provider">
              <option value="local">local self-hosted</option>
              <option value="mock">mock</option>
            </select>
          </div>
          <div>
            <label>Avatar ID</label>
            <input id="avatar_id" value="real_avatar_1" />
          </div>
          <div>
            <label>Format</label>
            <select id="aspect_ratio">
              <option value="9:16">9:16 TikTok</option>
              <option value="16:9">16:9</option>
              <option value="1:1">1:1</option>
            </select>
          </div>
        </div>
        <label>Script avatar</label>
        <textarea id="script">Discover the skincare routine everyone is talking about.</textarea>
        <div class="actions">
          <button class="btn btn-primary" onclick="createVideo()">Générer maintenant</button>
          <button class="btn btn-secondary" onclick="loadAvatars()">Charger avatars</button>
        </div>
        <div id="job" class="job" style="display:none">
          <div id="jobText"></div>
          <div class="progress"><div id="bar" class="bar"></div></div>
          <div id="jobMeta" class="muted" style="margin-top:8px"></div>
          <div id="jobOutput" style="margin-top:10px"></div>
          <div id="previewWrap"></div>
        </div>
      </div>
    </div>

    <div class="panel-grid">
      <div class="card">
        <h2>Bibliothèque avatars</h2>
        <div id="avatars" class="job"></div>
      </div>
      <div class="card">
        <h2>Infos moteur</h2>
        <div class="job">
          <div class="muted">Backend local conseillé</div>
          <div><code>LOCAL_VIDEO_BACKEND=demo</code> pour un rendu local immédiat</div>
          <div style="margin-top:10px">Pack prêt pour voir l'interface de ton site</div>
        </div>
      </div>
    </div>
  </div>
  <script>
    let pollTimer = null;
    async function loadAvatars() {
      const res = await fetch('/v1/avatars?style=ultra_real&limit=8');
      const data = await res.json();
      document.getElementById('avatars').innerHTML = data.map(a => '<div class="avatar-item"><strong>' + a.name + '</strong> <span class="muted">(' + a.id + ')</span></div>').join('');
    }
    function renderPreview(url) {
      const wrap = document.getElementById('previewWrap');
      if (url.endsWith('.gif')) wrap.innerHTML = '<img class="preview" src="' + url + '" alt="preview gif" />';
      else wrap.innerHTML = '<video controls class="preview" src="' + url + '"></video>';
    }
    async function createVideo() {
      const body = {
        prompt: document.getElementById('prompt').value,
        mode: document.getElementById('mode').value,
        provider: document.getElementById('provider').value,
        avatar_id: document.getElementById('avatar_id').value,
        aspect_ratio: document.getElementById('aspect_ratio').value,
        duration_seconds: 5,
        script: document.getElementById('script').value
      };
      const res = await fetch('/v1/videos', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body)});
      const data = await res.json();
      if (!res.ok) { alert(data.detail || 'Erreur'); return; }
      document.getElementById('job').style.display = 'block';
      document.getElementById('jobText').innerText = 'Job ' + data.id;
      document.getElementById('jobMeta').innerText = 'Status: ' + data.status + ' · Provider: ' + data.provider;
      document.getElementById('bar').style.width = data.progress + '%';
      document.getElementById('jobOutput').innerHTML = '';
      document.getElementById('previewWrap').innerHTML = '';
      if (pollTimer) clearInterval(pollTimer);
      pollTimer = setInterval(() => pollJob(data.id), 500);
    }
    async function pollJob(jobId) {
      const res = await fetch('/v1/videos/' + jobId);
      const data = await res.json();
      document.getElementById('jobMeta').innerText = 'Status: ' + data.status + ' · Progression: ' + data.progress + '%';
      document.getElementById('bar').style.width = data.progress + '%';
      if (data.output_url) {
        document.getElementById('jobOutput').innerHTML = '<a href="' + data.output_url + '" target="_blank">Ouvrir le rendu généré</a>';
        renderPreview(data.output_url);
      }
      if (data.status === 'completed' || data.status === 'failed') {
        clearInterval(pollTimer);
        if (data.error) document.getElementById('jobOutput').innerHTML = '<span style="color:#fda4af">' + data.error + '</span>';
      }
    }
    loadAvatars();
  </script>
</body>
</html>'''

def safe_output_path_from_url(output_url: str):
    if not output_url.startswith("/outputs/"):
        return None
    name = unquote(output_url.split("/outputs/", 1)[1]).strip()
    candidate = (OUTPUT_DIR / name).resolve()
    if OUTPUT_DIR.resolve() not in candidate.parents and candidate != OUTPUT_DIR.resolve():
        return None
    if not candidate.exists() or not candidate.is_file():
        return None
    return candidate

class MabHandler(BaseHTTPRequestHandler):
    server_version = "MABAI/0.7"
    def _send_json(self, payload, status=200):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(body)
    def _send_file(self, path: Path):
        data = path.read_bytes()
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)
    def _send_html(self, html: str, status=200):
        body = html.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)
    def _read_json_body(self):
        length = int(self.headers.get("Content-Length", "0"))
        data = self.rfile.read(length) if length else b"{}"
        return json.loads(data.decode("utf-8"))
    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/":
            self._send_html(html_home()); return
        if parsed.path == "/health":
            self._send_json(get_health()); return
        if parsed.path == "/v1/providers":
            self._send_json(get_provider_catalog()); return
        if parsed.path == "/v1/avatars":
            params = parse_qs(parsed.query)
            style = params.get("style", [None])[0]
            limit = int(params.get("limit", ["24"])[0])
            self._send_json(list_avatars(style=style, limit=limit)); return
        if parsed.path.startswith("/outputs/"):
            output_file = safe_output_path_from_url(parsed.path)
            if not output_file:
                self._send_json({"detail": "file not found"}, status=404); return
            self._send_file(output_file); return
        if parsed.path == "/v1/videos":
            self._send_json([job.to_view() for job in sorted(JOBS.values(), key=lambda j: j.created_at, reverse=True)]); return
        if parsed.path.startswith("/v1/videos/"):
            job_id = parsed.path.rsplit("/", 1)[-1]
            job = JOBS.get(job_id)
            if not job:
                self._send_json({"detail": "job not found"}, status=404); return
            self._send_json(job.to_view()); return
        self._send_json({"detail": "not found"}, status=404)
    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path != "/v1/videos":
            self._send_json({"detail": "not found"}, status=404); return
        try:
            body = self._read_json_body()
            request = CreateVideoRequest(**body)
            view = create_job(request)
            process_job_async(view["id"])
            self._send_json(view, status=HTTPStatus.CREATED)
        except ValidationError as exc:
            self._send_json({"detail": str(exc)}, status=400)
        except Exception as exc:
            self._send_json({"detail": f"internal error: {exc}"}, status=500)

def create_fastapi_app():
    app = FastAPI(title="MAB AI Video Engine", version="0.7.1-beautiful-pack")
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
    @app.get("/", response_class=HTMLResponse)
    async def home(): return html_home()
    @app.get("/health")
    async def health(): return get_health()
    @app.get("/v1/providers")
    async def providers(): return get_provider_catalog()
    @app.get("/v1/avatars")
    async def avatars(style: Optional[str] = None, limit: int = 24): return list_avatars(style=style, limit=limit)
    @app.get("/outputs/{filename}")
    async def outputs(filename: str):
        path = safe_output_path_from_url(f"/outputs/{filename}")
        if not path: raise HTTPException(status_code=404, detail="file not found")
        return FileResponse(path)
    @app.get("/v1/videos")
    async def videos(): return [job.to_view() for job in sorted(JOBS.values(), key=lambda j: j.created_at, reverse=True)]
    @app.get("/v1/videos/{job_id}")
    async def get_video(job_id: str):
        job = JOBS.get(job_id)
        if not job: raise HTTPException(status_code=404, detail="job not found")
        return job.to_view()
    @app.post("/v1/videos", status_code=201)
    async def create_video(payload: Dict[str, Any]):
        request = CreateVideoRequest(**payload)
        view = create_job(request)
        process_job_async(view["id"])
        return view
    return app

def run_stdlib_server(host="127.0.0.1", port=8000):
    server = ThreadingHTTPServer((host, port), MabHandler)
    print(f"MAB AI local server running on http://{host}:{port} (stdlib mode)")
    return server

if __name__ == "__main__":
    if FASTAPI_AVAILABLE and os.getenv("FORCE_STDLIB", "0") != "1":
        import uvicorn
        uvicorn.run(create_fastapi_app(), host="127.0.0.1", port=8000)
    else:
        server = run_stdlib_server()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            server.server_close()