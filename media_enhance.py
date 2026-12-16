"""Optional Spanish speech subtitles and synthetic narration for short MP4s.

Subtitles are derived from speech in each chosen excerpt using local Whisper tiny.
Robot narration is synthesized with Debian espeak-ng (not the Loquendo service).
Never synthesize facts or upload any media without the user's opt-in.
"""
import json
import math
import os
import threading
import time
import urllib.request
import re
import subprocess
import textwrap
from pathlib import Path

def _run(args, timeout=70):
    p=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout)
    if p.returncode:
        raise RuntimeError(p.stderr.decode("utf-8","replace")[-350:] or "No se pudo procesar audio.")
    return p

def _srt_time(seconds):
    millis=max(0,int(round(float(seconds)*1000)))
    h,rem=divmod(millis,3600000)
    m,rem=divmod(rem,60000)
    s,ms=divmod(rem,1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"

def _chunks(words, width=35):
    chunks=[]
    current=[]
    for word in words:
        if current and len(" ".join(current+[word]))>width:
            chunks.append(" ".join(current))
            current=[]
        current.append(word)
    if current:chunks.append(" ".join(current))
    return chunks

def make_subtitles(source: Path, start: float, length: float, target: Path):
    """Burn-ready SRT with relative timings. Return transcript and caption count."""
    import smart_engine as smart
    wav=target.with_suffix(".wav")
    try:
        _run(["ffmpeg","-nostdin","-hide_banner","-loglevel","error","-y",
              "-ss",str(start),"-i",str(source),"-t",str(min(length,60)),
              "-vn","-ac","1","-ar","16000","-c:a","pcm_s16le",str(wav)],timeout=48)
        with smart._MODEL_LOCK:
            if smart._MODEL is None:
                from faster_whisper import WhisperModel
                smart._MODEL=WhisperModel("tiny",device="cpu",compute_type="int8",
                                         cpu_threads=1,num_workers=1,download_root="/app/models",local_files_only=True)
            segments,_=smart._MODEL.transcribe(str(wav),beam_size=1,best_of=1,
                         condition_on_previous_text=False,vad_filter=True,language="es")
            captions=[]
            transcript=[]
            for seg in segments:
                raw=" ".join(str(seg.text).split())
                if not raw:
                    continue
                a=max(0.,float(seg.start))
                b=min(float(length),float(seg.end))
                if not math.isfinite(a) or not math.isfinite(b) or b-a<0.20:
                    continue
                transcript.append(raw)
                pieces=_chunks(raw.split(),36)
                for i,piece in enumerate(pieces):
                    left=a+(b-a)*i/len(pieces)
                    right=a+(b-a)*(i+1)/len(pieces)
                    if right-left<0.20:
                        continue
                    captions.append((left,right,piece))
                if len(captions)>=90:
                    break
        if not captions:
            return "",0
        blocks=[]
        for n,(a,b,piece) in enumerate(captions[:90],1):
            # SRT text is ordinary recognized speech, not HTML markup.
            safe=re.sub(r"[<>]", "",piece)
            blocks.append(f"{n}\n{_srt_time(a)} --> {_srt_time(b)}\n{safe}\n")
        target.write_text("\n".join(blocks),encoding="utf-8")
        return " ".join(transcript)[:650],len(blocks)
    except Exception as exc:
        print("subtitle_generation_error:",type(exc).__name__,str(exc)[:160],flush=True)
        return "",0
    finally:
        try:wav.unlink(missing_ok=True)
        except OSError:pass

def make_robot_voice(text: str, target: Path):
    """Generate a robotic Spanish voice from the user's chosen narration text."""
    text=" ".join((text or "").split()).strip()[:180]
    if not text:
        raise ValueError("Introduce un texto para la narración.")
    # CLI arguments, not a shell command; user text cannot execute shell syntax.
    _run(["espeak-ng","-v","es-la","-s","155","-p","47","-a","165",
          "-w",str(target),text],timeout=40)
    if not target.is_file() or target.stat().st_size<1000:
        raise RuntimeError("No se pudo generar la narración robótica.")
    return target

class NaturalVoiceError(RuntimeError):
    pass

_VOICE_CALLS=[]
_VOICE_LOCK=threading.Lock()

def natural_voice_available():
    return bool(os.environ.get("ELEVENLABS_API_KEY","").strip()
                and re.fullmatch(r"[A-Za-z0-9]{8,64}",os.environ.get("ELEVENLABS_VOICE_ID","").strip()))

def make_natural_voice(text: str, target: Path):
    """Generate narration from text only; never send the source video."""
    text=" ".join((text or "").split()).strip()[:180]
    if not text:
        raise NaturalVoiceError("Introduce un texto para la narración.")
    if not natural_voice_available():
        raise NaturalVoiceError("La voz natural no está configurada.")
    try:limit=max(0,min(1000,int(os.getenv("CLIPFORGE_VOICE_HOURLY_LIMIT","30"))))
    except ValueError:limit=30
    with _VOICE_LOCK:
        now=time.monotonic()
        _VOICE_CALLS[:]=[t for t in _VOICE_CALLS if now-t<3600]
        if len(_VOICE_CALLS)>=limit:
            raise NaturalVoiceError("Se alcanzó el límite de voz natural por hora. Usa la voz robótica o prueba más tarde.")
        _VOICE_CALLS.append(now)
    request=urllib.request.Request(
        "https://api.elevenlabs.io/v1/text-to-speech/"+os.environ["ELEVENLABS_VOICE_ID"].strip()
        +"?output_format=mp3_44100_128",
        data=json.dumps({"text":text,"model_id":os.getenv("ELEVENLABS_MODEL_ID","eleven_multilingual_v2")}).encode("utf-8"),
        headers={"xi-api-key":os.environ["ELEVENLABS_API_KEY"].strip(),"Content-Type":"application/json","Accept":"audio/mpeg"},
        method="POST")
    try:
        with urllib.request.urlopen(request,timeout=45) as response:
            audio=response.read(5*1024*1024+1)
    except OSError:
        raise NaturalVoiceError("El servicio de voz natural no respondió bien. Revisa la configuración o usa la voz robótica.") from None
    if not 1000<=len(audio)<=5*1024*1024:
        raise NaturalVoiceError("El servicio de voz natural devolvió un audio inválido.")
    target.write_bytes(audio)
    return target

# Filename always contains generated ASCII-only job id; no interpolated user input.
SUBTITLE_STYLE=("FontName=DejaVu Sans,FontSize=13,"
                "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
                "BorderStyle=1,Outline=1,Shadow=0,Alignment=2,MarginV=50")

def subtitle_filter(srt: Path):
    return "subtitles="+str(srt)+":force_style='"+SUBTITLE_STYLE+"'"
