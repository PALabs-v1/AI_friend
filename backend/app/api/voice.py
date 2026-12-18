"""Voice enrollment over HTTP (roadmap Phase 5.1).

Mirrors `scripts/audio/record_voice.py`'s validate -> transcribe -> commit
flow, minus the microphone capture itself (a browser records; this only
receives the resulting clip). Accepts WAV uploads only, matching what the
CLI script already produces (and what a plain `<input type=file>` gives
without needing a server-side codec). A browser `MediaRecorder` upload
(webm/opus, and not necessarily at GPT-SoVITS's expected 22050 Hz) needs a
decode/resample step this endpoint does not yet have -- left for when the
Phase 5.2 web flow that would actually drive it exists.
"""

import asyncio
import os
from pathlib import Path

import numpy as np
import soundfile as sf
from dotenv import set_key
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from scripts.audio.record_voice import (
    EMOTIONAL_VARIANTS,
    SAMPLE_RATE,
    VOICE_SAMPLES_DIR,
    transcribe,
    validate_clip,
)

from ..rate_limit import require_heavy_rate_limit
from .uploads import spool_upload

router = APIRouter(prefix="/api/voice", tags=["voice"])

# A reference clip is short, so accepting arbitrarily large multipart bodies
# only creates an easy memory-exhaustion path for a LAN client. The limit is
# deliberately generous for WAV while bounding the request before decoding it.
MAX_VOICE_UPLOAD_BYTES = 10 * 1024 * 1024

_DISCOVERED_ROOT = Path(__file__).resolve().parents[3]
REPO_ROOT = Path(
    os.environ.get(
        "AI_FRIEND_APP_ROOT",
        "/app" if _DISCOVERED_ROOT == Path("/") else str(_DISCOVERED_ROOT),
    )
)
ENV_PATH = Path(os.environ.get("AI_FRIEND_ENV_PATH", str(REPO_ROOT / ".env")))


class ValidateResponse(BaseModel):
    problems: list[str]
    transcript: str | None
    duration_s: float
    samplerate: int


def _downsample_to_target(
    audio: np.ndarray, source_rate: int, target_rate: int = SAMPLE_RATE
) -> np.ndarray:
    """Bandlimit and resample mono float32 audio down to `target_rate`."""
    if audio.size == 0 or source_rate == target_rate:
        return audio.astype(np.float32, copy=False)

    if len(audio) >= 5:
        cutoff = 0.45 * target_rate / source_rate
        taps = min(65, len(audio) if len(audio) % 2 == 1 else len(audio) - 1)
        n = np.arange(taps, dtype=np.float64) - (taps - 1) / 2.0
        kernel = np.sinc(2.0 * cutoff * n) * np.hanning(taps)
        kernel /= np.sum(kernel)
        filtered = np.convolve(audio.astype(np.float64), kernel, mode="same")
    else:
        filtered = audio.astype(np.float64)

    target_len = max(1, round(len(audio) * target_rate / source_rate))
    x_old = np.arange(len(audio), dtype=np.float64)
    x_new = np.clip(
        np.arange(target_len, dtype=np.float64) * (source_rate / target_rate),
        0.0,
        len(audio) - 1,
    )
    return np.interp(x_new, x_old, filtered).astype(np.float32)


async def _read_wav(upload: UploadFile) -> tuple:
    temp_path = await spool_upload(
        upload,
        suffix=".wav",
        limit=MAX_VOICE_UPLOAD_BYTES,
        too_large=f"Uploaded clip exceeds the {MAX_VOICE_UPLOAD_BYTES // (1024 * 1024)} MiB limit",
    )
    try:
        try:
            audio, samplerate = await asyncio.to_thread(
                sf.read, str(temp_path), dtype="float32", always_2d=False
            )
        except Exception as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Could not read the uploaded clip as WAV audio: {exc}",
            ) from exc
        if samplerate < SAMPLE_RATE:
            raise HTTPException(
                status_code=422,
                detail=f"Reference clips must use at least a {SAMPLE_RATE} Hz sample rate",
            )
        normalized = False
        if audio.ndim > 1:
            audio = audio.mean(axis=1)
            normalized = True
        if samplerate > SAMPLE_RATE:
            audio = await asyncio.to_thread(
                _downsample_to_target, audio, samplerate, SAMPLE_RATE
            )
            samplerate = SAMPLE_RATE
            normalized = True
        if normalized:
            await asyncio.to_thread(
                sf.write, str(temp_path), audio, samplerate, format="WAV"
            )
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise
    return audio, samplerate, temp_path


@router.post(
    "/validate",
    response_model=ValidateResponse,
    dependencies=[Depends(require_heavy_rate_limit)],
)
async def validate_voice_endpoint(file: UploadFile = File(...)):
    """Runs the same checks `record_voice.py::validate_clip` runs on a live
    recording, plus a best-effort transcription -- nothing is saved yet."""
    audio, samplerate, temp_path = await _read_wav(file)
    try:
        problems = await asyncio.to_thread(validate_clip, audio, samplerate)
        transcript = (
            await asyncio.to_thread(transcribe, temp_path) if not problems else None
        )
        duration_s = len(audio) / samplerate if samplerate else 0.0
        return ValidateResponse(
            problems=problems,
            transcript=transcript,
            duration_s=duration_s,
            samplerate=samplerate,
        )
    finally:
        temp_path.unlink(missing_ok=True)


@router.post("/commit", dependencies=[Depends(require_heavy_rate_limit)])
async def commit_voice_endpoint(
    file: UploadFile = File(...),
    transcript: str = Form(..., max_length=10_000),
    variant: str | None = Form(default=None),
    force: bool = Form(default=False),
):
    """Saves an already-validated clip and points `.env` at it. `variant` is
    one of the four emotional suffixes (`CALM`/`WARM`/`CONCERNED`/`EXCITED`)
    to save an emotional reference instead of the main one; omit it for the
    primary reference clip. No overwrite guard here -- matches
    `record_voice.py`, which always replaces the previous reference on a
    fresh recording. `force` mirrors that same CLI's "[u]se it anyway"
    choice -- validation still runs and is still reported, it just stops
    being a hard rejection."""
    if variant is not None and variant not in EMOTIONAL_VARIANTS:
        raise HTTPException(
            status_code=400,
            detail=f"variant must be one of {sorted(EMOTIONAL_VARIANTS)} or omitted",
        )
    if not transcript.strip():
        raise HTTPException(status_code=400, detail="transcript is empty")

    audio, samplerate, temp_path = await _read_wav(file)
    try:
        problems = await asyncio.to_thread(validate_clip, audio, samplerate)
        if problems and not force:
            raise HTTPException(
                status_code=422,
                detail={
                    "message": "Clip failed validation; nothing was saved.",
                    "problems": problems,
                },
            )

        VOICE_SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
        filename = "sample_en_gold.wav" if variant is None else f"{variant.lower()}.wav"
        dest_path = VOICE_SAMPLES_DIR / filename
        await asyncio.to_thread(sf.write, dest_path, audio, samplerate)

        env_audio_key = (
            "REF_AUDIO_PATH" if variant is None else f"REF_AUDIO_PATH_{variant}"
        )
        env_text_key = "REF_TEXT" if variant is None else f"REF_TEXT_{variant}"
        await asyncio.to_thread(
            set_key, str(ENV_PATH), env_audio_key, f"output/{dest_path.name}"
        )
        await asyncio.to_thread(
            set_key, str(ENV_PATH), env_text_key, transcript.strip()
        )

        return {
            "status": "saved",
            "path": f"voice_samples/{dest_path.name}",
            "env_audio_key": env_audio_key,
            "env_text_key": env_text_key,
        }
    finally:
        temp_path.unlink(missing_ok=True)
