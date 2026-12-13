"""OpenAI speech synthesis client for Lybra voice previews and replies."""

import os

from openai import OpenAI


TTS_MODEL = os.environ.get("OPENAI_TTS_MODEL", "").strip() or "gpt-4o-mini-tts"
TTS_SAMPLE_RATE_HZ = 24000
DEFAULT_VOICE = "marin"
VOICES = (
    "alloy",
    "ash",
    "ballad",
    "coral",
    "echo",
    "fable",
    "marin",
    "cedar",
    "nova",
    "onyx",
    "sage",
    "shimmer",
    "verse",
)
DEFAULT_INSTRUCTIONS = "Speak clearly and naturally in English at a conversational pace."


def synthesize_wav(text, api_key, voice, instructions=DEFAULT_INSTRUCTIONS):
    text = " ".join(str(text or "").split())
    if not text:
        raise ValueError("The text to speak is empty.")
    if len(text) > 8000:
        raise ValueError("The text is too long for one OpenAI TTS request.")

    client = OpenAI(
        api_key=(api_key or "").strip(),
        timeout=60.0,
        max_retries=1,
    )
    result = client.audio.speech.create(
        model=TTS_MODEL,
        voice=voice if voice in VOICES else DEFAULT_VOICE,
        input=text,
        instructions=(instructions or DEFAULT_INSTRUCTIONS)[:1000],
        response_format="wav",
    )
    return result.content
