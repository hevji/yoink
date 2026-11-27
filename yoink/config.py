"""Configuration loading and saving.

The config lives next to the project (``config.json`` in the project root) so
existing installs keep working. Set ``YOINK_CONFIG`` to use a different file.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

if getattr(sys, "frozen", False):
    # In a PyInstaller build, keep config.json next to the executable.
    APP_DIR = Path(sys.executable).resolve().parent
else:
    APP_DIR = Path(__file__).resolve().parent.parent

CONFIG_PATH = Path(os.environ.get("YOINK_CONFIG", str(APP_DIR / "config.json")))

DEFAULTS: dict[str, Any] = {
    "default_folder": None,
    "audio_format": "mp3",
    "audio_quality": "192",
    "embed_metadata": True,
    "extra_metadata": True,
    "embed_thumbnail": False,
    "last_update_check": None,
    "skipped_update_version": None,
}


def load_config() -> dict[str, Any]:
    """Return defaults merged with the on-disk config (never raises)."""
    config: dict[str, Any] = dict(DEFAULTS)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return config
    if isinstance(data, dict):
        config.update(data)
    return config


def save_config(config: dict[str, Any]) -> bool:
    """Persist the config; return False when the file cannot be written."""
    try:
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(CONFIG_PATH, "w", encoding="utf-8") as handle:
            json.dump(config, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        return True
    except OSError:
        return False


def default_folder(config: dict[str, Any]) -> Path | None:
    value = config.get("default_folder")
    if not value:
        return None
    return Path(str(value)).expanduser()


def set_default_folder(folder: Path) -> bool:
    config = load_config()
    config["default_folder"] = str(folder)
    return save_config(config)


def reset_default_folder() -> bool:
    config = load_config()
    config.pop("default_folder", None)
    return save_config(config)
