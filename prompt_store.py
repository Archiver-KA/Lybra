import lybra_data


def _prompt_path():
    return lybra_data.app_data_dir() / "nemotron_system_prompt.txt"


def load_system_prompt():
    path = _prompt_path()
    if not path.exists():
        return None
    return path.read_text(encoding="utf-8")


def save_system_prompt(prompt):
    path = _prompt_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(prompt, encoding="utf-8")
