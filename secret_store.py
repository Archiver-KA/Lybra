import ctypes
import os
from ctypes import wintypes
from pathlib import Path

import lybra_data


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_byte)),
    ]


def _secret_path(filename="nvidia_api_key.dpapi"):
    return lybra_data.app_data_dir() / filename


_SERVICE_KEY_FILES = {
    "whisper": "whisper_api_key.dpapi",
    "nemotron": "nemotron_api_key.dpapi",
}
_OPENAI_API_KEY_FILE = "openai_api_key.dpapi"
_CLAUDE_API_KEY_FILE = "claude_api_key.dpapi"
_MAGPIE_TTS_KEY_FILE = "magpie_tts_api_key.dpapi"


def _protect(data, decrypt=False):
    if os.name != "nt":
        raise OSError("Encrypted key storage is available on Windows only.")

    crypt32 = ctypes.WinDLL("Crypt32.dll", use_last_error=True)
    kernel32 = ctypes.WinDLL("Kernel32.dll", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    input_buffer = ctypes.create_string_buffer(data)
    input_blob = _DataBlob(
        len(data),
        ctypes.cast(input_buffer, ctypes.POINTER(ctypes.c_byte)),
    )
    output_blob = _DataBlob()

    if decrypt:
        description = wintypes.LPWSTR()
        function = crypt32.CryptUnprotectData
        function.argtypes = [
            ctypes.POINTER(_DataBlob),
            ctypes.POINTER(wintypes.LPWSTR),
            ctypes.POINTER(_DataBlob),
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(_DataBlob),
        ]
        function.restype = wintypes.BOOL
        succeeded = function(
            ctypes.byref(input_blob),
            ctypes.byref(description),
            None,
            None,
            None,
            0x1,
            ctypes.byref(output_blob),
        )
        if description:
            kernel32.LocalFree(ctypes.cast(description, ctypes.c_void_p))
    else:
        function = crypt32.CryptProtectData
        function.argtypes = [
            ctypes.POINTER(_DataBlob),
            wintypes.LPCWSTR,
            ctypes.POINTER(_DataBlob),
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(_DataBlob),
        ]
        function.restype = wintypes.BOOL
        succeeded = function(
            ctypes.byref(input_blob),
            "Lybra API key",
            None,
            None,
            None,
            0x1,
            ctypes.byref(output_blob),
        )

    if not succeeded:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(output_blob.pbData, output_blob.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(output_blob.pbData, ctypes.c_void_p))


def _save_key(path, api_key):
    api_key = api_key.strip()
    if not api_key:
        raise ValueError("API key cannot be empty.")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_protect(api_key.encode("utf-8")))


def _load_key(path):
    if not path.exists():
        return ""
    return _protect(path.read_bytes(), decrypt=True).decode("utf-8")


def _service_path(service):
    try:
        filename = _SERVICE_KEY_FILES[service]
    except KeyError as exc:
        raise ValueError(f"Unknown NVIDIA API service: {service}") from exc
    return _secret_path(filename)


def _environment_key(service):
    names = {
        "whisper": ("NVIDIA_WHISPER_API_KEY", "WHISPER_NVIDIA_API_KEY"),
        "nemotron": ("NVIDIA_NEMOTRON_API_KEY", "NEMOTRON_API_KEY"),
    }[service]
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return ""


def load_service_api_key(service):
    environment_key = _environment_key(service)
    if environment_key:
        return environment_key
    service_key = _load_key(_service_path(service))
    if service_key:
        return service_key
    shared_environment_key = os.environ.get("NVIDIA_API_KEY", "").strip()
    if shared_environment_key:
        return shared_environment_key
    # Preserve compatibility if the app is launched before legacy-key migration.
    return _load_key(_secret_path())


def save_service_api_key(service, api_key):
    migrate_legacy_api_key()
    _save_key(_service_path(service), api_key)


def delete_service_api_key(service):
    migrate_legacy_api_key()
    path = _service_path(service)
    if path.exists():
        path.unlink()


def load_whisper_api_key():
    return load_service_api_key("whisper")


def save_whisper_api_key(api_key):
    save_service_api_key("whisper", api_key)


def delete_whisper_api_key():
    delete_service_api_key("whisper")


def load_nemotron_api_key():
    return load_service_api_key("nemotron")


def save_nemotron_api_key(api_key):
    save_service_api_key("nemotron", api_key)


def delete_nemotron_api_key():
    delete_service_api_key("nemotron")


def _openai_api_key_path():
    return _secret_path(_OPENAI_API_KEY_FILE)


def load_openai_api_key():
    """Load the OpenAI key from the environment or encrypted user storage."""
    return os.environ.get("OPENAI_API_KEY", "").strip() or _load_key(
        _openai_api_key_path()
    )


def save_openai_api_key(api_key):
    _save_key(_openai_api_key_path(), api_key)


def delete_openai_api_key():
    path = _openai_api_key_path()
    if path.exists():
        path.unlink()


def _claude_api_key_path():
    return _secret_path(_CLAUDE_API_KEY_FILE)


def load_claude_api_key():
    """Load the Claude key from the environment or encrypted user storage."""
    return os.environ.get("ANTHROPIC_API_KEY", "").strip() or _load_key(
        _claude_api_key_path()
    )


def save_claude_api_key(api_key):
    _save_key(_claude_api_key_path(), api_key)


def delete_claude_api_key():
    path = _claude_api_key_path()
    if path.exists():
        path.unlink()


def _magpie_tts_path():
    return _secret_path(_MAGPIE_TTS_KEY_FILE)


def load_magpie_tts_api_key():
    """Load only the dedicated Magpie TTS key; never fall back to other NVIDIA keys."""
    for name in ("NVIDIA_MAGPIE_TTS_API_KEY", "MAGPIE_TTS_API_KEY"):
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return _load_key(_magpie_tts_path())


def save_magpie_tts_api_key(api_key):
    _save_key(_magpie_tts_path(), api_key)


def delete_magpie_tts_api_key():
    path = _magpie_tts_path()
    if path.exists():
        path.unlink()


def migrate_legacy_api_key():
    """Move the former shared NVIDIA credential into Whisper storage."""
    legacy_path = _secret_path()
    if not legacy_path.exists():
        return False

    legacy_key = _load_key(legacy_path).strip()
    if not legacy_key:
        legacy_path.unlink()
        return False

    # The legacy shared NVIDIA credential is useful for Whisper, but it is not
    # an OpenAI credential and must never be copied into OpenAI key storage.
    for service in ("whisper",):
        service_path = _service_path(service)
        if not service_path.exists():
            _save_key(service_path, legacy_key)

    legacy_path.unlink()
    return True


def save_nvidia_api_key(api_key):
    """Backward-compatible shared-key writer for older local integrations."""
    _save_key(_secret_path(), api_key)


def load_nvidia_api_key():
    return _load_key(_secret_path())


def delete_nvidia_api_key():
    for path in (_secret_path(), *(_service_path(service) for service in _SERVICE_KEY_FILES)):
        if path.exists():
            path.unlink()
