import gc
import time

import numpy as np


SAMPLE_RATE = 16000


def record_audio(
    max_sec: float = 10.0,
    silence_sec: float = 1.5,
    threshold: float = 0.015,
    samplerate: int = SAMPLE_RATE,
) -> np.ndarray:
    """Record mono audio until ~1.5s of silence or 10s maximum."""
    import sounddevice as sd

    block_size = int(samplerate * 0.1)
    chunks: list[np.ndarray] = []
    started = time.monotonic()
    last_voice = started
    heard_speech = False

    with sd.InputStream(samplerate=samplerate, channels=1, dtype="float32") as stream:
        while time.monotonic() - started < max_sec:
            data, _ = stream.read(block_size)
            mono = data[:, 0].copy()
            chunks.append(mono)
            rms = float(np.sqrt(np.mean(mono * mono)))
            now = time.monotonic()
            if rms >= threshold:
                heard_speech = True
                last_voice = now
            elif heard_speech and (now - last_voice) >= silence_sec:
                break
            elif not heard_speech and (now - started) >= max(silence_sec * 2, 3.0):
                break

    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(chunks)


def transcribe_audio(audio: np.ndarray) -> str:
    """Transcribe 16kHz float32 audio using faster-whisper tiny.en int8."""
    if audio.size == 0:
        return ""
    from faster_whisper import WhisperModel

    model = WhisperModel("tiny.en", device="cpu", compute_type="int8")
    try:
        segments, _ = model.transcribe(audio, language="en")
        return " ".join(seg.text.strip() for seg in segments).strip()
    finally:
        del model
        gc.collect()


def record_and_transcribe() -> str:
    """Record microphone input and return the transcribed text."""
    try:
        audio = record_audio()
        return transcribe_audio(audio)
    except Exception:
        return ""
