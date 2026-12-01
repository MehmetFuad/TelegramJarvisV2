"""clipboard_transform — panodaki metni donustur (buyuk/kucuk/cevir/ayikla).

Arac: pano_donustur(islem=..., dil=..., yaz=True)
  buyuk / kucuk / baslik / kirp / ters
  linkler / emailler / numaralar          -> listeyi ayiklar
  cevir / ozetle                          -> Gemini ile cevirir/ozetler

Sonuc varsayilan olarak panoya geri yazilir (yaz=False ile kapatilabilir).
Turkce buyuk/kucuk harf donusumleri (i/İ, ı/I) dogru yapilir.
"""
from __future__ import annotations

import logging
import re

from config import settings

log = logging.getLogger("jarvis.clipboard_transform")

_API_URL = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE = re.compile(r"(?:\+?90)?\s?0?\d{3}[\s.-]?\d{3}[\s.-]?\d{2}[\s.-]?\d{2}")

_LANG_NAMES = {
    "tr": "Turkish", "en": "English", "de": "German", "fr": "French",
    "es": "Spanish", "ar": "Arabic", "ru": "Russian", "it": "Italian",
}

PANO_DONUSTUR_SCHEMA = {
    "name": "pano_donustur",
    "description": (
        "Panodaki metni donusturur ve panoya geri yazar. islem: buyuk, kucuk, "
        "baslik, kirp, ters, linkler, emailler, numaralar, cevir, ozetle. "
        "cevir/ozetle icin dil kodu verilebilir (tr/en/de/fr/es/ar/ru). "
        "Ornekler: 'panodaki metni buyuk harfe cevir', 'panodakini ingilizceye "
        "cevir', 'panodaki linkleri ayikla'."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "islem": {
                "type": "string",
                "enum": ["buyuk", "kucuk", "baslik", "kirp", "ters", "linkler",
                         "emailler", "numaralar", "cevir", "ozetle"],
                "description": "Yapilacak donusum.",
            },
            "dil": {
                "type": "string",
                "description": "cevir/ozetle hedef dili (varsayilan en).",
            },
            "yaz": {
                "type": "boolean",
                "description": "Sonucu panoya yaz (varsayilan true).",
            },
        },
        "required": ["islem"],
    },
}


def _upper_tr(text: str) -> str:
    return text.replace("i", "İ").replace("ı", "I").upper()


def _lower_tr(text: str) -> str:
    return text.replace("I", "ı").replace("İ", "i").lower()


def _gemini(prompt: str) -> str:
    from google.genai import types

    from core.gemini_brain import generate_with_failover

    holder = {}

    def call(client, _index):
        response = client.models.generate_content(
            model=settings.gemini_model,
            contents=[types.Content(role="user",
                                    parts=[types.Part.from_text(text=prompt)])],
            config=types.GenerateContentConfig(temperature=0.1),
        )
        holder["text"] = (getattr(response, "text", None) or "").strip()
        return response

    generate_with_failover(call)
    return holder.get("text", "")


def pano_donustur(islem: str = "", dil: str = "en", yaz: bool = True) -> dict:
    action = (islem or "").strip().lower()
    if not action:
        return {"success": False,
                "error": ("islem gerekli: buyuk, kucuk, baslik, kirp, ters, "
                          "linkler, emailler, numaralar, cevir, ozetle")}
    try:
        import pyperclip
    except ImportError:
        return {"success": False, "error": "pyperclip kurulu degil ('pip install pyperclip')."}
    try:
        text = pyperclip.paste() or ""
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"Pano okunamadi: {exc}"}
    if not text.strip():
        return {"success": False, "error": "Pano bos."}

    action = (islem or "").strip().lower()
    items = None
    result = ""

    if action == "buyuk":
        result = _upper_tr(text)
    elif action == "kucuk":
        result = _lower_tr(text)
    elif action == "baslik":
        result = text.title()
    elif action == "kirp":
        result = text.strip()
    elif action == "ters":
        result = text[::-1]
    elif action == "linkler":
        items = list(dict.fromkeys(_API_URL.findall(text)))
        result = "\n".join(items)
    elif action == "emailler":
        items = list(dict.fromkeys(_EMAIL.findall(text)))
        result = "\n".join(items)
    elif action == "numaralar":
        items = list(dict.fromkeys(match.strip() for match in _PHONE.findall(text)))
        result = "\n".join(items)
    elif action in ("cevir", "ozetle"):
        lang = _LANG_NAMES.get((dil or "en").strip().lower()[:2], "English")
        payload = text[:20000]
        if action == "cevir":
            prompt = (f"Translate the following text into {lang}. Return ONLY the "
                      f"translation, without any explanation:\n\n{payload}")
        else:
            prompt = (f"Summarize the following text in {lang} in at most 6 "
                      f"bullet points. Return ONLY the summary:\n\n{payload}")
        try:
            result = _gemini(prompt)
        except Exception as exc:  # noqa: BLE001
            from core.gemini_brain import _friendly_error

            return {"success": False, "error": _friendly_error(exc)}
        if not result:
            return {"success": False, "error": "Gemini bos sonuc dondurdu."}
    else:
        return {"success": False,
                "error": f"Bilinmeyen islem: {islem}. Gecerli: buyuk, kucuk, "
                         "baslik, kirp, ters, linkler, emailler, numaralar, "
                         "cevir, ozetle"}

    written = False
    if yaz and result:
        try:
            pyperclip.copy(result)
            written = True
        except Exception as exc:  # noqa: BLE001
            log.warning("Panoya yazilamadi: %s", exc)

    out = {
        "success": True,
        "islem": action,
        "result": result[:10000],
        "written": written,
        "chars": len(result),
        "message": (f"{action} uygulandi"
                    + (" ve panoya yazildi." if written else ".")),
    }
    if items is not None:
        out["items"] = items[:100]
        out["count"] = len(items)
    return out
