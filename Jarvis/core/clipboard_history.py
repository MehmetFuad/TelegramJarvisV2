"""clipboard_history — panoya kopyalanan metinleri arka planda kaydeder.

Davranis:
  - Daemon thread ~1.5 sn'de bir panoyu okur (pyperclip).
  - Yeni/degisen metni `data/jarvis.db` icindeki `clipboard_history` tablosuna
    yazar; ardisik ayni icerik tekrar kaydedilmez.
  - Son MAX_ENTRIES (500) kayit tutulur; eskiler budanir.
  - Tur siniflandirmasi: url / number / email / text.
  - pyperclip yoksa servisi cokertmez; yalnizca uyari loglar ve durur.

run.py acilisinda start(), kapanista stop() cagrir.
"""
from __future__ import annotations

import logging
import re
import threading

from core.db import execute, insert

log = logging.getLogger("jarvis.clipboard")

POLL_SECONDS = 1.5
MAX_ENTRIES = 500
MAX_CONTENT_CHARS = 100_000

_URL_RE = re.compile(r"^https?://\S+$", re.IGNORECASE)
_EMAIL_RE = re.compile(r"^[\w.+-]+@[\w-]+\.[\w.-]+$")
_NUMBER_RE = re.compile(r"^\+?\d[\d\s().-]{5,}\d$")

_stop = threading.Event()
_thread: threading.Thread | None = None
_last: str = ""


def classify(text: str) -> str:
    value = (text or "").strip()
    if _URL_RE.match(value):
        return "url"
    if _EMAIL_RE.match(value):
        return "email"
    if _NUMBER_RE.match(value):
        return "number"
    return "text"


def _store(text: str) -> None:
    global _last
    text = (text or "").strip()
    if not text or text == _last:
        return
    _last = text
    payload = text[:MAX_CONTENT_CHARS]
    try:
        insert(
            "INSERT INTO clipboard_history(content, kind) VALUES(?,?)",
            (payload, classify(payload)),
        )
        execute(
            "DELETE FROM clipboard_history WHERE id NOT IN "
            "(SELECT id FROM clipboard_history ORDER BY id DESC LIMIT ?)",
            (MAX_ENTRIES,),
        )
        log.debug("Pano kaydedildi: %s (%d karakter)", classify(payload), len(payload))
    except Exception as exc:  # noqa: BLE001
        log.debug("Pano kaydedilemedi: %s", exc)


def _run() -> None:
    try:
        import pyperclip
    except ImportError:
        log.warning("pyperclip yok; pano gecmisi dinleyicisi calismayacak.")
        return
    global _last
    try:
        _last = (pyperclip.paste() or "").strip()
    except Exception:  # noqa: BLE001
        _last = ""
    log.info("Pano gecmisi dinleyicisi basladi.")
    while not _stop.is_set():
        try:
            current = pyperclip.paste()
        except Exception:  # noqa: BLE001
            current = None
        if current:
            _store(current)
        _stop.wait(POLL_SECONDS)


def start() -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_run, name="jarvis-clipboard", daemon=True)
    _thread.start()


def stop(timeout: float = 3.0) -> None:
    _stop.set()
    thread = _thread
    if thread and thread.is_alive():
        thread.join(timeout=timeout)
