"""Ornek JARVIS plugin'i — metni ters cevirir.

Kendi plugin'inizi yazmak icin bu dosyayi kopyalayin; `TOOL_SCHEMAS` listesine
TOOL_SCHEMA + fonksiyon ekleyin. Ayrintilar: tools/plugin_loader.py.
"""
from __future__ import annotations

TERSTEN_YAZ_SCHEMA = {
    "name": "tersten_yaz",
    "description": "Verilen metni ters sirayla yazar (plugin ornegi).",
    "parameters": {
        "type": "object",
        "properties": {
            "metin": {"type": "string", "description": "Ters cevrilecek metin."},
        },
        "required": ["metin"],
    },
}


def tersten_yaz(metin: str) -> dict:
    metin = metin or ""
    if not metin:
        return {"success": False, "error": "Metin bos."}
    return {"success": True, "result": metin[::-1],
            "message": "Metin ters cevrildi."}


TOOL_SCHEMAS = [
    {
        "name": TERSTEN_YAZ_SCHEMA["name"],
        "description": TERSTEN_YAZ_SCHEMA["description"],
        "parameters": TERSTEN_YAZ_SCHEMA["parameters"],
        "function": tersten_yaz,
    },
]
