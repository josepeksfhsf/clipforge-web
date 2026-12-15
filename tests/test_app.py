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
import youtube_publisher as yt

@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "ROOT", tmp_path)
    monkeypatch.setattr(main, "jobs", {})
    monkeypatch.setattr(yt, "UPLOADS", {})
    monkeypatch.setattr(social_studio, "_AI_CALLS", [])
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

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
