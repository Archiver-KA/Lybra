"""Persist non-secret voice choices for the current Windows user."""

import os

import lybra_data


_DEFAULT_MAGPIE_VOICE = "Magpie-Multilingual.EN-US.Aria"
_LEGACY_MAGPIE_VOICES = {
    "Female · Aria": "Magpie-Multilingual.EN-US.Aria",
    "Male · Jason": "Magpie-Multilingual.EN-US.Jason",
}
_OPENAI_TTS_VOICES = {
    "alloy", "ash", "ballad", "coral", "echo", "fable", "marin",
    "cedar", "nova", "onyx", "sage", "shimmer", "verse",
}


def _is_supported_magpie_voice(value):
    parts = str(value or "").split(".")
    return (
        len(parts) >= 3
        and parts[0] == "Magpie-Multilingual"
        and parts[1] in {"EN-US", "VI-VN"}
        and bool(parts[2])
        and all(parts[3:])
    )


def _preferences_path():
    return lybra_data.app_data_dir() / "magpie_tts_voice.txt"


def _extra_preferences_path(filename):
    return lybra_data.app_data_dir() / filename


def load_magpie_voice(default=_DEFAULT_MAGPIE_VOICE):
    path = _preferences_path()
    if not path.exists():
        return default
    value = path.read_text(encoding="utf-8").strip()
    value = _LEGACY_MAGPIE_VOICES.get(value, value)
    return value if _is_supported_magpie_voice(value) else default


def save_magpie_voice(value):
    value = str(value or "").strip()
    if not _is_supported_magpie_voice(value):
        raise ValueError("Unsupported NVIDIA Magpie voice selection.")
    path = _preferences_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")


def load_magpie_voice_mode(default="preset"):
    path = _extra_preferences_path("magpie_tts_voice_mode.txt")
    if not path.exists():
        return default
    value = path.read_text(encoding="utf-8").strip()
    return value if value in {"preset", "clone"} else default


def save_magpie_voice_mode(value):
    value = str(value or "").strip()
    if value not in {"preset", "clone"}:
        raise ValueError("Unsupported NVIDIA Magpie voice mode.")
    path = _extra_preferences_path("magpie_tts_voice_mode.txt")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")


def load_magpie_voice_prompt_path(default=""):
    path = _extra_preferences_path("magpie_tts_voice_prompt.txt")
    if not path.exists():
        return default
    return path.read_text(encoding="utf-8").strip() or default


def save_magpie_voice_prompt_path(value):
    path = _extra_preferences_path("magpie_tts_voice_prompt.txt")
    value = str(value or "").strip()
    if not value:
        if path.exists():
            path.unlink()
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")


def load_openai_tts_voice(default="marin"):
    path = _extra_preferences_path("openai_tts_voice.txt")
    if not path.exists():
        return default
    value = path.read_text(encoding="utf-8").strip().lower()
    return value if value in _OPENAI_TTS_VOICES else default


def save_openai_tts_voice(value):
    value = str(value or "").strip().lower()
    if value not in _OPENAI_TTS_VOICES:
        raise ValueError("Unsupported OpenAI TTS voice selection.")
    path = _extra_preferences_path("openai_tts_voice.txt")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")


def load_openai_tts_style(default="Neutral"):
    path = _extra_preferences_path("openai_tts_style.txt")
    if not path.exists():
        return default
    value = path.read_text(encoding="utf-8").strip()
    return value if value in {"Neutral", "Warm", "Confident", "Calm", "Upbeat"} else default


def save_openai_tts_style(value):
    value = str(value or "").strip()
    if value not in {"Neutral", "Warm", "Confident", "Calm", "Upbeat"}:
        raise ValueError("Unsupported OpenAI TTS style selection.")
    path = _extra_preferences_path("openai_tts_style.txt")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")
