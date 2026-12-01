"""i18n — JARVIS coklu dil destegi (Turkce / Ingilizce).

- `settings.language` ("tr" / "en") aktif dili belirler.
- `/dil tr|en` komutu hem calisan sureci hem `.env` dosyasini gunceller.
- Arac sonuclari cogunlukla Turkce uretilir; sistem promptu modele bunlari
  aktif dile cevirerek yanit vermesini soyler (tam UI cevirisi kademeli).
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from config import BASE_DIR, settings

ENV_PATH = BASE_DIR / ".env"
_LANG_RE = re.compile(r"(?m)^\s*JARVIS_LANG\s*=.*$")

MESSAGES = {
    "tr": {
        "language_changed": "Dil Turkce olarak ayarlandi.",
        "language_invalid": "Gecersiz dil. Kullanim: /dil tr veya /dil en",
        "language_current": "Aktif dil: Turkce. Degistirmek icin /dil en",
    },
    "en": {
        "language_changed": "Language set to English.",
        "language_invalid": "Invalid language. Usage: /dil tr or /dil en",
        "language_current": "Current language: English. Use /dil tr to switch.",
    },
}


def normalize(language: str | None) -> str:
    value = (language or "").strip().lower()
    return value if value in ("tr", "en") else (settings.language or "tr")


def current() -> str:
    return normalize(getattr(settings, "language", "tr"))


def language_name() -> str:
    return "English" if current() == "en" else "Turkish"


def t(key: str, **kwargs) -> str:
    text = MESSAGES.get(current(), MESSAGES["tr"]).get(key, key)
    try:
        return text.format(**kwargs)
    except (KeyError, ValueError):
        return text


def set_language(language: str) -> bool:
    value = (language or "").strip().lower()
    if value not in ("tr", "en"):
        return False
    settings.language = value
    try:
        _persist(value)
    except OSError:
        pass
    return True


def _persist(language: str) -> None:
    if not ENV_PATH.is_file():
        return
    text = ENV_PATH.read_text(encoding="utf-8")
    line = f"JARVIS_LANG={language}"
    if _LANG_RE.search(text):
        updated = _LANG_RE.sub(line, text, count=1)
    else:
        updated = text.rstrip("\n") + "\n\n" + line + "\n"
    if updated == text:
        return
    temp_path = Path(str(ENV_PATH) + ".tmp")
    temp_path.write_text(updated, encoding="utf-8")
    os.replace(temp_path, ENV_PATH)


def system_instruction_suffix() -> str:
    if current() == "en":
        return (
            "\nIMPORTANT: The user's language is English. Reply ONLY in English. "
            "Tool results may be in Turkish; translate their meaning, do not copy "
            "Turkish sentences verbatim."
        )
    return "\nOnemli: Kullanicinin dili Turkce. Yanitlarini sadece Turkce ver."
