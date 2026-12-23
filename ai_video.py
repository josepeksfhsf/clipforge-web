"""Owner-only text-to-video via Replicate. No requests until explicitly configured."""
import hmac
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request

from fastapi import Body, HTTPException, Request
from fastapi.responses import JSONResponse, Response

CREATE_URL="https://api.replicate.com/v1/models/wan-video/wan-2.2-t2v-fast/predictions"
STATUS_URL="https://api.replicate.com/v1/predictions/"
MAX_VIDEO_BYTES=60*1024*1024
_CALLS=[]
_LOCK=threading.Lock()
_DOWNLOAD_SLOT=threading.BoundedSemaphore(1)
_PREDICTION_TTL_SECONDS=24*60*60
_PREDICTIONS={}
_PREDICTION_LOCK=threading.Lock()

def _token():
    return os.getenv("REPLICATE_API_TOKEN","").strip()

def _owner_key():
    return os.getenv("CLIPFORGE_OWNER_KEY","").strip()

def ai_video_available():
    # Match the owner's 32-byte minimum; count UTF-8 bytes, not characters.
    return bool(_token() and len(_owner_key().encode("utf-8"))>=32)

def _require_owner(request):
    if not ai_video_available():
        raise HTTPException(503,"El video con IA no está configurado.")
    supplied=request.headers.get("x-clipforge-owner-key","")
    if not hmac.compare_digest(supplied.encode("utf-8"),_owner_key().encode("utf-8")):
        raise HTTPException(403,"Clave incorrecta.")

def _take_slot():
    try:limit=max(0,min(1000,int(os.getenv("CLIPFORGE_AI_VIDEO_DAILY_LIMIT","20"))))
    except ValueError:limit=20
    with _LOCK:
        now=time.monotonic()
        _CALLS[:]=[t for t in _CALLS if now-t<86400]
        if len(_CALLS)>=limit:
            raise HTTPException(429,"Se alcanzó el límite diario de videos con IA.")
        _CALLS.append(now)

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        return None

_OPENER=urllib.request.build_opener(_NoRedirect())

def _replicate(url,payload=None):
    # This helper attaches the private Bearer token: fail closed unless the
    # destination is the exact Replicate API origin, never a CDN or user URL.
    try:
        parsed=urllib.parse.urlparse(url)
        if (parsed.scheme!="https" or parsed.hostname!="api.replicate.com"
                or parsed.username is not None or parsed.password is not None
                or parsed.port is not None or parsed.query or parsed.fragment
                or not parsed.path.startswith("/v1/")):
            raise ValueError("untrusted Replicate API URL")
    except ValueError:
        raise HTTPException(502,"La dirección de la API de video no es válida.") from None
    req=urllib.request.Request(url,data=None if payload is None else json.dumps(payload).encode("utf-8"),
        headers={"Content-Type":"application/json","Accept":"application/json"},
        method="GET" if payload is None else "POST")
    req.add_unredirected_header("Authorization","Bearer "+_token())
    try:
        with _OPENER.open(req,timeout=30) as reply:
            result=json.loads(reply.read(1024*1024+1))
        if not isinstance(result,dict):raise ValueError("invalid response")
        return result
    except (OSError,ValueError):
        raise HTTPException(502,"Replicate no respondió bien. Revisa la configuración y el saldo.") from None

def _prediction(pid):
    if not re.fullmatch(r"[a-z0-9]{10,64}",pid):
        raise HTTPException(404,"Video no encontrado.")
    # IDs are process-local until durable per-user storage is implemented.
    # Expire old entries so this allow-list cannot grow without bound.
    now=time.time()
    with _PREDICTION_LOCK:
        for old_id,created_at in list(_PREDICTIONS.items()):
            if now-created_at>_PREDICTION_TTL_SECONDS:
                del _PREDICTIONS[old_id]
        created_at=_PREDICTIONS.get(pid)
        if created_at is None or now-created_at>_PREDICTION_TTL_SECONDS:
            _PREDICTIONS.pop(pid,None)
            raise HTTPException(404,"Video no encontrado.")
    return _replicate(STATUS_URL+pid)

def _download(url):
    try:
        parsed=urllib.parse.urlparse(url)
        host=parsed.hostname or ""
        if (parsed.scheme!="https" or parsed.username is not None or parsed.password is not None
                or parsed.port is not None or not (host=="replicate.delivery" or host.endswith(".replicate.delivery"))):
            raise ValueError("host")
    except ValueError:
        raise HTTPException(502,"La dirección del video no es válida.") from None
    # The media CDN is a separate origin; never forward the Replicate API bearer token.
    req=urllib.request.Request(url)
    if not _DOWNLOAD_SLOT.acquire(blocking=False):
        raise HTTPException(503,"Ya hay una descarga de video IA en curso.")
    try:
        with _OPENER.open(req,timeout=60) as reply:
            data=reply.read(MAX_VIDEO_BYTES+1)
    except OSError:
        raise HTTPException(502,"No se pudo descargar el video generado.") from None
    finally:
        _DOWNLOAD_SLOT.release()
    if len(data)<12 or len(data)>MAX_VIDEO_BYTES or data[4:8]!=b"ftyp":
        raise HTTPException(502,"El video generado no es un MP4 válido.")
    return data

def install_ai_video(app):
    @app.middleware("http")
    async def _private_ai_video_responses(request, call_next):
        response = await call_next(request)
        if request.url.path == "/api/ai-video" or request.url.path.startswith("/api/ai-video/"):
            response.headers.setdefault("Cache-Control", "private, no-store")
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
        return response

    def _private_error(exc:HTTPException):
        # All owner-only AI video responses, including creation failures, must
        # never be retained by a browser, proxy, or shared cache.
        return JSONResponse(
            {"detail":exc.detail},
            status_code=exc.status_code,
            headers={"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff"},
        )

    @app.post("/api/ai-video",status_code=202)
    def create(request:Request,params:dict=Body(...)):
        try:
            _require_owner(request)
            raw=params.get("prompt","")
            prompt=" ".join(raw.split()) if isinstance(raw,str) else ""
            if not 3<=len(prompt)<=800:
                raise HTTPException(400,"Describe el video con 3 a 800 caracteres.")
            _take_slot()
            result=_replicate(CREATE_URL,{"input":{"prompt":prompt,"aspect_ratio":"9:16"}})
            pid=result.get("id")
            if not isinstance(pid,str) or not re.fullmatch(r"[a-z0-9]{10,64}",pid):
                raise HTTPException(502,"Replicate no confirmó la generación.")
            with _PREDICTION_LOCK:
                now=time.time()
                for old_id,created_at in list(_PREDICTIONS.items()):
                    if now-created_at>_PREDICTION_TTL_SECONDS:
                        del _PREDICTIONS[old_id]
                _PREDICTIONS[pid]=now
            return JSONResponse({"id":pid},status_code=202,headers={"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff"})
        except HTTPException as exc:
            return _private_error(exc)

    @app.get("/api/ai-video/{pid}")
    def status(pid:str,request:Request):
        try:
            _require_owner(request)
            state=_prediction(pid).get("status")
            payload={"status":"done" if state=="succeeded" else "error" if state in ("failed","canceled","aborted") else "working"}
            return JSONResponse(payload,headers={"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff"})
        except HTTPException as exc:
            return _private_error(exc)

    @app.get("/api/ai-video/{pid}/file")
    def file(pid:str,request:Request):
        try:
            _require_owner(request)
            result=_prediction(pid)
            output=result.get("output")
            if isinstance(output,list):output=output[0] if output else None
            if result.get("status")!="succeeded" or not isinstance(output,str):
                raise HTTPException(410,"El video no está listo o ya expiró.")
            return Response(_download(output),media_type="video/mp4",headers={"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff"})
        except HTTPException as exc:
            return _private_error(exc)
