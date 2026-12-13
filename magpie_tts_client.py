"""HTTP client for NVIDIA's hosted Magpie TTS Multilingual NIM."""

import json
import io
import os
import uuid
import wave
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DEFAULT_SYNTHESIZE_URL = (
    "https://877104f7-e885-42b9-8de8-f6e4c6303969."
    "invocation.api.nvcf.nvidia.com/v1/audio/synthesize"
)
SYNTHESIZE_URL = os.environ.get(
    "NVIDIA_MAGPIE_TTS_URL", DEFAULT_SYNTHESIZE_URL
).strip().rstrip("/")
LIST_VOICES_URL = f"{SYNTHESIZE_URL.rsplit('/', 1)[0]}/list_voices"
DEFAULT_LANGUAGE = "en-US"
DEFAULT_SAMPLE_RATE_HZ = 22050
DEFAULT_VOICE = "Magpie-Multilingual.EN-US.Aria"
ZERO_SHOT_VOICE = "Magpie-ZeroShot-Multilingual"
SUPPORTED_REPLY_VOICE_LOCALES = {"EN-US", "VI-VN"}
MAX_TEXT_LENGTH = 2000
MAX_AUDIO_PROMPT_BYTES = 16 * 1024 * 1024
REQUEST_TIMEOUT_SECONDS = 60


class MagpieTTSError(RuntimeError):
    pass


def _authorization(api_key):
    api_key = (api_key or "").strip()
    if not api_key:
        raise MagpieTTSError("NVIDIA Magpie TTS API key is missing. Add it in Settings.")
    return f"Bearer {api_key}"


def _error_message(response_body):
    try:
        payload = json.loads(response_body.decode("utf-8", errors="replace"))
    except (TypeError, ValueError):
        return response_body.decode("utf-8", errors="replace").strip()[:500]
    if isinstance(payload, dict):
        detail = payload.get("detail") or payload.get("message")
        if not detail and isinstance(payload.get("error"), dict):
            detail = payload["error"].get("message")
        if detail:
            return str(detail)[:500]
    return str(payload)[:500]


def _request(url, api_key, data=None, content_type=None):
    headers = {
        "Authorization": _authorization(api_key),
        "Accept": "application/json" if data is None else "audio/wav",
        "User-Agent": "Lybra-Magpie-TTS/1.0",
    }
    if content_type:
        headers["Content-Type"] = content_type
    request = Request(url, data=data, headers=headers, method="GET" if data is None else "POST")
    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return response.headers.get("Content-Type", ""), response.read()
    except HTTPError as exc:
        body = exc.read()
        detail = _error_message(body) or exc.reason
        raise MagpieTTSError(f"NVIDIA Magpie TTS returned HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        raise MagpieTTSError(f"Could not reach NVIDIA Magpie TTS: {exc.reason}") from exc
    except TimeoutError as exc:
        raise MagpieTTSError("NVIDIA Magpie TTS request timed out.") from exc


def _multipart(fields, files=()):
    boundary = f"----LybraMagpie{uuid.uuid4().hex}"
    chunks = []
    for name, value in fields:
        chunks.extend(
            (
                f"--{boundary}\r\n".encode("ascii"),
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("ascii"),
                str(value).encode("utf-8"),
                b"\r\n",
            )
        )
    for name, filename, content_type, value in files:
        chunks.extend(
            (
                f"--{boundary}\r\n".encode("ascii"),
                (
                    f'Content-Disposition: form-data; name="{name}"; '
                    f'filename="{filename}"\r\n'
                ).encode("ascii"),
                f"Content-Type: {content_type}\r\n\r\n".encode("ascii"),
                bytes(value),
                b"\r\n",
            )
        )
    chunks.append(f"--{boundary}--\r\n".encode("ascii"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def _is_supported_reply_voice(voice):
    parts = str(voice or "").split(".")
    return (
        len(parts) >= 3
        and parts[0] == "Magpie-Multilingual"
        and parts[1] in SUPPORTED_REPLY_VOICE_LOCALES
        and bool(parts[2])
        and all(parts[3:])
    )


def validate_audio_prompt(audio_prompt):
    audio_prompt = bytes(audio_prompt or b"")
    if not audio_prompt:
        raise MagpieTTSError("Choose a WAV reference recording for voice cloning.")
    if len(audio_prompt) > MAX_AUDIO_PROMPT_BYTES:
        raise MagpieTTSError("The voice reference WAV must be 16 MB or smaller.")
    try:
        with wave.open(io.BytesIO(audio_prompt), "rb") as reference:
            channels = reference.getnchannels()
            sample_width = reference.getsampwidth()
            sample_rate = reference.getframerate()
            frame_count = reference.getnframes()
            compression_type = reference.getcomptype()
            duration = frame_count / float(sample_rate or 1)
            frame_data = reference.readframes(frame_count)
    except (EOFError, OSError, wave.Error) as exc:
        raise MagpieTTSError("The voice reference must be a valid PCM WAV file.") from exc

    if compression_type != "NONE" or channels != 1 or sample_width != 2:
        raise MagpieTTSError("The voice reference must be 16-bit mono WAV audio.")
    if sample_rate < DEFAULT_SAMPLE_RATE_HZ:
        raise MagpieTTSError("The voice reference sample rate must be at least 22.05 kHz.")
    if len(frame_data) != frame_count * channels * sample_width:
        raise MagpieTTSError("The voice reference WAV is incomplete or corrupted.")
    if duration < 3 or duration > 10:
        raise MagpieTTSError("The voice reference must be between 3 and 10 seconds long.")
    return duration


def synthesize_wav(text, api_key, voice=DEFAULT_VOICE, audio_prompt=None):
    text = " ".join(str(text or "").split())
    if not text:
        raise MagpieTTSError("The English reply is empty.")
    if len(text) > MAX_TEXT_LENGTH:
        raise MagpieTTSError("The reply is longer than NVIDIA Magpie TTS supports.")

    audio_prompt = bytes(audio_prompt or b"")
    voice = (voice or DEFAULT_VOICE).strip()
    if audio_prompt:
        validate_audio_prompt(audio_prompt)
        if voice != ZERO_SHOT_VOICE:
            raise MagpieTTSError("Choose the Magpie ZeroShot voice when using a reference recording.")
    elif voice == ZERO_SHOT_VOICE:
        raise MagpieTTSError("Choose a WAV reference recording for voice cloning.")
    elif not _is_supported_reply_voice(voice):
        raise MagpieTTSError(
            "Choose an English or Vietnamese-accent Magpie Multilingual voice."
        )

    fields = [
        ("text", text),
        ("language", DEFAULT_LANGUAGE),
        ("voice", voice),
        ("encoding", "LINEAR_PCM"),
        ("sample_rate_hz", DEFAULT_SAMPLE_RATE_HZ),
    ]
    files = []
    if audio_prompt:
        fields.append(("prompt_quality", 20))
        files.append(("audio_prompt", "voice_reference.wav", "audio/wav", audio_prompt))
    body, content_type = _multipart(fields, files)
    try:
        response_type, audio = _request(SYNTHESIZE_URL, api_key, body, content_type)
    except MagpieTTSError as exc:
        detail = str(exc).casefold()
        if audio_prompt and (
            "zero shot" in detail
            or "zeroshot" in detail
            or ("voice" in detail and any(phrase in detail for phrase in ("not found", "does not exist", "not available")))
        ):
            raise MagpieTTSError(
                "This NVIDIA endpoint does not appear to have Magpie ZeroShot enabled. "
                "Use a ZeroShot-enabled endpoint (set NVIDIA_MAGPIE_TTS_URL for that deployment). "
                f"Endpoint detail: {exc}"
            ) from exc
        raise
    if "audio/wav" not in response_type.casefold() or not audio.startswith(b"RIFF"):
        raise MagpieTTSError("NVIDIA Magpie TTS returned an invalid WAV audio response.")
    return audio


def list_voice_ids(api_key):
    _content_type, body = _request(LIST_VOICES_URL, api_key)
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise MagpieTTSError("NVIDIA returned an invalid voice list.") from exc

    voices = []
    if isinstance(payload, dict):
        for locale_data in payload.values():
            if isinstance(locale_data, dict):
                voices.extend(locale_data.get("voices", []))
    return sorted({voice for voice in voices if isinstance(voice, str)})


def filter_reply_voices(voices):
    return sorted({voice for voice in voices if _is_supported_reply_voice(voice)})


def has_zero_shot_voice(voices):
    return any(
        isinstance(voice, str)
        and (voice == ZERO_SHOT_VOICE or voice.startswith(f"{ZERO_SHOT_VOICE}."))
        for voice in voices
    )
