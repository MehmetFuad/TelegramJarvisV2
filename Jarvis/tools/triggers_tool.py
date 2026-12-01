"""triggers_tool — kullanici tanimli olay tetikleyicileri.

Arac: tetikleyici(islem=...)
  ekle     -> klasor / surec / pil / ag tetikleyicisi olusturur
  listele  -> kayitli tetikleyicileri gosterir
  sil      -> id ile siler
  degistir -> id ile ac/kapat

Turler ve kosullar:
  klasor : yeni_dosya         (hedef = klasor yolu)
  surec  : calisiyor | ram_ustu (hedef = surec adi; ram_ustu icin esik MB)
  pil    : altinda | ustunde   (esik = yuzde)
  ag     : kesildi | baglandi

Ornekler: "Indirilenler'e dosya gelince haber ver" (klasor/yeni_dosya),
"Chrome 1 GB RAM'i gecerse uyar" (surec/ram_ustu, esik=1024),
"pil %20'de uyar" (pil/altinda, esik=20).
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

from core.db import execute, insert, query

log = logging.getLogger("jarvis.triggers")

TETIKLEYICI_SCHEMA = {
    "name": "tetikleyici",
    "description": (
        "Kullanici tanimli olay tetikleyicileri kurar. islem: ekle/listele/sil/"
        "degistir. tur: klasor (yeni dosya), surec (calisiyor veya ram_ustu), "
        "pil (altinda/ustunde), ag (kesildi/baglandi). hedef: klasor yolu veya "
        "surec adi; esik: MB veya yuzde; mesaj: bildirim metni. Ornekler: "
        "'Indirilenler'e dosya gelince haber ver', 'Chrome 1 GB RAM gecerse uyar', "
        "'pil %20'de uyar'."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "islem": {
                "type": "string",
                "enum": ["ekle", "listele", "sil", "degistir"],
                "description": "Yapilacak islem.",
            },
            "tur": {
                "type": "string",
                "enum": ["klasor", "surec", "pil", "ag"],
                "description": "Tetikleyici turu.",
            },
            "hedef": {
                "type": "string",
                "description": "Klasor yolu veya surec adi (pil/ag icin bos).",
            },
            "kosul": {
                "type": "string",
                "description": "yeni_dosya/calisiyor/ram_ustu/altinda/ustunde/kesildi/baglandi.",
            },
            "esik": {
                "type": "number",
                "description": "ram_ustu icin MB, pil icin yuzde.",
            },
            "mesaj": {"type": "string", "description": "Bildirim metni."},
            "id": {"type": "integer", "description": "sil/degistir icin tetikleyici id."},
            "enabled": {"type": "boolean", "description": "degistir icin ac/kapat."},
        },
        "required": ["islem"],
    },
}

_KIND_ALIASES = {
    "klasor": "klasor", "folder": "klasor", "dizin": "klasor",
    "surec": "surec", "process": "surec", "uygulama": "surec",
    "pil": "pil", "battery": "pil", "batarya": "pil",
    "ag": "ag", "network": "ag", "internet": "ag",
}
_CONDITIONS = {
    "klasor": {"yeni_dosya", "yeni_dosya_geldi", "dosya_geldi"},
    "surec": {"calisiyor", "ram_ustu", "ram_ustunde"},
    "pil": {"altinda", "ustunde", "alti", "ustu"},
    "ag": {"kesildi", "baglandi"},
}


def _normalize_condition(kind: str, value: str) -> str:
    text = (value or "").strip().lower()
    if kind == "klasor":
        return "yeni_dosya"
    if kind == "surec":
        if text in ("ram_ustu", "ram_ustunde", "ram"):
            return "ram_ustu"
        return "calisiyor"
    if kind == "pil":
        return "ustunde" if text in ("ustunde", "ustu") else "altinda"
    return "baglandi" if text in ("baglandi", "online") else "kesildi"


def _list_triggers() -> dict:
    rows = query(
        "SELECT id, kind, target, condition, threshold, message, enabled, "
        "last_fired FROM triggers ORDER BY id DESC")
    items = []
    for row in rows:
        items.append({
            "id": row.get("id"),
            "tur": row.get("kind"),
            "hedef": row.get("target"),
            "kosul": row.get("condition"),
            "esik": row.get("threshold"),
            "mesaj": row.get("message"),
            "enabled": bool(row.get("enabled")),
        })
    return {"success": True, "count": len(items), "triggers": items,
            "message": (f"{len(items)} tetikleyici var." if items
                        else "Kayitli tetikleyici yok.")}


def tetikleyici(islem: str = "", tur: str = "", hedef: str = "", kosul: str = "",
                esik: float = 0, mesaj: str = "", id: int = 0,
                enabled: bool = True) -> dict:
    action = (islem or "").strip().lower()
    if not action:
        return {"success": False,
                "error": "islem gerekli: ekle, listele, sil, degistir"}

    if action in ("listele", "liste", "list"):
        return _list_triggers()

    if action in ("sil", "delete"):
        try:
            trigger_id = int(id or 0)
        except (TypeError, ValueError):
            trigger_id = 0
        if trigger_id <= 0:
            return {"success": False, "error": "Silinecek tetikleyici id gerekli."}
        removed = execute("DELETE FROM triggers WHERE id=?", (trigger_id,))
        if removed <= 0:
            return {"success": False, "error": "Tetikleyici bulunamadi."}
        return {"success": True, "message": f"{trigger_id} numarali tetikleyici silindi."}

    if action in ("degistir", "ac_kapat", "toggle"):
        try:
            trigger_id = int(id or 0)
        except (TypeError, ValueError):
            trigger_id = 0
        if trigger_id <= 0:
            return {"success": False, "error": "Tetikleyici id gerekli."}
        changed = execute("UPDATE triggers SET enabled=? WHERE id=?",
                          (1 if enabled else 0, trigger_id))
        if changed <= 0:
            return {"success": False, "error": "Tetikleyici bulunamadi."}
        return {"success": True,
                "message": f"Tetikleyici {trigger_id} "
                           f"{'acildi' if enabled else 'kapatildi'}."}

    if action in ("ekle", "kaydet", "add"):
        kind = _KIND_ALIASES.get((tur or "").strip().lower(), "")
        if not kind:
            return {"success": False,
                    "error": "tur gerekli: klasor, surec, pil veya ag."}
        target = (hedef or "").strip()
        condition = _normalize_condition(kind, kosul)
        try:
            threshold = float(esik or 0)
        except (TypeError, ValueError):
            threshold = 0.0
        message = (mesaj or "").strip()

        if kind == "klasor":
            if not target:
                return {"success": False, "error": "Klasor yolu (hedef) gerekli."}
            path = Path(os.path.expandvars(os.path.expanduser(target)))
            if not path.is_dir():
                return {"success": False, "error": f"Klasor bulunamadi: {path}"}
            target = str(path)
            message = message or f"{path} klasorune yeni dosya geldi"
        elif kind == "surec":
            if not target:
                return {"success": False, "error": "Surec adi (hedef) gerekli."}
            if condition == "ram_ustu" and threshold <= 0:
                return {"success": False,
                        "error": "ram_ustu icin esik (MB) pozitif olmali."}
            message = message or (
                f"{target} calisiyor" if condition == "calisiyor"
                else f"{target} {threshold:.0f} MB uzerinde")
        elif kind == "pil":
            if threshold <= 0:
                threshold = 20.0 if condition == "altinda" else 80.0
            message = message or f"Pil %{threshold:.0f} seviyesinde"
        elif kind == "ag":
            message = message or ("Internet kesildi" if condition == "kesildi"
                                  else "Internet baglantisi geri geldi")

        trigger_id = insert(
            "INSERT INTO triggers(kind, target, condition, threshold, message, "
            "enabled, state) VALUES(?,?,?,?,?,1,'')",
            (kind, target, condition, threshold, message),
        )
        if trigger_id < 0:
            return {"success": False, "error": "Tetikleyici kaydedilemedi."}
        return {"success": True, "id": trigger_id, "tur": kind,
                "hedef": target, "kosul": condition, "esik": threshold,
                "message": f"Tetikleyici kuruldu: {message}."}

    return {"success": False,
            "error": f"Bilinmeyen islem: {islem}. Gecerli: ekle, listele, sil, degistir"}
