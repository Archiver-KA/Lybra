"""Persist the selected reply-suggestion provider for the current Windows user."""

import lybra_data


PROVIDERS = ("OpenAI", "Claude", "NVIDIA")
DEFAULT_PROVIDER = "OpenAI"


def _provider_path():
    return lybra_data.app_data_dir() / "suggestion_provider.txt"


def load_provider(default=DEFAULT_PROVIDER):
    path = _provider_path()
    if not path.exists():
        return default
    value = path.read_text(encoding="utf-8").strip()
    return value if value in PROVIDERS else default


def save_provider(value):
    value = str(value or "").strip()
    if value not in PROVIDERS:
        raise ValueError("Unsupported suggestion provider.")
    path = _provider_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")
