"""Audio and image helpers shared by the real providers.

* Duration of OGG (Opus/Vorbis) and WAV audio, read from headers without decoding. Sarvam's REST
  speech endpoint accepts at most 30 s, so longer notes are routed to its batch API.
* Optional ``ffmpeg`` transcoding. It is **not** required: WhatsApp voice notes (OGG/Opus) go to
  Sarvam and SIE as-is. ffmpeg is only used (1) when SIE Whisper rejects OGG, to retry with
  16 kHz mono WAV, and (2) when Bulbul's ``opus`` output is not already in an OGG container.
  Without ffmpeg on ``PATH`` those two paths raise ``ProviderError`` instead.
* Image preparation for OCR: upright (EXIF), RGB, longest side ≤ 2048 px, PNG.
"""

from __future__ import annotations

import io
import shutil
import subprocess
import wave

from PIL import Image, ImageOps, UnidentifiedImageError

from thokdesk.providers.base import ProviderError

OGG_MAGIC = b"OggS"
_OPUS_RATE = 48_000


def is_ogg(data: bytes) -> bool:
    """True if ``data`` starts with an OGG page."""
    return data.startswith(OGG_MAGIC)


def _ogg_sample_rate(data: bytes) -> tuple[int, int] | None:
    """(sample rate, pre-skip) from the Opus or Vorbis identification header."""
    opus = data.find(b"OpusHead")
    if opus != -1 and len(data) >= opus + 12:
        return _OPUS_RATE, int.from_bytes(data[opus + 10 : opus + 12], "little")
    vorbis = data.find(b"\x01vorbis")
    if vorbis != -1 and len(data) >= vorbis + 16:
        return int.from_bytes(data[vorbis + 12 : vorbis + 16], "little"), 0
    return None


def ogg_duration_s(data: bytes) -> float | None:
    """Duration from the granule position of the last OGG page that has one."""
    header = _ogg_sample_rate(data)
    if not is_ogg(data) or header is None or header[0] <= 0:
        return None
    rate, pre_skip = header
    end = len(data)
    while (page := data.rfind(OGG_MAGIC, 0, end)) != -1:
        granule = int.from_bytes(data[page + 6 : page + 14], "little", signed=True)
        if granule >= 0:
            return max(granule - pre_skip, 0) / rate
        end = page
    return None


def wav_duration_s(data: bytes) -> float | None:
    """Duration of a RIFF/WAVE file, or ``None`` if it is not one."""
    if not data.startswith(b"RIFF"):
        return None
    try:
        with wave.open(io.BytesIO(data)) as reader:
            rate = reader.getframerate()
            return reader.getnframes() / rate if rate else None
    except (wave.Error, EOFError):
        return None


def audio_duration_s(data: bytes) -> float | None:
    """Duration for OGG and WAV audio; ``None`` for other formats (caller decides)."""
    return ogg_duration_s(data) if is_ogg(data) else wav_duration_s(data)


def ffmpeg_path() -> str | None:
    """Path of the ``ffmpeg`` binary, or ``None`` when it is not installed."""
    return shutil.which("ffmpeg")


def _ffmpeg(data: bytes, output_args: list[str]) -> bytes:
    binary = ffmpeg_path()
    if binary is None:
        raise ProviderError("ffmpeg is not installed; install it to enable audio transcoding")
    command = [binary, "-hide_banner", "-loglevel", "error", "-i", "pipe:0", *output_args]
    try:
        result = subprocess.run(command, input=data, capture_output=True, timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ProviderError(f"ffmpeg failed to run: {exc}") from exc
    if result.returncode != 0 or not result.stdout:
        message = result.stderr.decode("utf-8", "replace")[:300]
        raise ProviderError(f"ffmpeg transcoding failed: {message}")
    return result.stdout


def to_wav_16k_mono(data: bytes) -> bytes:
    """Transcode any audio ffmpeg understands to 16 kHz mono 16-bit WAV."""
    return _ffmpeg(data, ["-ac", "1", "-ar", "16000", "-f", "wav", "pipe:1"])


def to_ogg_opus(data: bytes) -> bytes:
    """Transcode any audio ffmpeg understands to mono OGG/Opus (WhatsApp voice-note format)."""
    return _ffmpeg(data, ["-ac", "1", "-c:a", "libopus", "-b:a", "24k", "-f", "ogg", "pipe:1"])


def prepare_image(image: bytes, *, max_side: int = 2048) -> bytes:
    """Upright RGB PNG whose longest side is at most ``max_side`` pixels."""
    try:
        with Image.open(io.BytesIO(image)) as opened:
            upright = ImageOps.exif_transpose(opened).convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ProviderError(f"image could not be decoded: {exc}") from exc
    upright.thumbnail((max_side, max_side))
    buffer = io.BytesIO()
    upright.save(buffer, format="PNG")
    return buffer.getvalue()
