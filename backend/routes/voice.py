"""Hold to talk: a voice clip in, words out. The clip is never stored."""

import io
import json
import wave

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool

import llm
from supabase_store import AuthUser, current_user

router = APIRouter()

SPEECH_MODEL = "muse-voice-transcribe-1.0"
MAX_CLIP = 15 * 1024 * 1024
MAX_SECONDS = 120
RATE = 16000


def samples(frame) -> bytes:
    """One mono 16-bit frame's sound, without the padding FFmpeg adds at its end."""
    return bytes(frame.planes[0])[:frame.samples * 2]


def to_wav(clip: bytes) -> bytes:
    """Any recording (the iPhone sends m4a) as the 16 kHz mono WAV Muse reads."""
    import av  # loaded on first use: it is large, and only voice needs it

    out = io.BytesIO()
    with av.open(io.BytesIO(clip)) as source, wave.open(out, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        resampler = av.AudioResampler(format="s16", layout="mono", rate=RATE)
        written = 0
        for frame in source.decode(audio=0):
            for piece in resampler.resample(frame):
                wav.writeframes(samples(piece))
                written += piece.samples
            if written > MAX_SECONDS * RATE:
                break
        for piece in resampler.resample(None):
            wav.writeframes(samples(piece))
    return out.getvalue()


async def transcribe(wav: bytes) -> str:
    settings = {"mode": "PUSH_TO_TALK", "model": SPEECH_MODEL, "audioEncoding": "WAV"}
    async with httpx.AsyncClient(timeout=45) as client:
        response = await client.post(
            f"{llm.BASE_URL.rstrip('/')}/asr/transcribe",
            headers={"Authorization": f"Bearer {llm.api_key}"},
            files={"request": (None, json.dumps(settings), "application/json"), "audio": ("clip.wav", wav, "audio/wav")},
        )
    if response.status_code != 200:
        raise HTTPException(status_code=503, detail="Nico can't listen right now. Try again in a moment, or type instead.")
    return (response.json().get("transcript") or "").strip()


@router.post("/api/voice")
async def voice(file: UploadFile = File(...), user: AuthUser = Depends(current_user)):
    clip = await file.read(MAX_CLIP + 1)
    if not clip or len(clip) > MAX_CLIP:
        raise HTTPException(status_code=413, detail="That recording is too long. Keep it under two minutes.")
    try:
        wav = await run_in_threadpool(to_wav, clip)
    except ImportError as exc:
        raise HTTPException(status_code=503, detail="Voice isn't installed on the server yet.") from exc
    except Exception as exc:  # noqa: BLE001 - PyAV raises many kinds for a broken file
        raise HTTPException(status_code=422, detail="I couldn't hear that recording. Try again.") from exc
    try:
        return {"text": await transcribe(wav)}
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail="Nico can't listen right now. Try again in a moment, or type instead.") from exc
