import json, math, os, re, shutil, stat, subprocess, tempfile, threading, time, uuid, zipfile
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from fastapi import FastAPI, Form, File, UploadFile, HTTPException, Body, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from smart_engine import choose_clips, fetch_trends, REGIONS
from social_studio import create_social_copy, PLATFORMS, STYLES
from youtube_publisher import install_youtube_publisher, UPLOADS, UPLOAD_LOCK
from social_connections import install_social_connections
from ai_video import install_ai_video, ai_video_available
from media_enhance import (make_subtitles, make_robot_voice, make_natural_voice,
                           natural_voice_available, NaturalVoiceError, subtitle_filter)

BASE=Path(__file__).parent
ROOT=Path(tempfile.gettempdir())/"clipforge_web"
ROOT.mkdir(exist_ok=True)
app=FastAPI(title="ClipForge")
jobs={}
mutex=threading.RLock()
slot=threading.BoundedSemaphore(1)
archive_lock=threading.Lock()
ARCHIVE_MAX_BYTES=350*1024*1024
JOB_TTL_SECONDS=3600
JOB_SNAPSHOT_FIELDS=("status","progress","message","created","clips","analysis","topic_hint","output_quality")
MAX_JOB_SNAPSHOT_BYTES=8*1024*1024

def _read_job_snapshot(root, job_id):
    """Read a snapshot through pinned directory descriptors without following symlinks."""
    nofollow=getattr(os,"O_NOFOLLOW",0)
    directory=getattr(os,"O_DIRECTORY",0)
    root_fd=os.open(root,os.O_RDONLY|directory|nofollow)
    try:
        folder_fd=os.open(job_id,os.O_RDONLY|directory|nofollow,dir_fd=root_fd)
        try:
            snapshot_fd=os.open("status.json",os.O_RDONLY|nofollow|getattr(os,"O_NONBLOCK",0),dir_fd=folder_fd)
            try:
                if not stat.S_ISREG(os.fstat(snapshot_fd).st_mode):
                    return None
                with os.fdopen(snapshot_fd,"rb") as handle:
                    snapshot_fd=None
                    raw=handle.read(MAX_JOB_SNAPSHOT_BYTES+1)
                if len(raw)>MAX_JOB_SNAPSHOT_BYTES:
                    return None
                return json.loads(raw.decode("utf-8"))
            finally:
                if snapshot_fd is not None:
                    os.close(snapshot_fd)
        finally:
            os.close(folder_fd)
    finally:
        os.close(root_fd)
def _persist_job(job_id):
    """Persist the status in the instance's local volume, with atomic replacement.

    Render Free has ephemeral storage: a new deployment can still lose these files,
    but a process restart in the *same* instance no longer loses finished jobs.
    """
    job=jobs.get(job_id)
    if not job:return
    path=Path(job["folder"])/"status.json"
    if not path.parent.is_dir():return
    snapshot={key:job.get(key) for key in JOB_SNAPSHOT_FIELDS}
    tmp=path.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(snapshot,ensure_ascii=False),encoding="utf-8")
        os.replace(tmp,path)
    except OSError:
        try:tmp.unlink(missing_ok=True)
        except OSError:pass

def _restore_local_jobs():
    """Recover completed jobs if the process restarts without losing /tmp."""
    for folder in ROOT.iterdir():
        if not re.fullmatch(r"[a-f0-9]{32}",folder.name):
            continue
        try:
            # Open root, job directory and snapshot with O_NOFOLLOW + dir_fd to
            # prevent a symlink swap between path validation and file opening.
            data=_read_job_snapshot(ROOT,folder.name)
            if data is None:continue
            # Treat local snapshots as untrusted input: restore only the public allowlist.
            data={key:data[key] for key in JOB_SNAPSHOT_FIELDS if key in data}
            raw_created=data.get("created")
            if isinstance(raw_created,bool):
                continue
            try:
                created=float(raw_created)
            except (TypeError,ValueError,OverflowError):
                continue
            now=time.time()
            # Reject corrupt/non-finite or implausibly future-dated snapshots.
            if not math.isfinite(created) or created>now+300 or now-created>JOB_TTL_SECONDS:
                continue
            if data.get("status")=="done":
                clips=data.get("clips",[])
                if not clips or any(not (folder/f"short_{i}.mp4").is_file()
                                    for i in range(1,len(clips)+1)):
                    data["status"]="error"
                    data["message"]="Los MP4 temporales ya no están disponibles. Vuelve a generar los Shorts."
            elif data.get("status") in ("queued","working"):
                data["status"]="error"
                data["progress"]=0
                data["message"]="El servidor se reinició durante la generación. Vuelve a pulsar Generar Shorts."
            data.update(folder=str(folder),copy_cache={})
            jobs[folder.name]=data
        except (OSError,ValueError,TypeError,KeyError):
            continue

_restore_local_jobs()
MAX_DURATION_SECONDS=60*60
MAX_BYTES=500*1024*1024
MAX_ACTIVE_JOBS=2
incoming_slots=threading.BoundedSemaphore(MAX_ACTIVE_JOBS)

def cleanup_expired_jobs():
    with mutex, UPLOAD_LOCK:
        publishing={v.get("job_id") for v in UPLOADS.values()
                    if v.get("status") in ("queued","working")}
        now=time.time()
        for key,val in list(jobs.items()):
            if (now-val["created"]>JOB_TTL_SECONDS and key not in publishing
                    and val["status"] not in ("queued","working")):
                shutil.rmtree(val["folder"],ignore_errors=True)
                del jobs[key]
        # Clear abandoned folders left behind after a process restart.
        for folder in ROOT.iterdir():
            try:
                if (folder.is_dir() and re.fullmatch(r"[a-f0-9]{32}",folder.name)
                        and folder.name not in jobs and now-folder.stat().st_mtime>JOB_TTL_SECONDS):
                    shutil.rmtree(folder,ignore_errors=True)
            except OSError:
                pass

def _cleanup_loop():
    while True:
        time.sleep(300)
        try:cleanup_expired_jobs()
        except OSError:pass

threading.Thread(target=_cleanup_loop,daemon=True).start()

@app.middleware("http")
async def reject_oversized_upload(request,call_next):
    path=request.url.path.rstrip("/")
    is_job_api=path=="/api/jobs" or path.startswith("/api/jobs/")
    if not is_job_api:
        return await call_next(request)

    def private_response(response):
        # Job status, generated media and social-copy responses are user-specific.
        # Apply this centrally so success and handled error responses share the policy.
        response.headers["Cache-Control"]="private, no-store"
        return response

    if request.method!="POST" or path!="/api/jobs":
        return private_response(await call_next(request))
    size=request.headers.get("content-length","")
    # Require a known request size for this beta; reject chunked uploads before parsing.
    if not size.isascii() or not size.isdigit() or len(size)>20:
        return private_response(JSONResponse({"detail":"La subida requiere Content-Length válido."},status_code=411))
    if int(size)>MAX_BYTES+1024*1024:
        return private_response(JSONResponse({"detail":"El archivo supera los 500 MB."},status_code=413))
    if not incoming_slots.acquire(blocking=False):
        return private_response(JSONResponse({"detail":"Servidor ocupado. Vuelve a intentar."},status_code=503))
    try:
        return private_response(await call_next(request))
    finally:
        incoming_slots.release()

def command(args,timeout=240):
    p=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=timeout)
    if p.returncode:
        raise RuntimeError(p.stderr.strip()[-350:] or "Falló el procesamiento.")
    return p.stdout

SUPPORTED_HOSTS = {
    "youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
    "youtube-nocookie.com", "www.youtube-nocookie.com", "youtu.be", "www.youtu.be",
    "tiktok.com", "www.tiktok.com", "m.tiktok.com", "vm.tiktok.com", "vt.tiktok.com",
    "instagram.com", "www.instagram.com",
    "facebook.com", "www.facebook.com", "m.facebook.com", "web.facebook.com",
    "fb.watch", "www.fb.watch", "vimeo.com", "www.vimeo.com",
    "dailymotion.com", "www.dailymotion.com", "dai.ly", "www.dai.ly",
    "x.com", "www.x.com", "twitter.com", "www.twitter.com",
    "twitch.tv", "www.twitch.tv", "clips.twitch.tv",
    "streamable.com", "www.streamable.com"
}
YOUTUBE_HOSTS = {
    "youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
    "youtube-nocookie.com", "www.youtube-nocookie.com", "youtu.be", "www.youtu.be"
}
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")

def normalize_video_url(raw):
    """Allow public supported video hosts, not arbitrary URLs or private networks."""
    raw = (raw or "").strip()
    if len(raw) > 2500:
        raise HTTPException(400, "El enlace es demasiado largo.")
    if VIDEO_ID.fullmatch(raw):
        return "https://www.youtube.com/watch?v=" + raw
    match = re.search(
        r"(?:https?://|www\.|youtube\.com/|youtu\.be/|tiktok\.com/|instagram\.com/|facebook\.com/|vimeo\.com/)[^\s<>\"']+",
        raw, re.I)
    if not match:
        raise HTTPException(400, "Pega un enlace público de video compatible (YouTube, TikTok, Instagram, Facebook, Vimeo y otros).")
    url = match.group(0).strip("()[]{}<>,.;\"'")
    if not url.startswith(("https://", "http://")):
        url = "https://" + url
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower().rstrip(".")
        if (parsed.scheme not in ("http", "https") or
                parsed.username is not None or parsed.password is not None or
                parsed.port is not None or host not in SUPPORTED_HOSTS):
            raise ValueError("host")
    except ValueError:
        raise HTTPException(400, "Este dominio no está admitido. Usa un enlace de video de una plataforma compatible.")
    if not parsed.path or parsed.path == "/":
        raise HTTPException(400, "Pega la dirección de un video concreto, no de una página principal.")
    if host in YOUTUBE_HOSTS:
        path = parsed.path.rstrip("/")
        if host.endswith("youtu.be"):
            if not VIDEO_ID.fullmatch(path.lstrip("/")):
                raise HTTPException(400, "El enlace corto de YouTube no incluye un ID de video válido.")
        elif path == "/watch":
            id_value = parse_qs(parsed.query).get("v", [""])[0]
            if not VIDEO_ID.fullmatch(id_value):
                raise HTTPException(400, "Ese enlace de YouTube no contiene un video válido.")
        elif path.startswith(("/shorts/", "/live/", "/embed/", "/v/")):
            if not VIDEO_ID.fullmatch(path.split("/")[2]):
                raise HTTPException(400, "El enlace de YouTube no contiene un ID de video válido.")
        elif path.startswith("/clip/"):
            pass  # Clip links may require special support from the platform
        else:
            raise HTTPException(400, "Pega un enlace a un video, Short o directo grabado de YouTube, no una lista ni un canal.")
    return parsed._replace(scheme="https", netloc=host).geturl()

def set_status(j,**kw):
    with mutex:
        if j in jobs:
            jobs[j].update(kw)
            _persist_job(j)

def download_video(url,folder,output_quality="720"):
    import yt_dlp
    max_height=1080 if output_quality=="1080" else 720
    # Prefer best separated video+audio in chosen maximum quality; progressive as fallback.
    selected_format=f"bv*[height<={max_height}]+ba/b[height<={max_height}]/b"
    opts={"outtmpl":str(folder/"source.%(ext)s"),"format":selected_format,
          "merge_output_format":"mp4","noplaylist":True,"quiet":True,"no_warnings":True,
          "socket_timeout":20,"retries":1,"max_filesize":MAX_BYTES,
          "js_runtimes":{"node":{"path":"/usr/local/bin/node"}}}
    with yt_dlp.YoutubeDL(opts) as ydl:
        meta=ydl.extract_info(url,download=False)
        if meta.get("is_live") or float(meta.get("duration") or 0)>MAX_DURATION_SECONDS:
            raise ValueError("El video debe estar grabado y durar como máximo 60 minutos.")
        ydl.download([url])
    found=[p for p in folder.glob("source.*") if p.is_file() and not p.name.endswith(".part")]
    if not found:raise ValueError("No se pudo descargar ese video autorizado.")
    result=max(found,key=lambda p:p.stat().st_size)
    if result.stat().st_size>MAX_BYTES:raise ValueError("El video supera el límite de 500 MB.")
    return result

def portrait_video_filter(width:int,height:int,framing:str="crop"):
    """Portrait layout using FFmpeg only; no false claims of face tracking."""
    if framing=="fit":
        return (f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=0x101827,"
                "setsar=1,format=yuv420p")
    if framing=="blur":
        # Blur at quarter resolution to reduce CPU cost on Render Free.
        bw,bh=width//4,height//4
        return (f"split=2[bg][fg];[bg]scale={bw}:{bh}:force_original_aspect_ratio=increase,"
                f"crop={bw}:{bh},boxblur=12:1,scale={width}:{height}[blur];"
                f"[fg]scale={width}:{height}:force_original_aspect_ratio=decrease[front];"
                "[blur][front]overlay=(W-w)/2:(H-h)/2,setsar=1,format=yuv420p")
    return (f"scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},setsar=1,format=yuv420p")

def render(j,url,uploaded,length,count,title,manual_start,smart_mode,region,output_quality="720",framing="crop",subtitles=False,robot_voice=False,voice_text="",natural_voice=False,fps="original"):
    work=Path(jobs[j]["folder"])
    try:
        with slot:
            set_status(j,status="working",progress=10,message="Comprobando acceso al video...")
            source=Path(uploaded) if uploaded else download_video(url,work,output_quality)
            set_status(j,progress=25,message="Analizando duración...")
            data=json.loads(command(["ffprobe","-v","error","-show_format","-show_streams","-of","json",str(source)],30))
            if not any(x.get("codec_type")=="video" for x in data.get("streams",[])):
                raise ValueError("El archivo no contiene video.")
            has_audio=any(x.get("codec_type")=="audio" for x in data.get("streams",[]))
            duration=float(data.get("format",{}).get("duration",0))
            if not math.isfinite(duration) or duration<2 or duration>MAX_DURATION_SECONDS:
                raise ValueError("El video debe durar entre 2 segundos y 60 minutos.")
            count=min(count,max(1,int(duration//min(length,duration-0.15))))
            smart_data=None
            if smart_mode and manual_start < 0:
                set_status(j,progress=26,message="Analizando audio, escenas, voz y tendencias actuales...")
                try:
                    picks,trends=choose_clips(source,duration,length,count,region,allow_speech=True)
                    smart_data={"region":trends["region"],"trend_source":trends["source"],
                                "trends_available":trends["available"],"speech_analyzed":any(p["speech_analyzed"] for p in picks),
                                "disclaimer":"Índice experimental 1-100. NO es probabilidad porcentual de viralidad."}
                    starts=[p["start"] for p in picks]
                    actual=min(length,duration-0.1)
                    count=len(starts)
                    set_status(j,analysis=smart_data,progress=30,message="Momentos seleccionados; generando Shorts...")
                except Exception:
                    # If signal analysis fails, fall back to normal cutting without a fake AI score.
                    smart_data={"unavailable":True,"disclaimer":"Análisis inteligente no disponible; cortes automáticos."}
                    set_status(j,analysis=smart_data)
                    smart_mode=False
            if smart_mode and manual_start < 0 and starts:
                pass
            elif manual_start >= 0:
                if manual_start >= duration-2:
                    raise ValueError("El segundo de inicio debe dejar al menos 2 segundos de video.")
                actual=min(length,duration-manual_start-0.1)
                count=min(count,max(1,int(math.ceil((duration-manual_start-2)/length))))
                starts=[round(manual_start+i*length,2) for i in range(count)]
            else:
                actual=min(length,duration-0.1)
                count=min(count,max(1,int(duration//actual)))
                starts=[max(0,round((i+0.5)*duration/count-actual/2,2)) for i in range(count)]
            output_width,output_height=(1080,1920) if output_quality=="1080" else (720,1280)
            clips=[]
            for i,start in enumerate(starts):
                clip_duration=round(min(actual,duration-start-0.1),2)
                if clip_duration < 2:
                    break
                set_status(j,progress=30+int(i/count*60),message=f"Creando clip {i+1} de {count}...")
                out=work/f"short_{i+1}.mp4"
                vf=portrait_video_filter(output_width,output_height,framing)
                subtitle_text=""
                captions_count=0
                if subtitles:
                    set_status(j,message=f"Transcribiendo subtítulos del clip {i+1} de {count}...")
                    srt=work/f"subtitle_{i+1}.srt"
                    subtitle_text,captions_count=make_subtitles(source,start,clip_duration,srt)
                if title.strip():
                    (work/"caption.txt").write_text(title[:80],encoding="utf-8")
                    title_y="h*0.10" if captions_count else "h*0.82"
                    fontsize=46 if output_quality=="1080" else 32
                    border=17 if output_quality=="1080" else 12
                    vf+=",drawtext=expansion=none:fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:textfile="+str(work/"caption.txt")+f":fontcolor=white:fontsize={fontsize}:box=1:boxcolor=black@0.65:boxborderw={border}:x=(w-text_w)/2:y="+title_y
                if captions_count:
                    vf+=","+subtitle_filter(srt)
                if fps=="60":
                    # Repeat frames if needed; this is not motion interpolation.
                    vf+=",fps=60"
                audio_path=None
                if natural_voice:
                    audio_path=work/"voice_natural.mp3"
                    if not audio_path.is_file():
                        set_status(j,message="Generando la narración con voz natural...")
                        make_natural_voice(voice_text or title or "Mira este momento y cuéntame qué opinas.",audio_path)
                elif robot_voice:
                    audio_path=work/f"voice_{i+1}.wav"
                    narration=voice_text or title or "Mira este momento y cuéntame qué opinas."
                    make_robot_voice(narration,audio_path)
                cmd=["ffmpeg","-nostdin","-hide_banner","-loglevel","error","-y",
                     "-ss",str(start),"-i",str(source)]
                if audio_path:
                    cmd.extend(["-i",str(audio_path)])
                cmd.extend(["-t",str(clip_duration),"-map","0:v:0","-vf",vf,
                            "-c:v","libx264","-preset","veryfast","-crf",
                            "23" if output_quality=="1080" else "24","-threads","1"])
                if audio_path and has_audio:
                    cmd.extend(["-filter_complex",
                                "[0:a:0]volume=0.55[bg];[bg][1:a:0]amix=inputs=2:duration=first:dropout_transition=0:weights=1 2:normalize=1[mix]",
                                "-map","[mix]"])
                elif audio_path:
                    cmd.extend(["-map","1:a:0","-af","apad"])
                else:
                    cmd.extend(["-map","0:a:0?"])
                cmd.extend(["-c:a","aac","-b:a","96k","-movflags","+faststart",str(out)])
                command(cmd,460 if fps=="60" else 230)
                result={"name":f"Short {i+1}","ordinal":i+1,"start":start,"length":round(clip_duration,1),"url":f"/api/jobs/{j}/clips/{i+1}","quality":output_quality+"p","width":output_width,"height":output_height,
                        "subtitles_added":bool(captions_count),"subtitle_blocks":captions_count,
                        "robot_voice_added":bool(audio_path) and not natural_voice,
                        "natural_voice_added":bool(audio_path) and natural_voice,"fps":fps,"framing":framing}
                if subtitle_text:
                    result["transcript"]=subtitle_text[:550]
                if smart_mode and smart_data and not smart_data.get("unavailable") and i<len(picks):
                    result.update({"score":picks[i]["score"],"reasons":picks[i]["reasons"],
                                   "matched_trends":picks[i]["matched_trends"],"transcript":result.get("transcript") or picks[i]["transcript"],
                                   "speech_analyzed":picks[i]["speech_analyzed"]})
                clips.append(result)
            set_status(j,status="done",progress=100,message="¡Clips listos!",clips=clips)
    except Exception as e:
        set_status(j,status="error",progress=0,message=public_render_error(e))
    finally:
        # Remove both uploaded and downloaded inputs, including incomplete downloads.
        for pattern in ("source*","voice_*","subtitle_*","caption.txt"):
            for input_file in work.glob(pattern):
                try:
                    if input_file.is_file():input_file.unlink(missing_ok=True)
                except OSError:pass

def public_render_error(e):
    raw=str(e)
    lower=raw.lower()
    msg="No se pudo procesar el video. Comprueba el archivo o enlace e inténtalo de nuevo."
    if "not a bot" in lower or "sign in to confirm" in lower:
        msg="YouTube bloqueó las descargas automáticas desde este servidor. Tu enlace es válido, pero debes subir el archivo del video desde tu dispositivo."
    elif "login" in lower or "sign in" in lower or "private video" in lower or "video is private" in lower:
        msg="La plataforma exige iniciar sesión o el video es privado. Prueba con un enlace público o sube un archivo propio."
    elif "unsupported url" in lower or "no suitable" in lower:
        msg="La plataforma no ofrece acceso a ese tipo de enlace. Prueba con el enlace directo al video o sube el archivo."
    elif "403" in lower or "429" in lower or "forbidden" in lower:
        msg="La plataforma rechazó el acceso automático al video desde Render. Prueba subiendo un archivo propio."
    elif "timed out" in lower or "timeout" in lower:
        msg="La plataforma no respondió a tiempo. Prueba más tarde o sube un archivo propio."
    elif "youtube" in lower and "error" in lower:
        msg="No fue posible obtener ese video desde YouTube. Puedes subir el archivo original."
    elif "error" in lower and "yt_dlp" in lower:
        msg="No fue posible descargar ese enlace. Puede estar restringido por la plataforma."
    if isinstance(e,NaturalVoiceError):msg=str(e)
    elif isinstance(e,ValueError) and raw in (
        "El video debe estar grabado y durar como máximo 60 minutos.",
        "No se pudo descargar ese video autorizado.",
        "El video supera el límite de 500 MB.",
        "El archivo no contiene video.",
        "El video debe durar entre 2 segundos y 60 minutos.",
        "El segundo de inicio debe dejar al menos 2 segundos de video.",
    ):msg=raw
    return msg[:200]

@app.get("/api/health")
def health():return {"status":"ok","service":"ClipForge Web","smart_analysis":True,"max_duration_minutes":60,"max_file_mb":500,"subtitles_available":True,"robot_voice_available":True,"natural_voice_available":natural_voice_available(),"fps_options":["original","60"],"ai_video_available":ai_video_available(),"max_clips_per_job":12,"distinct_clips":True,"output_qualities":["720p","1080p"],"default_quality":"720p","framing_modes":["crop","fit","blur"],"zip_export_available":True,"pricing_preview":True,"billing_enabled":False,"build":os.getenv("RENDER_GIT_COMMIT","")[:10]}

@app.get("/api/trends")
def trends(region:str="CL"):
    if region not in REGIONS:
        raise HTTPException(400,"Región no admitida.")
    return fetch_trends(region)

@app.post("/api/jobs",status_code=202)
async def create(url:str=Form(""),file:UploadFile|None=File(None),
                 length:int=Form(30),count:int=Form(2),title:str=Form(""),output_quality:str=Form("720"),framing:str=Form("crop"),
                 start:float=Form(-1),smart:bool=Form(False),region:str=Form("CL"),
                 subtitles:bool=Form(False),robot_voice:bool=Form(False),voice_text:str=Form(""),
                 natural_voice:bool=Form(False),fps:str=Form("original"),
                 rights:bool=Form(False)):
    if not rights:raise HTTPException(400,"Confirma que tienes derechos para utilizar el video.")
    if length not in (15,30,45,60) or not 1 <= count <= 12:raise HTTPException(400,"Elige entre 1 y 12 clips de 15, 30, 45 o 60 segundos.")
    if output_quality not in ("720","1080"):raise HTTPException(400,"Calidad inválida. Elige 720p o 1080p.")
    if framing not in ("crop","fit","blur"):
        raise HTTPException(400,"El encuadre debe ser Recorte central, Video completo o Fondo desenfocado.")
    if not math.isfinite(start) or start < -1 or start > MAX_DURATION_SECONDS:
        raise HTTPException(400,"El segundo de inicio no es válido.")
    if region not in REGIONS: raise HTTPException(400,"Región no válida.")
    if fps not in ("original","60"):
        raise HTTPException(400,"Elige la fluidez original o 60 FPS.")
    if natural_voice and robot_voice:
        raise HTTPException(400,"Elige una sola voz.")
    if natural_voice and not natural_voice_available():
        raise HTTPException(400,"La voz natural no está disponible todavía.")
    if len(voice_text)>180: raise HTTPException(400,"La narración admite máximo 180 caracteres.")
    if bool(url.strip())==bool(file and file.filename):raise HTTPException(400,"Elige un enlace o un archivo.")
    normalized=normalize_video_url(url) if url.strip() else ""
    j=uuid.uuid4().hex
    folder=ROOT/j
    uploaded=None
    cleanup_expired_jobs()
    with mutex:
        now=time.time()
        if sum(v["status"] in ("queued","working") for v in jobs.values())>=MAX_ACTIVE_JOBS:
            raise HTTPException(503,"Servidor ocupado. Vuelve a intentar.")
        # Reserve the slot atomically before any await or file copy.
        jobs[j]={"status":"queued","progress":0,"message":"Recibiendo archivo...","created":now,
                 "folder":str(folder),"clips":[],"analysis":None,"topic_hint":title[:80],
                 "copy_cache":{},"output_quality":output_quality,"framing":framing}
    try:
        folder.mkdir(mode=0o700)
        if file and file.filename:
            ext=Path(file.filename).suffix.lower()
            if ext not in (".mp4",".mov",".mkv",".webm",".m4v"):
                raise HTTPException(400,"Formato no admitido.")
            uploaded=folder/("source"+ext)
            size=0
            with uploaded.open("wb") as f:
                while chunk:=await file.read(1024*1024):
                    size+=len(chunk)
                    if size>MAX_BYTES:raise HTTPException(413,"El archivo supera los 500 MB. Usa un archivo más comprimido.")
                    f.write(chunk)
            if size<1024:raise HTTPException(400,"Archivo vacío.")
        set_status(j,message="En cola...")
        threading.Thread(target=render,args=(j,normalized,str(uploaded) if uploaded else None,length,count,title,start,smart,region,output_quality,framing,subtitles,robot_voice,voice_text,natural_voice,fps),daemon=True).start()
    except BaseException:
        # Release the reservation even when an async upload is cancelled.
        with mutex:
            jobs.pop(j,None)
        shutil.rmtree(folder,ignore_errors=True)
        raise
    return {"id":j,"status":"queued"}

@app.get("/api/jobs/{j}")
def status(j:str, response:Response):
    # Job status contains private processing metadata; never let shared caches retain it.
    response.headers["Cache-Control"]="private, no-store"
    if not re.fullmatch(r"[a-f0-9]{32}",j):
        raise HTTPException(404,"Identificador de trabajo inválido.",headers={"Cache-Control":"private, no-store"})
    with mutex:
        if j not in jobs:
            raise HTTPException(410,"Este trabajo se perdió tras un reinicio o despliegue del servidor. Vuelve a generarlo; si subiste un archivo, selecciónalo de nuevo.",headers={"Cache-Control":"private, no-store"})
        d=jobs[j]
        return {k:d[k] for k in ("status","progress","message","clips","analysis")}


@app.get("/api/social/integrations")
def social_integrations():
    """Public capability description only; never exposes user account/token data."""
    return {
        "publishing_available": "youtube_after_oauth_setup",
        "note": "Los borradores están listos. La publicación automática desde esta web requiere autorización OAuth o una API aprobada; conectar Metricool a ChatGPT no autoriza al servidor ClipForge.",
        "metricool_connections_url": "https://app.metricool.com/brands/connections",
        "networks": [{"id": slug, "label": data["label"], "upload_url": data["url"], "state": "no_vinculada_a_clipforge"}
                     for slug, data in PLATFORMS.items()]
    }

@app.post("/api/jobs/{j}/copy")
def social_copy(j: str, params: dict = Body(...)):
    try:
        n = int(params.get("number", 1))
        platform = str(params.get("platform", "youtube"))
        style = str(params.get("style", "intriga"))
        hint = str(params.get("topic", ""))[:120].strip()
    except (ValueError, TypeError):
        raise HTTPException(400, "Datos para el texto inválidos.")
    if platform not in PLATFORMS or style not in STYLES or len(hint) > 100:
        raise HTTPException(400, "Selecciona una red social, un estilo y un tema válidos.")
    with mutex:
        if j not in jobs or jobs[j]["status"] != "done":
            raise HTTPException(404, "Primero genera un Short; este trabajo ya no está disponible.")
        job = jobs[j]
        if not 1 <= n <= len(job["clips"]):
            raise HTTPException(404, "Ese clip no está disponible.")
        clip = dict(job["clips"][n - 1])
        key = (n, platform, style, hint)
        cached = job["copy_cache"].get(key)
        job_hint = job.get("topic_hint", "")
    if cached:
        return cached
    try:
        result = create_social_copy(clip, platform, style, hint or job_hint)
    except Exception:
        raise HTTPException(503, "No fue posible generar el texto. Vuelve a intentarlo.")
    # Cache per job so repeated requests don't repeat an optional model call.
    with mutex:
        if j in jobs and len(jobs[j]["copy_cache"]) < 30:
            jobs[j]["copy_cache"][key] = result
    return result

@app.get("/api/jobs/{j}/bundle")
def download_all_clips(j:str):
    """One download for an entire job, without CPU-heavy recompression."""
    if not re.fullmatch(r"[a-f0-9]{32}",j):
        raise HTTPException(404,"Identificador inválido.")
    with mutex:
        job=jobs.get(j)
        if not job:
            raise HTTPException(410,"Los videos temporales ya no están disponibles. Regenera los clips.")
        if job.get("status")!="done":
            raise HTTPException(409,"Los Shorts todavía se están generando.")
        folder=Path(job["folder"])
        count=len(job.get("clips",[]))
    if count<1 or count>12:
        raise HTTPException(404,"Este trabajo no tiene clips disponibles.")
    paths=[folder/f"short_{n}.mp4" for n in range(1,count+1)]
    if any(not p.is_file() for p in paths):
        raise HTTPException(410,"Los archivos expiraron. Vuelve a generar los clips.")
    total=sum(p.stat().st_size for p in paths)
    if total>ARCHIVE_MAX_BYTES:
        raise HTTPException(413,"El ZIP sería demasiado grande para este servidor. Descarga los MP4 uno por uno.")
    destination=folder/"clipforge_all.zip"
    with archive_lock:
        if not destination.is_file() or destination.stat().st_mtime<max(p.stat().st_mtime for p in paths):
            tmp=folder/"clipforge_all.tmp"
            try:
                with zipfile.ZipFile(tmp,"w",compression=zipfile.ZIP_STORED,allowZip64=True) as output:
                    for n,p in enumerate(paths,1):
                        output.write(p,arcname=f"ClipForge_Short_{n:02}.mp4")
                os.replace(tmp,destination)
            except (OSError,zipfile.BadZipFile):
                tmp.unlink(missing_ok=True)
                raise HTTPException(503,"No se pudo preparar el ZIP. Descarga los clips individualmente.")
    return FileResponse(destination,media_type="application/zip",
                        filename=f"ClipForge_Shorts_{j[:8]}.zip",
                        headers={"Cache-Control":"private, no-store"})

@app.get("/api/jobs/{j}/clips/{number}")
def clip(j:str,number:int):
    with mutex:
        if j not in jobs or jobs[j]["status"]!="done" or number<1 or number>len(jobs[j]["clips"]):
            raise HTTPException(404,"Clip no encontrado.")
        path=Path(jobs[j]["folder"])/f"short_{number}.mp4"
    if not path.is_file():raise HTTPException(404,"Clip no disponible.")
    return FileResponse(path,media_type="video/mp4",filename=f"ClipForge_Short_{number}.mp4",
                        headers={"Cache-Control":"private, no-store"})

install_youtube_publisher(app,jobs,mutex)
install_social_connections(app)
install_ai_video(app)

app.mount("/",StaticFiles(directory=str(BASE/"static"),html=True),name="site")
