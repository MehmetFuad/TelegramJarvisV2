"""Telefon aramasi koprusu — tek kullanimlik token, arama linki, Telegram bildirimi.

Akis:
  1. Telegram `/ara` veya dogal dilde "beni ara" -> `initiate_call()`.
  2. `create_call()` kisa omurlu (varsayilan 15 dk) tek kullanimlik token uretir.
  3. Telegram'a `{PUBLIC_TUNNEL_URL}/call/{token}` linki gonderilir.
  4. Telefon sayfasi WebSocket ile baglaninca token tuketilir.

PUBLIC_TUNNEL_URL bos ise localhost linki uretilir (telefon erisemez; Cloudflare
Tunnel kurulumu README'de).
"""
from __future__ import annotations

import logging
import secrets
import threading
import time

from config import settings

log = logging.getLogger("jarvis.phone")

_LOCK = threading.Lock()
_TOKENS: dict[str, dict] = {}


def _cleanup_locked() -> None:
    now = time.time()
    for token in [t for t, data in _TOKENS.items() if data.get("expires", 0) <= now]:
        _TOKENS.pop(token, None)


def public_base_url() -> str:
    base = (getattr(settings, "public_base_url", "") or "").strip().rstrip("/")
    if base:
        return base
    host = (settings.dashboard_host or "127.0.0.1").strip()
    if host in ("0.0.0.0", "::", ""):
        host = "127.0.0.1"
    return f"http://{host}:{settings.dashboard_port}"


def create_call(reason: str = "", ttl: int | None = None) -> dict:
    """Yeni tek kullanimlik arama tokeni + tam URL uretir."""
    token = secrets.token_urlsafe(18)
    ttl = int(ttl or getattr(settings, "call_token_ttl", 900) or 900)
    expires = time.time() + ttl
    reason = (reason or "").strip()
    with _LOCK:
        _cleanup_locked()
        _TOKENS[token] = {"reason": reason, "created": time.time(),
                          "expires": expires, "used": False}
    return {"token": token, "url": f"{public_base_url()}/call/{token}",
            "expires_at": expires, "ttl": ttl, "reason": reason}


def peek_token(token: str) -> dict | None:
    """Tuketmeden token durumunu doner (sayfa acilisi icin)."""
    with _LOCK:
        _cleanup_locked()
        data = _TOKENS.get(token)
        if not data or data.get("used"):
            return None
        return dict(data)


def validate_token(token: str, consume: bool = True) -> dict | None:
    """Token gecerli mi? consume=True ise tek kullanimlik olarak isaretler."""
    with _LOCK:
        _cleanup_locked()
        data = _TOKENS.get(token)
        if not data:
            return None
        if data.get("used") and consume:
            return None
        if data.get("expires", 0) <= time.time():
            _TOKENS.pop(token, None)
            return None
        if consume:
            data["used"] = True
        return dict(data)


def revoke(token: str) -> None:
    with _LOCK:
        _TOKENS.pop(token, None)


def send_telegram_notice(text: str, chat_id: int | None = None) -> bool:
    """Telegram'a duz mesaj gonderir (arka plan gozcusu de kullanir)."""
    token = settings.telegram_bot_token
    target = chat_id or settings.allowed_telegram_user_id
    if not token or not target:
        log.warning("Telegram bildirimi atlandi: token/chat_id eksik.")
        return False
    try:
        import requests

        resp = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": target, "text": (text or "")[:3900],
                  "disable_web_page_preview": False},
            timeout=12,
        )
        ok = bool(resp.json().get("ok"))
        if not ok:
            log.warning("Telegram bildirimi reddedildi: %s", resp.text[:200])
        return ok
    except Exception as exc:  # noqa: BLE001
        log.warning("Telegram bildirimi gonderilemedi: %s", exc)
        return False


def build_call_message(reason: str, url: str, ttl: int) -> str:
    minutes = max(1, int(ttl // 60))
    body = reason.strip() or "Sizi aradim efendim, nasil yardimci olabilirim?"
    return (
        "JARVIS ARAMA\n\n"
        f"{body}\n\n"
        f"Aramayi cevapla: {url}\n"
        f"(Tek kullanimlik baglanti, {minutes} dakika gecerli.)"
    )


def initiate_call(reason: str = "", notify: bool = True) -> dict:
    """Arama linki olusturur; istenirse Telegram'a gonderir."""
    info = create_call(reason)
    info["telegram_sent"] = False
    if notify:
        info["telegram_sent"] = send_telegram_notice(
            build_call_message(info["reason"], info["url"], info["ttl"])
        )
    log.info("Arama linki olusturuldu (telegram=%s, ttl=%ss).",
             info["telegram_sent"], info["ttl"])
    return info
