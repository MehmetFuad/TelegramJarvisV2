"""reminders — kalici hatirlaticilar + gunluk brifing planlama.

Davranis notu: hatirlatma saati PC/JARVIS kapaliyken gecmisse, acilista
bildirilmez (sessizce 'missed' isaretlenir). Sadece JARVIS calisirken vadesi
gelen hatirlatmalar gonderilir. Gunluk brifing de yalnizca tam saatinde ve
JARVIS acikken tetiklenir.

Tool'lar: hatirlatici_ekle, hatirlatici_listele, hatirlatici_sil, brifing_ayarla.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timedelta

from core.db import execute, insert, query

log = logging.getLogger("jarvis.reminders")

TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")

HATIRLATICI_EKLE_SCHEMA = {
    "name": "hatirlatici_ekle",
    "description": (
        "Belirli bir zamanda hatirlatma kurar. '10 dakika sonra', 'yarin 08:30' "
        "gibi isteklerde dakika_sonra veya tarih_saat kullan. JARVIS/PC kapaliyken "
        "vadesi gecen hatirlatmalar sonradan bildirilmez."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "metin": {"type": "string", "description": "Hatirlatma metni."},
            "dakika_sonra": {"type": "integer", "description": "Kac dakika sonra (opsiyonel)."},
            "tarih_saat": {
                "type": "string",
                "description": "Orn. '2026-11-21 08:30', '21.11.2026 08:30' veya '18:45'.",
            },
        },
        "required": ["metin"],
    },
}

HATIRLATICI_LISTELE_SCHEMA = {
    "name": "hatirlatici_listele",
    "description": "Kayitli bekleyen hatirlatmalari listeler.",
    "parameters": {"type": "object", "properties": {}},
}

HATIRLATICI_SIL_SCHEMA = {
    "name": "hatirlatici_sil",
    "description": "Bir hatirlaticiyi id ile siler.",
    "parameters": {
        "type": "object",
        "properties": {"id": {"type": "integer", "description": "Hatirlatma id'si."}},
        "required": ["id"],
    },
}

BRIFING_AYARLA_SCHEMA = {
    "name": "brifing_ayarla",
    "description": (
        "Gunluk sabah brifingi ayarlar (hava + portfoy + hatirlatmalar). Orn. "
        "saat='08:00'. kapat=true ile devre disi birakir."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "saat": {"type": "string", "description": "HH:MM (orn. 08:00)."},
            "kapat": {"type": "boolean", "description": "True ise brifingi kapatir."},
        },
    },
}


def _human(ts: float) -> str:
    return time.strftime("%d.%m.%Y %H:%M", time.localtime(ts))


def _parse_due(dakika_sonra: int, tarih_saat: str) -> tuple[float, str] | tuple[None, str]:
    now = time.time()
    try:
        minutes = int(dakika_sonra or 0)
    except (TypeError, ValueError):
        minutes = 0
    if minutes > 0:
        due = now + minutes * 60
        return due, _human(due)
    text = (tarih_saat or "").strip()
    if not text:
        return None, "Zaman belirtilmedi (dakika_sonra veya tarih_saat gerekli)."
    formats = ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%d.%m.%Y %H:%M",
               "%d/%m/%Y %H:%M", "%d.%m.%Y %H.%M", "%d.%m %H:%M")
    for fmt in formats:
        try:
            moment = datetime.strptime(text, fmt)
            due = moment.timestamp()
            if due <= now:
                return None, "Verilen zaman gecmis; ileri bir zaman soyle."
            return due, _human(due)
        except ValueError:
            continue
    match = TIME_RE.match(text)
    if match:
        moment = datetime.now().replace(hour=int(match.group(1)),
                                        minute=int(match.group(2)),
                                        second=0, microsecond=0)
        if moment.timestamp() <= now:
            moment += timedelta(days=1)
        return moment.timestamp(), _human(moment.timestamp())
    return None, "Zamani anlayamadim. Orn. '30' dakika_sonra veya '2026-11-21 08:30'."


def hatirlatici_ekle(metin: str, dakika_sonra: int = 0, tarih_saat: str = "") -> dict:
    metin = (metin or "").strip()
    if not metin:
        return {"success": False, "error": "Hatirlatma metni bos olamaz."}
    due, info = _parse_due(dakika_sonra, tarih_saat)
    if due is None:
        return {"success": False, "error": info}
    reminder_id = insert(
        "INSERT INTO reminders(text, due_ts, created_ts, status, kind) "
        "VALUES(?,?,?,'pending','reminder')",
        (metin, due, time.time()),
    )
    if reminder_id < 0:
        return {"success": False, "error": "Hatirlatma kaydedilemedi."}
    return {"success": True, "id": reminder_id, "due": info,
            "message": f"'{metin}' icin hatirlatma kuruldu: {info}."}


def hatirlatici_listele() -> dict:
    rows = query(
        "SELECT id, text, due_ts FROM reminders WHERE status='pending' "
        "ORDER BY due_ts ASC LIMIT 50"
    )
    for row in rows:
        row["due"] = _human(float(row["due_ts"]))
    return {"success": True, "count": len(rows), "reminders": rows,
            "message": f"{len(rows)} bekleyen hatirlatma var."}


def hatirlatici_sil(id: int) -> dict:
    try:
        reminder_id = int(id)
    except (TypeError, ValueError):
        return {"success": False, "error": "Gecersiz hatirlatma id."}
    removed = execute("DELETE FROM reminders WHERE id=?", (reminder_id,))
    if removed <= 0:
        return {"success": False, "error": "Hatirlatma bulunamadi."}
    return {"success": True, "message": f"{reminder_id} numarali hatirlatma silindi."}


def brifing_ayarla(saat: str = "08:00", kapat: bool = False) -> dict:
    if kapat:
        if (saat or "").strip():
            execute("UPDATE briefings SET enabled=0 WHERE time_hhmm=?", (saat.strip(),))
            return {"success": True, "message": f"{saat} brifingi kapatildi."}
        execute("UPDATE briefings SET enabled=0")
        return {"success": True, "message": "Tum brifingler kapatildi."}
    match = TIME_RE.match((saat or "").strip())
    if not match:
        return {"success": False, "error": "Saat HH:MM formatinda olmali (orn. 08:00)."}
    hhmm = f"{int(match.group(1)):02d}:{match.group(2)}"
    existing = query("SELECT id FROM briefings WHERE time_hhmm=?", (hhmm,))
    if existing:
        execute("UPDATE briefings SET enabled=1 WHERE time_hhmm=?", (hhmm,))
    else:
        execute("INSERT INTO briefings(time_hhmm, enabled, last_run_date) "
                "VALUES(?,1,'')", (hhmm,))
    return {"success": True, "time": hhmm,
            "message": f"Gunluk brifing {hhmm} icin ayarlandi (JARVIS acikken)."}


def brifing_listesi() -> list[dict]:
    return query("SELECT id, time_hhmm, enabled, last_run_date FROM briefings ORDER BY time_hhmm")
