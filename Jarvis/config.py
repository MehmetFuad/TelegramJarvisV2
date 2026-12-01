"""JARVIS config — .env dosyasindaki ayarlari okuyan tek merkezi modul."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _get_env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _get_int(name: str, default: int) -> int:
    try:
        return int(_get_env(name, str(default)) or default)
    except (TypeError, ValueError):
        return default


def _get_float(name: str, default: float) -> float:
    try:
        return float(_get_env(name, str(default)) or default)
    except (TypeError, ValueError):
        return default


def _clean_key(value: str) -> str:
    return (value or "").strip().strip('"').strip("'")


def _parse_key_list() -> list[str]:
    """API anahtarlarini toplar. STANDART KULLANIM: GEMINI_API_KEY_1..5.

    Sirayla denenir:
      GEMINI_API_KEY_1 (birincil)
      GEMINI_API_KEY_2..5 (yedekler; limitlenince siradaki devreye girer)
    Geriye uyumluluk icin (belgelerde onerilmez):
      GEMINI_API_KEYS="key1,key2" (virgulle ayrilmis liste)
      GEMINI_API_KEY (eski tekil alan; listenin sonuna eklenir)
    Bos ve tekrar eden anahtarlar elenir; sira korunur.
    """
    keys: list[str] = []

    def add(value: str) -> None:
        value = _clean_key(value)
        if value and value not in keys:
            keys.append(value)

    for i in range(1, 6):
        add(_get_env(f"GEMINI_API_KEY_{i}"))
    for part in _get_env("GEMINI_API_KEYS").replace(";", ",").replace("\n", ",").split(","):
        add(part)
    add(_get_env("GEMINI_API_KEY"))
    return keys


@dataclass
class Settings:
    telegram_bot_token: str = field(default_factory=lambda: _get_env("TELEGRAM_BOT_TOKEN"))
    allowed_telegram_user_id: int = field(
        default_factory=lambda: int(_get_env("ALLOWED_TELEGRAM_USER_ID", "0") or 0)
    )
    gemini_api_key: str = field(default_factory=lambda: _get_env("GEMINI_API_KEY"))
    gemini_model: str = field(default_factory=lambda: _get_env("GEMINI_MODEL", "gemini-3.5-flash-lite"))
    gemini_api_keys: list[str] = field(default_factory=_parse_key_list)
    dashboard_host: str = field(default_factory=lambda: _get_env("DASHBOARD_HOST", "127.0.0.1"))
    dashboard_port: int = field(
        default_factory=lambda: int(_get_env("DASHBOARD_PORT", "8000") or 8000)
    )
    public_base_url: str = field(default_factory=lambda: _get_env("PUBLIC_TUNNEL_URL"))
    call_token_ttl: int = field(
        default_factory=lambda: int(_get_env("CALL_TOKEN_TTL", "900") or 900)
    )
    intro_mp3: str = field(default_factory=lambda: _get_env("JARVIS_INTRO_MP3"))
    tts_speed: float = field(
        default_factory=lambda: max(0.5, min(2.0, _get_float("JARVIS_TTS_SPEED", 0.90)))
    )
    piper_model: str = field(default_factory=lambda: _get_env("JARVIS_PIPER_MODEL"))
    max_tool_steps: int = field(
        default_factory=lambda: max(1, _get_int("MAX_TOOL_STEPS", 20))
    )
    max_repeat_tool_calls: int = field(
        default_factory=lambda: max(1, _get_int("MAX_REPEAT_TOOL_CALLS", 8))
    )
    gemini_key_interval: float = field(
        default_factory=lambda: max(0.0, _get_float("GEMINI_KEY_INTERVAL", 4.3))
    )
    gemini_max_wait: float = field(
        default_factory=lambda: max(0.0, _get_float("GEMINI_MAX_WAIT", 12.0))
    )
    language: str = field(
        default_factory=lambda: (_get_env("JARVIS_LANG", "tr").lower()[:2] or "tr")
    )
    log_level: str = field(default_factory=lambda: _get_env("LOG_LEVEL", "INFO"))
    data_dir: Path = field(default_factory=lambda: BASE_DIR / _get_env("DATA_DIR", "data"))

    def validate_for_bot(self) -> list[str]:
        errors: list[str] = []
        if not self.telegram_bot_token or ":" not in self.telegram_bot_token:
            errors.append("TELEGRAM_BOT_TOKEN eksik/gecersiz. .env dosyasini kontrol edin.")
        if not self.allowed_telegram_user_id:
            errors.append("ALLOWED_TELEGRAM_USER_ID eksik. .env dosyasini kontrol edin.")
        if not self.gemini_api_keys:
            errors.append(
                "Gemini anahtari eksik. .env dosyasinda GEMINI_API_KEY_1 doldurulmali. "
                "(Yedekler icin GEMINI_API_KEY_2 ... GEMINI_API_KEY_5 kullanilabilir.)"
            )
        return errors

    @property
    def gemini_key_count(self) -> int:
        return len(self.gemini_api_keys or [])


settings = Settings()
