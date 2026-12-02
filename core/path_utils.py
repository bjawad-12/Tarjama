"""
Path resolution utilities supporting both source execution and PyInstaller frozen (.exe) mode.

Bundled read-only assets (starter glossaries) are resolved via sys._MEIPASS when frozen,
while writable user data (SQLite TM, settings.json, user-added glossary entries) are stored
in a persistent writable application data folder.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_FOLDER_NAME = "LegalDocxTranslator"


def is_frozen() -> bool:
    """Return True when running inside a PyInstaller bundle."""
    return bool(getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"))


def get_base_resource_dir() -> Path:
    """Return the root directory containing bundled read-only resources."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS")).resolve()
    return Path(__file__).resolve().parent.parent


def get_resource_path(relative_path: str | Path) -> Path:
    """Resolve a relative path to a bundled read-only resource."""
    return get_base_resource_dir() / Path(relative_path)


def get_bundled_glossaries_dir() -> Path:
    """Return the path to bundled default JSON glossaries."""
    return get_resource_path(Path("data") / "glossaries")


def get_user_data_dir() -> Path:
    """
    Return a writable directory for persistent user data.

    - In frozen Windows mode: %LOCALAPPDATA%\\LegalDocxTranslator
      (avoids permission errors if the .exe is placed in Program Files).
    - In source/dev mode: <project_root>/user_data
    """
    if is_frozen():
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            base_dir = Path(local_app_data)
        else:
            base_dir = Path.home() / "AppData" / "Local"
        data_dir = base_dir / APP_FOLDER_NAME
    else:
        data_dir = get_base_resource_dir() / "user_data"

    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


def get_user_glossaries_dir() -> Path:
    """Return the writable directory storing user-added glossary terms per branch."""
    glossaries_dir = get_user_data_dir() / "glossaries"
    glossaries_dir.mkdir(parents=True, exist_ok=True)
    return glossaries_dir


def get_tm_db_path() -> Path:
    """Return the path to the writable SQLite Translation Memory database."""
    return get_user_data_dir() / "tm.db"


def get_settings_path() -> Path:
    """Return the path to the writable user settings JSON file."""
    return get_user_data_dir() / "settings.json"
