"""Resolve Lybra's per-user data directory and retain Ecoute settings."""

import os
import shutil
import threading
from pathlib import Path


_migration_lock = threading.Lock()
_MIGRATION_MARKER = ".ecoute-data-migrated"


def app_data_dir():
    """Return Lybra's data directory, migrating Ecoute data without deleting it."""
    app_data = os.environ.get("APPDATA")
    if not app_data:
        raise OSError("Windows AppData is unavailable.")

    root = Path(app_data)
    legacy_dir = root / "Ecoute"
    lybra_dir = root / "Lybra"

    try:
        with _migration_lock:
            if legacy_dir.is_dir() and not lybra_dir.exists():
                legacy_dir.rename(lybra_dir)
            elif legacy_dir.is_dir() and lybra_dir.is_dir():
                marker = lybra_dir / _MIGRATION_MARKER
                if not marker.exists():
                    for legacy_item in legacy_dir.iterdir():
                        destination = lybra_dir / legacy_item.name
                        if destination.exists():
                            continue
                        if legacy_item.is_dir():
                            shutil.copytree(legacy_item, destination)
                        else:
                            shutil.copy2(legacy_item, destination)
                    marker.write_text("Migrated from Ecoute.", encoding="utf-8")
    except OSError:
        if legacy_dir.is_dir():
            return legacy_dir
        raise

    return lybra_dir
