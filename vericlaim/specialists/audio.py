import hashlib
import math
import re
import struct
import wave
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from ..files import open_regular_file
from ..models import Issue
from ..worker import WorkerLimits
from . import Observation, SpecialistOutput


MAX_SECONDS = 60
MAX_SEGMENTS = 32
WHISPER_TIMESTAMP_STEP_MS = 20
AUDIO_LIMITS = WorkerLimits(wall_seconds=50, cpu_seconds=35, memory_bytes=3 * 1024**3)
SEGMENT_FIELDS = {"text", "start_ms", "end_ms", "language", "model_revision", "uncertain"}


def pcm_wave(content: bytes) -> tuple[bytes, int, int, int]:
    if len(content) < 44 or content[:4] != b"RIFF" or content[8:12] != b"WAVE":
        raise ValueError("Expected RIFF/WAVE audio.")
    if struct.unpack_from("<I", content, 4)[0] + 8 != len(content):
        raise ValueError("The WAV container length is invalid.")
    position, data_size, channels = 12, None, None
    while position + 8 <= len(content):
        name, size = struct.unpack_from("<4sI", content, position)
        start = position + 8
        position = start + size + size % 2
        if position > len(content):
            raise ValueError("The WAV chunk is truncated.")
        if name == b"fmt ":
            if channels is not None or size < 16:
                raise ValueError("Expected one WAV format chunk.")
            format_code, channels, rate, byte_rate, alignment, bits = struct.unpack_from("<HHIIHH", content, start)
            if (format_code != 1 or channels not in (1, 2) or not 8000 <= rate <= 48000 or bits != 16
                or alignment != channels * 2 or byte_rate != rate * alignment):
                raise ValueError("Use PCM 16-bit mono or stereo WAV at 8–48 kHz.")
        if name == b"data":
            if channels is None or data_size is not None:
                raise ValueError("Expected one WAV data chunk after the format.")
            data_size = size
    if position != len(content) or not data_size or data_size % (channels * 2):
        raise ValueError("The WAV samples are incomplete.")
    with wave.open(BytesIO(content)) as audio:
        count = audio.getnframes()
        if not 0 < count <= MAX_SECONDS * audio.getframerate():
            raise ValueError("A recording must be between zero and 60 seconds.")
        return audio.readframes(count), math.ceil(count * 1000 / rate), rate, channels


def whisper_end_ms(end, duration_ms):
    timestamp = round(end * 1000)
    # Whisper timestamps are quantized in 20 ms steps.
    if duration_ms < timestamp <= duration_ms + WHISPER_TIMESTAMP_STEP_MS:
        return duration_ms
    return timestamp


@dataclass(frozen=True)
class Whisper:
    root: Path
    revision: str

    def transcribe(self, content):
        import numpy as np
        from faster_whisper import WhisperModel
        pcm, duration_ms, rate, channels = pcm_wave(content)
        samples = np.frombuffer(pcm, dtype="<i2").reshape(-1, channels).astype(np.float32).mean(axis=1) / 32768
        if rate != 16000:
            positions = np.arange((samples.size * 16000) // rate) * rate / 16000
            samples = np.interp(positions, np.arange(samples.size), samples).astype(np.float32)
        if samples.size == 0 or float(np.max(np.abs(samples))) < 0.001:
            return []
        model = WhisperModel(str(self.root), device="cpu", compute_type="int8", cpu_threads=2, local_files_only=True)
        segments, info = model.transcribe(samples, beam_size=1, temperature=0.0, vad_filter=True,
                                          condition_on_previous_text=False)
        results = []
        for segment in segments:
            if len(results) >= MAX_SEGMENTS:
                raise ValueError("Too many audio segments.")
            text = segment.text.strip()
            if text:
                results.append({"text": text[:1000], "start_ms": round(segment.start * 1000),
                                "end_ms": whisper_end_ms(segment.end, duration_ms), "language": info.language,
                                "model_revision": self.revision,
                                "uncertain": len(text) > 1000 or info.language not in {"en", "fr"} or
                                info.language_probability < .65 or segment.avg_logprob < -1 or segment.no_speech_prob > .6})
        return results


def local_whisper(root: Path | None) -> Whisper | None:
    if root is None:
        return None
    root = root.absolute()
    combined = hashlib.sha256()
    for name, limit in (("config.json", 1024**2), ("tokenizer.json", 8 * 1024**2),
                        ("vocabulary.txt", 8 * 1024**2), ("model.bin", 512 * 1024**2)):
        with open_regular_file(root, root / name) as (file, info):
            if not 0 < info.st_size <= limit:
                raise ValueError("Whisper artifact exceeds its size limit.")
            combined.update(name.encode())
            combined.update(hashlib.file_digest(file, "sha256").digest())
    return Whisper(root, combined.hexdigest())


def read_audio(content, adapter):
    try:
        _, duration, _, _ = pcm_wave(content)
    except (ValueError, wave.Error, EOFError) as error:
        return {"status": "input_rejected", "message": str(error), "segments": [], "duration_ms": 0}
    if adapter is None:
        return {"status": "unavailable", "message": "No local speech model is configured.", "segments": [], "duration_ms": duration}
    try:
        segments = adapter.transcribe(content)
    except ImportError:
        return {"status": "unavailable", "message": "The optional speech runtime is unavailable.", "segments": [], "duration_ms": duration}
    except Exception:
        return {"status": "inference_failed", "message": "Audio transcription failed.", "segments": [], "duration_ms": duration}
    return {"status": "completed" if segments else "empty", "message": "Speech transcribed." if segments else "No speech was transcribed.",
            "segments": segments, "duration_ms": duration}


def valid_segment(locator, attrs):
    return (set(attrs) == SEGMENT_FIELDS and type(attrs["text"]) is str and 0 < len(attrs["text"].strip()) <= 1000
            and type(attrs["start_ms"]) is int and type(attrs["end_ms"]) is int
            and 0 <= attrs["start_ms"] < attrs["end_ms"] <= MAX_SECONDS * 1000
            and locator == f"ms={attrs['start_ms']}-{attrs['end_ms']}"
            and type(attrs["language"]) is str and re.fullmatch(r"[a-z]{2,3}", attrs["language"]) is not None
            and type(attrs["model_revision"]) is str and re.fullmatch(r"[a-f0-9]{64}", attrs["model_revision"]) is not None
            and type(attrs["uncertain"]) is bool)


def audio_output(result, adapter) -> SpecialistOutput:
    if result["status"] != "completed":
        return SpecialistOutput((), (Issue("audio_" + result["status"], "audio", result["message"]),))
    observations = []
    previous = 0
    if type(result["segments"]) is not list or not 1 <= len(result["segments"]) <= MAX_SEGMENTS:
        raise ValueError("Invalid segment count.")
    for attrs in result["segments"]:
        locator = f"ms={attrs['start_ms']}-{attrs['end_ms']}"
        if (adapter is None or not valid_segment(locator, attrs) or attrs["model_revision"] != adapter.revision
                or not previous <= attrs["start_ms"] < attrs["end_ms"] <= result["duration_ms"]):
            raise ValueError("Segments must match the verified recording bounds and model.")
        previous = attrs["end_ms"]
        observations.append(Observation(locator, "whisper_segment", attrs, 0.0 if attrs["uncertain"] else 1.0))
    return SpecialistOutput(tuple(observations))
