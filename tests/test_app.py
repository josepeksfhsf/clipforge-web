"""Run: pip install pytest httpx && python -m pytest (requires ffmpeg)."""
import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from cryptography.fernet import Fernet
from starlette.responses import Response
import main
import social_connections
import social_studio
import media_enhance
import ai_video
import youtube_publisher as yt

@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "ROOT", tmp_path)
    main.jobs.clear()  # preserve the object captured by YouTube routes
    monkeypatch.setattr(yt, "UPLOADS", {})
    monkeypatch.setattr(social_studio, "_AI_CALLS", [])
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    yield
    main.jobs.clear()

@pytest.fixture
def client():
    with TestClient(main.app) as c:
        yield c

@pytest.fixture(scope="module")
def video(tmp_path_factory):
    path=tmp_path_factory.mktemp("video")/"src.mp4"
    subprocess.run(["ffmpeg","-y","-loglevel","error","-f","lavfi","-i",
        "testsrc2=size=320x180:rate=15","-f","lavfi","-i","sine","-t","20",
        "-c:v","libx264","-threads","1","-c:a","aac",str(path)],check=True)
    return path.read_bytes()

def post(client, video, **extra):
    return client.post("/api/jobs", data={"rights":"true","length":"15","count":"1",**extra},
        files={"file":("a.mp4",video,"video/mp4")})

def test_generate_and_cleanup(client,video):
    response=post(client,video,title="100% real %{pts}")
    assert response.status_code==202, response.text
    jid=response.json()["id"]
    folder=main.ROOT/jid
    for _ in range(240):
        state=client.get(f"/api/jobs/{jid}").json()
        if state["status"]=="error":
            pytest.fail(str(state))
        if state["status"]=="done" and not list(folder.glob("source*")):
            break
        time.sleep(.5)
    assert state["status"]=="done"
    assert (folder/"short_1.mp4").is_file()
    assert not list(folder.glob("source*"))

def test_concurrent_limit(client,video,monkeypatch):
    monkeypatch.setattr(main,"render",lambda *a:None)
    with ThreadPoolExecutor(6) as pool:
        codes=list(pool.map(lambda _:post(client,video).status_code,range(6)))
    assert codes.count(202)==main.MAX_ACTIVE_JOBS
    assert set(codes)=={202,503}

def test_bad_file_releases_slot(client):
    for _ in range(4):
        assert post(client,b"x").status_code==400
    assert not main.jobs

def test_size_header(client):
    response=client.post("/api/jobs",content=b"x",headers={"Content-Length":str(main.MAX_BYTES+2*1024*1024)})
    assert response.status_code==413

def test_bad_urls(client):
    for url in ("http://127.0.0.1/x","https://youtube.com.evil.com/watch?v=aaaaaaaaaaa"):
        assert client.post("/api/jobs",data={"rights":"true","url":url}).status_code==400

def test_facebook_cookie_budget(monkeypatch):
    key=Fernet.generate_key()
    monkeypatch.setenv("SOCIAL_COOKIE_KEY",key.decode())
    response=Response()
    pages=[{"id":str(i),"name":"界"*65} for i in range(25)]
    social_connections._write_session(response,"facebook",{"access_token":"E"*400,"pages":pages})
    token=response.headers["set-cookie"].split(";",1)[0].split("=",1)[1]
    decoded=Fernet(key).decrypt(token.encode())
    assert len(decoded)<=2500 and len(json.loads(decoded)["pages"])<=10

def test_ai_limit(monkeypatch):
    monkeypatch.setenv("CLIPFORGE_AI_HOURLY_LIMIT","2")
    assert [social_studio._take_ai_slot() for _ in range(3)]==[True,True,False]

def test_youtube_no_duplicates_or_cross_session_status(client,monkeypatch,tmp_path):
    for key,value in (("CLIENT_ID","a"),("CLIENT_SECRET","b"),("COOKIE_KEY",Fernet.generate_key().decode())):
        monkeypatch.setattr(yt,key,value)
    monkeypatch.setattr(yt,"_youtube_upload",lambda *a:"https://www.youtube.com/watch?v=abcdefghijk")
    (tmp_path/"short_1.mp4").write_bytes(b"x")
    jid="a"*32
    main.jobs[jid]={"status":"done","clips":[{}],"folder":str(tmp_path),"created":time.time()}
    def headers(csrf):
        data={"access_token":"t","refresh_token":"r","expires_at":time.time()+3600,"csrf":csrf}
        token=yt._cipher().encrypt(json.dumps(data).encode()).decode()
        return {"cookie":yt.SESSION_COOKIE+"="+token,"origin":yt.PUBLIC_URL,"x-clipforge-csrf":csrf}
    body={"job_id":jid,"number":1,"title":"t","for_kids":False,"altered_media":False,"confirmed":True}
    first=client.post("/api/publish/youtube",json=body,headers=headers("uno"))
    assert first.status_code==202, first.text
    assert client.post("/api/publish/youtube",json=body,headers=headers("uno")).status_code==409
    url="/api/publish/youtube/uploads/"+first.json()["upload_id"]
    assert client.get(url,headers=headers("uno")).status_code==200
    assert client.get(url,headers=headers("otro")).status_code==404
    batch={**body,"style":"intriga"}
    assert client.post("/api/publish/youtube/batch",json=batch,headers=headers("uno")).status_code==409


def run_job(client,video,**extra):
    response=post(client,video,**extra)
    assert response.status_code==202, response.text
    jid=response.json()["id"]
    for _ in range(240):
        state=client.get(f"/api/jobs/{jid}").json()
        if state["status"] in ("done","error") and not list((main.ROOT/jid).glob("source*")):
            return jid,state
        time.sleep(.5)
    pytest.fail("timeout")

def probe(path,entry,stream):
    return subprocess.run(["ffprobe","-v","error","-select_streams",stream,"-show_entries","stream="+entry,
        "-of","csv=p=0",str(path)],capture_output=True,text=True,check=True).stdout.strip()

def test_export_60fps(client,video):
    jid,state=run_job(client,video,fps="60")
    assert state["status"]=="done", state
    assert probe(main.ROOT/jid/"short_1.mp4","r_frame_rate","v")=="60/1"

def test_natural_voice(client,video,monkeypatch,tmp_path):
    sample=tmp_path/"voz.mp3"
    subprocess.run(["ffmpeg","-y","-loglevel","error","-f","lavfi","-i","sine=frequency=300","-t","2",str(sample)],check=True)
    calls=[]
    class Reply:
        def __enter__(self):return self
        def __exit__(self,*a):return False
        def read(self,limit):return sample.read_bytes()
    monkeypatch.setenv("ELEVENLABS_API_KEY","test-key")
    monkeypatch.setenv("ELEVENLABS_VOICE_ID","VozDePrueba123")
    monkeypatch.setattr(media_enhance,"_VOICE_CALLS",[])
    monkeypatch.setattr(media_enhance.urllib.request,"urlopen",lambda req,timeout:(calls.append(req),Reply())[1])
    jid,state=run_job(client,video,natural_voice="true",voice_text="Hola")
    assert state["status"]=="done", state
    assert state["clips"][0]["natural_voice_added"] is True
    assert probe(main.ROOT/jid/"short_1.mp4","codec_name","a")=="aac"
    assert len(calls)==1 and calls[0].full_url.startswith("https://api.elevenlabs.io/v1/text-to-speech/VozDePrueba123")

def test_natural_voice_requires_configuration(client,video):
    assert post(client,video,natural_voice="true").status_code==400
    assert not main.jobs

def test_natural_voice_provider_failure(client,video,monkeypatch):
    def fail(req,timeout):raise OSError("HTTP Error 401: secreto")
    monkeypatch.setenv("ELEVENLABS_API_KEY","test-key")
    monkeypatch.setenv("ELEVENLABS_VOICE_ID","VozDePrueba123")
    monkeypatch.setattr(media_enhance,"_VOICE_CALLS",[])
    monkeypatch.setattr(media_enhance.urllib.request,"urlopen",fail)
    _,state=run_job(client,video,natural_voice="true")
    assert state["status"]=="error" and "voz natural" in state["message"] and "secreto" not in state["message"]


def test_ai_video_owner_only_and_limit(client,monkeypatch):
    calls=[]
    def fake(url,payload=None):
        calls.append(payload)
        return {"id":"abcdefghij1234","status":"succeeded","output":"https://evil.example/x.mp4"}
    monkeypatch.setenv("REPLICATE_API_TOKEN","test-token")
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY","clave-larga-de-prueba-1234567890")
    monkeypatch.setenv("CLIPFORGE_AI_VIDEO_DAILY_LIMIT","1")
    monkeypatch.setattr(ai_video,"_CALLS",[])
    monkeypatch.setattr(ai_video,"_replicate",fake)
    body={"prompt":"un zorro en la nieve"}
    assert client.post("/api/ai-video",json=body).status_code==403
    assert not calls
    good={"x-clipforge-owner-key":"clave-larga-de-prueba-1234567890"}
    assert client.post("/api/ai-video",json=body,headers=good).status_code==202
    assert calls[0]["input"]["aspect_ratio"]=="9:16"
    assert client.post("/api/ai-video",json=body,headers=good).status_code==429
    assert client.get("/api/ai-video/abcdefghij1234").status_code==403
    assert client.get("/api/ai-video/abcdefghij1234",headers=good).json()=={"status":"done"}
    assert client.get("/api/ai-video/abcdefghij1234/file",headers=good).status_code==502

def test_ai_video_provider_failure_refunds_daily_quota(client,monkeypatch):
    monkeypatch.setenv("REPLICATE_API_TOKEN","test-token")
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY","clave-larga-de-prueba-1234567890")
    monkeypatch.setenv("CLIPFORGE_AI_VIDEO_DAILY_LIMIT","1")
    monkeypatch.setattr(ai_video,"_CALLS",[])
    attempts=[]
    def fake(url,payload=None):
        attempts.append(payload)
        if len(attempts)==1:
            raise ai_video.HTTPException(502,"Replicate no respondió bien.")
        return {"id":"abcdefghij1234"}
    monkeypatch.setattr(ai_video,"_replicate",fake)
    headers={"x-clipforge-owner-key":"clave-larga-de-prueba-1234567890"}
    body={"prompt":"un zorro en la nieve"}
    failed=client.post("/api/ai-video",json=body,headers=headers)
    assert failed.status_code==502
    succeeded=client.post("/api/ai-video",json=body,headers=headers)
    assert succeeded.status_code==202
    assert succeeded.json()=={"id":"abcdefghij1234"}
    assert len(attempts)==2

def test_ai_video_http_4xx_rejection_refunds_daily_quota(client,monkeypatch):
    # A provider 4xx is an explicit rejection, unlike a timeout or 5xx.
    import io
    import urllib.error

    monkeypatch.setenv("REPLICATE_API_TOKEN","test-token")
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY","clave-larga-de-prueba-1234567890")
    monkeypatch.setenv("CLIPFORGE_AI_VIDEO_DAILY_LIMIT","1")
    monkeypatch.setattr(ai_video,"_CALLS",[])
    attempts=[]

    class Reply:
        def __enter__(self): return self
        def __exit__(self,*args): return False
        def read(self,limit): return b'{"id":"abcdefghij1234"}'

    class Opener:
        def open(self,request,timeout):
            attempts.append(request.full_url)
            if len(attempts)==1:
                raise urllib.error.HTTPError(request.full_url,400,"Bad request",{},io.BytesIO(b"{}"))
            return Reply()

    monkeypatch.setattr(ai_video,"_OPENER",Opener())
    headers={"x-clipforge-owner-key":"clave-larga-de-prueba-1234567890"}
    body={"prompt":"un zorro en la nieve"}

    rejected=client.post("/api/ai-video",json=body,headers=headers)
    assert rejected.status_code==502
    accepted=client.post("/api/ai-video",json=body,headers=headers)
    assert accepted.status_code==202
    assert accepted.json()=={"id":"abcdefghij1234"}
    assert len(attempts)==2


def test_ai_video_keeps_quota_when_provider_outcome_is_unknown(client,monkeypatch):
    monkeypatch.setenv("REPLICATE_API_TOKEN","test-token")
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY","clave-larga-de-prueba-1234567890")
    monkeypatch.setenv("CLIPFORGE_AI_VIDEO_DAILY_LIMIT","1")
    monkeypatch.setattr(ai_video,"_CALLS",[])
    attempts=[]
    def ambiguous(url,payload=None):
        attempts.append(payload)
        raise ai_video._ProviderOutcomeUnknown()
    monkeypatch.setattr(ai_video,"_replicate",ambiguous)
    headers={"x-clipforge-owner-key":"clave-larga-de-prueba-1234567890"}
    body={"prompt":"un zorro en la nieve"}

    uncertain=client.post("/api/ai-video",json=body,headers=headers)
    assert uncertain.status_code==502
    blocked=client.post("/api/ai-video",json=body,headers=headers)
    assert blocked.status_code==429
    assert len(attempts)==1


def test_ai_video_disabled_without_keys(client,monkeypatch):
    monkeypatch.delenv("REPLICATE_API_TOKEN",raising=False)
    assert client.post("/api/ai-video",json={"prompt":"hola mundo"}).status_code==503


@pytest.mark.parametrize("error,expected",[
    (RuntimeError("ffmpeg failed /tmp/private-file?token=SECRET"),"No se pudo procesar"),
    (RuntimeError("ERROR: Private video. Sign in if granted access. SECRET"),"La plataforma exige"),
    (RuntimeError("ffmpeg failed /tmp/private-output.mp4"),"No se pudo procesar"),
    (RuntimeError("HTTP 403 token=SECRET"),"La plataforma rechazó"),
    (subprocess.TimeoutExpired(["ffmpeg","SECRET"],10),"La plataforma no respondió"),
    (ValueError("El archivo no contiene video."),"El archivo no contiene video."),
    (media_enhance.NaturalVoiceError("La voz natural no está configurada."),"La voz natural"),
])
def test_public_render_error(error,expected):
    message=main.public_render_error(error)
    assert message.startswith(expected)
    assert "SECRET" not in message and "/tmp/" not in message


def test_download_private_cache(client, tmp_path):
    # Exercise both real HTTP download handlers without rendering or external APIs.
    jid = "b" * 32
    folder = tmp_path / jid
    folder.mkdir()
    payload = b"local test clip"
    (folder / "short_1.mp4").write_bytes(payload)
    main.jobs[jid] = {"status": "done", "clips": [{}], "folder": str(folder),
                      "created": time.time()}
    mp4 = client.get(f"/api/jobs/{jid}/clips/1")
    assert mp4.status_code == 200
    assert mp4.content == payload
    assert mp4.headers["cache-control"] == "private, no-store"
    bundle = client.get(f"/api/jobs/{jid}/bundle")
    assert bundle.status_code == 200
    assert bundle.headers["cache-control"] == "private, no-store"
    import io
    import zipfile
    with zipfile.ZipFile(io.BytesIO(bundle.content)) as archive:
        assert archive.namelist() == ["ClipForge_Short_01.mp4"]
        assert archive.read("ClipForge_Short_01.mp4") == payload


def test_restore_completed_job_without_inputs(client, tmp_path):
    # Local restart simulation: no network, paid APIs or rendering.
    jid = "c" * 32
    folder = tmp_path / jid
    folder.mkdir()
    payload = b"persisted clip"
    (folder / "short_1.mp4").write_bytes(payload)
    main.jobs[jid] = {"status": "done", "progress": 100, "message": "ready",
                      "created": time.time(), "clips": [{}], "analysis": None,
                      "folder": str(folder), "copy_cache": {}}
    main._persist_job(jid)
    main.jobs.clear()
    main._restore_local_jobs()
    assert client.get(f"/api/jobs/{jid}").json()["status"] == "done"
    assert client.get(f"/api/jobs/{jid}/clips/1").content == payload
    (folder / "short_1.mp4").unlink()
    main.jobs.clear()
    main._restore_local_jobs()
    assert client.get(f"/api/jobs/{jid}").json()["status"] == "error"
    assert client.get(f"/api/jobs/{jid}/clips/1").status_code == 404


@pytest.mark.parametrize("url", [
    "https://www.youtube.com@127.0.0.1/watch?v=abcdefghijk",
    "https://user@www.youtube.com/watch?v=abcdefghijk",
    "https://www.youtube.com:443/watch?v=abcdefghijk",
    "https://www.youtube.com/watch?v=short",
    "https://youtu.be/abcdefghijk/extra",
    "https://www.youtube.com/playlist?list=PL123",
])
def test_reject_unsafe_or_non_video_urls(client, url):
    response = client.post("/api/jobs", data={"rights": "true", "url": url})
    assert response.status_code == 400
    assert not main.jobs


def test_ai_video_keeps_quota_when_provider_response_is_unusable(client,monkeypatch):
    # The provider may have accepted/billed the prediction even if its response
    # is malformed; keep the reservation rather than granting a free retry.
    monkeypatch.setenv("REPLICATE_API_TOKEN","test-token")
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY","clave-larga-de-prueba-1234567890")
    monkeypatch.setenv("CLIPFORGE_AI_VIDEO_DAILY_LIMIT","1")
    monkeypatch.setattr(ai_video,"_CALLS",[])
    calls=[]
    def fake(url,payload=None):
        calls.append(payload)
        return {"id":"not a valid prediction id"}
    monkeypatch.setattr(ai_video,"_replicate",fake)
    headers={"x-clipforge-owner-key":"clave-larga-de-prueba-1234567890"}
    body={"prompt":"un zorro en la nieve"}

    uncertain=client.post("/api/ai-video",json=body,headers=headers)
    assert uncertain.status_code==502
    blocked=client.post("/api/ai-video",json=body,headers=headers)
    assert blocked.status_code==429
    assert len(calls)==1

def test_ai_video_http_5xx_keeps_daily_quota(client,monkeypatch):
    # A 5xx can be returned after the provider accepted the prediction.
    # Keep the reservation and prevent a potentially billable duplicate retry.
    import io
    import urllib.error

    monkeypatch.setenv("REPLICATE_API_TOKEN","test-token")
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY","clave-larga-de-prueba-1234567890")
    monkeypatch.setenv("CLIPFORGE_AI_VIDEO_DAILY_LIMIT","1")
    monkeypatch.setattr(ai_video,"_CALLS",[])
    attempts=[]

    class Opener:
        def open(self,request,timeout):
            attempts.append(request.full_url)
            raise urllib.error.HTTPError(
                request.full_url,500,"Internal server error",{},io.BytesIO(b"{}")
            )

    monkeypatch.setattr(ai_video,"_OPENER",Opener())
    headers={"x-clipforge-owner-key":"clave-larga-de-prueba-1234567890"}
    body={"prompt":"un zorro en la nieve"}

    uncertain=client.post("/api/ai-video",json=body,headers=headers)
    assert uncertain.status_code==502
    blocked=client.post("/api/ai-video",json=body,headers=headers)
    assert blocked.status_code==429
    assert len(attempts)==1

def test_ai_video_quota_reservation_is_atomic_under_concurrency(monkeypatch):
    # Concurrent callers must never reserve more than the configured daily cap.
    monkeypatch.setenv("CLIPFORGE_AI_VIDEO_DAILY_LIMIT", "3")
    monkeypatch.setattr(ai_video, "_CALLS", [])

    def reserve():
        try:
            return ai_video._take_slot()
        except ai_video.HTTPException as exc:
            assert exc.status_code == 429
            return None

    with ThreadPoolExecutor(max_workers=12) as pool:
        reservations = list(pool.map(lambda _: reserve(), range(12)))

    accepted = [reservation for reservation in reservations if reservation is not None]
    assert len(accepted) == 3
    assert len(ai_video._CALLS) == 3

    # Releasing one reservation creates exactly one slot, not an extra slot.
    assert ai_video._release_slot(accepted[0]) is True
    replacement = ai_video._take_slot()
    assert replacement is not None
    assert len(ai_video._CALLS) == 3
    assert ai_video._release_slot(accepted[0]) is False
    assert len(ai_video._CALLS) == 3
