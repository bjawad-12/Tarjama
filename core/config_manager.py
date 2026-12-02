"""
Persistent application settings manager stored in writable user_data/settings.json.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

from core.path_utils import get_settings_path


@dataclass
class AppSettings:
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    use_cloud_review: bool = False
    local_engine: str = "glossary_only"  # glossary_only | ollama | libretranslate | argos
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b"
    libretranslate_url: str = "http://localhost:5000"
    last_branch_id: str = "obligations_contracts"
    last_input_dir: str = ""
    request_timeout_sec: int = 45


class ConfigManager:
    """Loads and atomically saves application configuration."""

    def __init__(self, settings_path: Path | None = None) -> None:
        self.settings_path = settings_path or get_settings_path()
        self.settings = self.load()

    def load(self) -> AppSettings:
        """Load settings from JSON, falling back safely to defaults on missing or corrupt files."""
        defaults = AppSettings()
        if not self.settings_path.exists():
            return defaults
        try:
            raw = json.loads(self.settings_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return defaults
            valid_fields = {
                k: v for k, v in raw.items() if hasattr(defaults, k)
            }
            return AppSettings(**valid_fields)
        except (OSError, ValueError, TypeError):
            return defaults

    def save(self, settings: AppSettings | None = None) -> None:
        """Persist settings atomically using a temporary file."""
        if settings is not None:
            self.settings = settings
        self.settings_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = self.settings_path.with_suffix(".json.tmp")
        payload = json.dumps(asdict(self.settings), ensure_ascii=False, indent=2)
        temp_path.write_text(payload, encoding="utf-8")
        os.replace(temp_path, self.settings_path)
