"""clipboard_tool — panoya okuma/yazma (pyperclip) + pano gecmisi (time-machine)."""
from __future__ import annotations

import re
import webbrowser

from core.db import query

PANO_OKU_SCHEMA = {
    "name": "pano_oku",
    "description": (
        "Windows panosundaki metni okur. 'Panodakini ozetle/cevir' gibi "
        "isteklerde once bunu kullan, sonra icerigi isle."
    ),
    "parameters": {"type": "object", "properties": {}},
}

PANO_YAZ_SCHEMA = {
    "name": "pano_yaz",
    "description": "Verilen metni Windows panosuna kopyalar.",
    "parameters": {
        "type": "object",
        "properties": {
            "metin": {"type": "string", "description": "Panoya kopyalanacak metin."},
        },
        "required": ["metin"],
    },
}


def _clip():
    try:
        import pyperclip
    except ImportError as exc:
        raise RuntimeError("pyperclip kurulu degil ('pip install pyperclip').") from exc
    return pyperclip


def pano_oku() -> dict:
    try:
        text = _clip().paste() or ""
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"Pano okunamadi: {exc}"}
    if not text.strip():
        return {"success": True, "text": "", "message": "Pano bos."}
    return {"success": True, "text": text[:20000],
            "truncated": len(text) > 20000,
            "message": f"Panodan {min(len(text), 20000)} karakter okundu."}


def pano_yaz(metin: str) -> dict:
    metin = metin or ""
    if not metin:
        return {"success": False, "error": "Panoya yazilacak metin bos."}
    try:
        _clip().copy(metin)
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"Panoya yazilamadi: {exc}"}
    return {"success": True, "length": len(metin), "message": "Panoya kopyalandi."}


PANO_GECMISI_SCHEMA = {
    "name": "pano_gecmisi",
    "description": (
        "Pano gecmisinde (arka planda kaydedilen son kopyalanan metinler) "
        "arama yapar. 'Az once kopyaladigim sey neydi', 'bugun kopyaladigim "
        "linkleri listele', 'kopyaladigim telefon numaralari' gibi isteklerde "
        "kullan. tur: url / number / email / text / all."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "sorgu": {"type": "string", "description": "Aranacak kelime (opsiyonel)."},
            "tur": {
                "type": "string",
                "enum": ["all", "url", "number", "email", "text"],
                "description": "Icerik turu filtresi (varsayilan all).",
            },
            "limit": {"type": "integer", "description": "En fazla kayit (1-50)."},
        },
    },
}

PANO_GECMISINI_AC_SCHEMA = {
    "name": "pano_gecmisini_ac",
    "description": (
        "Pano gecmisindeki bir URL'yi tarayicida acar. 'Az once kopyaladigim "
        "linki ac' dendiginde id vermeden (en son link), belirli bir kayit icin "
        "id vererek kullan."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "id": {"type": "integer", "description": "Kayit id'si (0 = en son)."},
            "tur": {
                "type": "string",
                "enum": ["url", "text", "number", "email"],
                "description": "id verilmezse hangi turdeki en son kayit acilsin (varsayilan url).",
            },
        },
    },
}


def pano_gecmisi(sorgu: str = "", limit: int = 10, tur: str = "") -> dict:
    try:
        limit = max(1, min(int(limit or 10), 50))
    except (TypeError, ValueError):
        limit = 10
    kind = (tur or "").strip().lower()
    conditions: list[str] = []
    params: list = []
    if (sorgu or "").strip():
        conditions.append("content LIKE ?")
        params.append(f"%{sorgu.strip()}%")
    if kind and kind != "all":
        conditions.append("kind = ?")
        params.append(kind)
    where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
    rows = query(
        "SELECT id, content, kind, created_at FROM clipboard_history"
        + where + " ORDER BY id DESC LIMIT ?",
        tuple(params + [limit]),
    )
    results = []
    for row in rows:
        content = str(row.get("content", ""))
        results.append({
            "id": row.get("id"),
            "kind": row.get("kind", "text"),
            "created_at": row.get("created_at", ""),
            "length": len(content),
            "content": content[:500],
            "truncated": len(content) > 500,
        })
    return {
        "success": True,
        "count": len(results),
        "results": results,
        "message": (f"Pano gecmisinde {len(results)} kayit bulundu." if results
                    else "Pano gecmisinde eslesme bulunamadi."),
    }


def pano_gecmisini_ac(id: int = 0, tur: str = "url") -> dict:
    try:
        record_id = int(id or 0)
    except (TypeError, ValueError):
        record_id = 0
    kind = (tur or "url").strip().lower()
    if record_id:
        rows = query(
            "SELECT id, content, kind FROM clipboard_history WHERE id=?",
            (record_id,),
        )
    else:
        if kind and kind != "all":
            rows = query(
                "SELECT id, content, kind FROM clipboard_history "
                "WHERE kind=? ORDER BY id DESC LIMIT 1", (kind,),
            )
        else:
            rows = query(
                "SELECT id, content, kind FROM clipboard_history "
                "ORDER BY id DESC LIMIT 1",
            )
    if not rows:
        return {"success": False,
                "error": "Pano gecmisinde acilacak kayit bulunamadi."}
    row = rows[0]
    content = str(row.get("content", "")).strip()
    if not re.match(r"^https?://\S+$", content, re.IGNORECASE):
        return {"success": False, "id": row.get("id"),
                "error": "Bu kayit bir URL degil; acilamaz.",
                "content": content[:300]}
    try:
        webbrowser.open(content)
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"Tarayici acilamadi: {exc}"}
    return {"success": True, "id": row.get("id"), "url": content,
            "message": f"Pano gecmisindeki link acildi: {content}"}
