"""timer_tool — geri sayim, pomodoro ve kronometre.

- Geri sayim ve pomodoro, mevcut `reminders` tablosuna `kind='timer'` olarak
  yazilir; `core/scheduler.py` vadesi gelince Telegram'a bildirir.
- Kronometre, `data/stopwatch.json` icinde tutulur (baslat/durdur/durum).

Arac: zamanlayici(islem=...)
  baslat            -> dakika/saniye sonra bildir
  pomodoro          -> 25 dk calisma + 5 dk mola (dakika ile degistirilebilir)
  durdur            -> bekleyen zamanlayicilari iptal et
  durum             -> bekleyen zamanlayicilar + kronometre
  kronometre_baslat / kronometre_durdur
"""
from __future__ import annotations

import json
import logging
import threading
import time

from config import settings
from core.db import execute, insert, query

log = logging.getLogger("jarvis.timer")

_STOPWATCH_FILE = settings.data_dir / "stopwatch.json"
_SW_LOCK = threading.Lock()

ZAMANLAYICI_SCHEMA = {
    "name": "zamanlayici",
    "description": (
        "Geri sayim, pomodoro ve kronometre yonetir. islem: "
        "baslat (dakika/saniye sonra Telegram'a bildir), "
        "pomodoro (varsayilan 25 dk calisma + 5 dk mola), "
        "durdur (bekleyen zamanlayicilari iptal), "
        "durum (kalan sureler + kronometre), "
        "kronometre_baslat / kronometre_durdur. "
        "Ornek: '25 dakika pomodoro baslat', '10 dakika sonra bana seslen', "
        "'kronometre baslat'."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "islem": {
                "type": "string",
                "enum": ["baslat", "pomodoro", "durdur", "durum",
                         "kronometre_baslat", "kronometre_durdur"],
                "description": "Yapilacak zamanlayici islemi.",
            },
            "dakika": {"type": "integer", "description": "Sure (dakika)."},
            "saniye": {"type": "integer", "description": "Ek sure (saniye)."},
            "etiket": {"type": "string", "description": "Bildirim metni (opsiyonel)."},
        },
        "required": ["islem"],
    },
}


def _fmt_duration(seconds: float) -> str:
    total = int(max(0, round(seconds)))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def _human(ts: float) -> str:
    return time.strftime("%H:%M:%S", time.localtime(ts))


def _insert_timer(text: str, due: float) -> int:
    return insert(
        "INSERT INTO reminders(text, due_ts, created_ts, status, kind) "
        "VALUES(?,?,?,'pending','timer')", (text, due, time.time()))


def _pending(label: str = "") -> list[dict]:
    if (label or "").strip():
        return query(
            "SELECT id, text, due_ts FROM reminders WHERE status='pending' "
            "AND kind='timer' AND text LIKE ? ORDER BY due_ts", (f"%{label}%",))
    return query(
        "SELECT id, text, due_ts FROM reminders WHERE status='pending' "
        "AND kind='timer' ORDER BY due_ts")


def _read_stopwatch() -> tuple[float, str]:
    try:
        data = json.loads(_STOPWATCH_FILE.read_text(encoding="utf-8"))
        return float(data.get("started") or 0), str(data.get("label") or "")
    except (OSError, ValueError, TypeError):
        return 0.0, ""


def _write_stopwatch(started: float, label: str = "") -> None:
    try:
        _STOPWATCH_FILE.parent.mkdir(parents=True, exist_ok=True)
        temp = _STOPWATCH_FILE.with_suffix(".tmp")
        temp.write_text(json.dumps({"started": started, "label": label}),
                        encoding="utf-8")
        temp.replace(_STOPWATCH_FILE)
    except OSError as exc:
        log.warning("Kronometre kaydedilemedi: %s", exc)


def zamanlayici(islem: str = "", dakika: int = 0, saniye: int = 0,
                etiket: str = "") -> dict:
    action = (islem or "").strip().lower()
    try:
        minutes = max(0, int(dakika or 0))
    except (TypeError, ValueError):
        minutes = 0
    try:
        seconds = max(0, int(saniye or 0))
    except (TypeError, ValueError):
        seconds = 0
    if not action and (minutes or seconds):
        action = "baslat"
    if not action:
        return {"success": False,
                "error": ("islem belirtilmedi: baslat, pomodoro, durdur, durum, "
                          "kronometre_baslat, kronometre_durdur")}

    if action == "baslat":
        total = minutes * 60 + seconds
        if total <= 0:
            return {"success": False, "error": "Pozitif bir sure ver (dakika/saniye)."}
        due = time.time() + total
        text = (etiket or "").strip() or f"{_fmt_duration(total)} doldu"
        timer_id = _insert_timer(text, due)
        if timer_id < 0:
            return {"success": False, "error": "Zamanlayici kaydedilemedi."}
        return {"success": True, "id": timer_id, "minutes": minutes,
                "seconds": seconds, "due": _human(due),
                "message": f"Zamanlayici kuruldu: {_fmt_duration(total)} sonra "
                           f"({_human(due)}) bildirecegim."}

    if action == "pomodoro":
        work = minutes or 25
        break_min = 5
        now = time.time()
        work_due = now + work * 60
        break_due = work_due + break_min * 60
        work_id = _insert_timer(
            f"Pomodoro: {work} dk calisma bitti. {break_min} dk mola ver.", work_due)
        break_id = _insert_timer(
            f"Pomodoro: mola bitti, calismaya don.", break_due)
        return {"success": True, "work_id": work_id, "break_id": break_id,
                "work_minutes": work, "break_minutes": break_min,
                "message": (f"Pomodoro basladi: {work} dk calisma, "
                            f"{break_min} dk mola. Ilk bildirim {_human(work_due)}.")}

    if action in ("durdur", "iptal"):
        label = (etiket or "").strip()
        if label:
            removed = execute(
                "DELETE FROM reminders WHERE status='pending' AND kind='timer' "
                "AND text LIKE ?", (f"%{label}%",))
        else:
            removed = execute(
                "DELETE FROM reminders WHERE status='pending' AND kind='timer'")
        return {"success": True, "removed": max(0, removed),
                "message": f"{max(0, removed)} zamanlayici iptal edildi."}

    if action == "durum":
        now = time.time()
        timers = []
        for row in _pending():
            due = float(row.get("due_ts") or 0)
            timers.append({
                "id": row.get("id"),
                "text": row.get("text", ""),
                "due": _human(due),
                "remaining": _fmt_duration(max(0, due - now)),
            })
        started, label = _read_stopwatch()
        stopwatch = None
        if started:
            stopwatch = {"running": True, "label": label,
                         "elapsed": _fmt_duration(now - started)}
        else:
            stopwatch = {"running": False, "elapsed": "00:00"}
        message = (f"{len(timers)} bekleyen zamanlayici var." if timers
                   else "Bekleyen zamanlayici yok.")
        if stopwatch["running"]:
            message += f" Kronometre: {stopwatch['elapsed']}."
        return {"success": True, "timers": timers, "stopwatch": stopwatch,
                "message": message}

    if action == "kronometre_baslat":
        with _SW_LOCK:
            started, _ = _read_stopwatch()
            if started:
                return {"success": False,
                        "error": "Kronometre zaten calisiyor; once durdur."}
            _write_stopwatch(time.time(), (etiket or "").strip())
        return {"success": True, "message": "Kronometre baslatildi."}

    if action in ("kronometre_durdur", "kronometre_bitir"):
        with _SW_LOCK:
            started, label = _read_stopwatch()
            if not started:
                return {"success": False, "error": "Kronometre calismiyor."}
            elapsed = time.time() - started
            _write_stopwatch(0.0, "")
        suffix = f" ({label})" if label else ""
        return {"success": True, "elapsed_seconds": round(elapsed, 1),
                "elapsed": _fmt_duration(elapsed),
                "message": f"Kronometre durduruldu: {_fmt_duration(elapsed)}{suffix}."}

    return {"success": False,
            "error": f"Bilinmeyen islem: {islem}. Gecerli: baslat, pomodoro, "
                     "durdur, durum, kronometre_baslat, kronometre_durdur"}
