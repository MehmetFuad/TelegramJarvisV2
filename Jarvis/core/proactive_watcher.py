"""proactive_watcher — hafif arka plan gozcusu.

run.py icinde ayri bir asyncio gorevi olarak calisir:
  - 5 dakikada bir portfoyu kontrol eder; +/-%5 ustu harekette arama linki gonderir.
  - 1 dakikada bir CPU/GPU sicakligini kontrol eder; 85C uzerinde uyarir.
  - 30 dakikada bir bekleyen Windows Update'i kontrol eder.
  - 5 dakikada bir yeni/kritik Windows bildirimlerini tarar.
Ayni uyari 20-30 dakika icinde tekrarlanmaz (spam korumasi). Tum hatalar
yutulur; gozcu servisi asla cokertmez.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import socket
import time
from pathlib import Path

from core.db import execute, query
from core.phone_call import initiate_call, send_telegram_notice
from tools.portfolio_tracker import get_quotes, list_holdings
from tools.system_health import (quick_temps, recent_notifications,
                                 windows_update_pending)

log = logging.getLogger("jarvis.watcher")

STOCK_INTERVAL = 300
TEMP_INTERVAL = 60
UPDATE_INTERVAL = 1800
NOTIFY_INTERVAL = 300
TRIGGER_INTERVAL = 30
TRIGGER_COOLDOWN = 600
STOCK_THRESHOLD = 5.0
TEMP_THRESHOLD = 85.0

_ALERTS: dict[str, float] = {}
_SEEN_NOTES: set[str] = set()


def _alert_once(key: str, cooldown: float = 1800.0) -> bool:
    now = time.time()
    last = _ALERTS.get(key, 0)
    if now - last < cooldown:
        return False
    _ALERTS[key] = now
    return True


async def _check_stocks() -> None:
    holdings = await asyncio.to_thread(list_holdings)
    if not holdings:
        return
    quotes = await asyncio.to_thread(get_quotes, [row["symbol"] for row in holdings])
    for symbol, quote_data in quotes.items():
        if not quote_data:
            continue
        change = float(quote_data.get("change_pct") or 0)
        if abs(change) < STOCK_THRESHOLD:
            continue
        direction = "yükseldi" if change > 0 else "değer kaybetti"
        key = f"stock:{symbol}:{int(change)}"
        if not _alert_once(key, cooldown=2400):
            continue
        reason = (
            f"Efendim, {symbol} hissesi bugün %{abs(change):.1f} {direction}. "
            f"Güncel fiyat {quote_data.get('price')} {quote_data.get('currency', '')}. "
            "Rapor vermemi ister misiniz?"
        )
        log.info("Hisse alarmi: %s (%s%%)", symbol, change)
        await asyncio.to_thread(initiate_call, reason)


async def _check_temps() -> None:
    data = await asyncio.to_thread(quick_temps)
    problems = []
    for label, value in (("CPU", data.get("cpu_temp")), ("GPU", data.get("gpu_temp"))):
        if value is not None and float(value) >= TEMP_THRESHOLD:
            problems.append(f"{label} {float(value):.0f}C")
    if not problems:
        return
    message = ("Dikkat efendim, sicaklik yuksek: " + ", ".join(problems) +
               f". RAM %{data.get('ram_percent', 0):.0f}.")
    if _alert_once("temp:" + ",".join(problems), cooldown=1800):
        log.warning("Sicaklik alarmi: %s", message)
        await asyncio.to_thread(send_telegram_notice, message)


async def _check_updates() -> None:
    pending = await asyncio.to_thread(windows_update_pending)
    if not pending:
        return
    if _alert_once("windows_update", cooldown=6 * 3600):
        await asyncio.to_thread(
            send_telegram_notice,
            f"Efendim, {pending} adet bekleyen Windows Update var. "
            "Uygun oldugunuzda güncelleyebiliriz.",
        )


async def _check_notifications() -> None:
    notes = await asyncio.to_thread(recent_notifications, 8)
    keywords = ("güncelle", "guncelle", "update", "hata", "error", "başarısız",
                "basarisiz", "failed", "güvenlik", "guvenlik", "security")
    for note in notes or []:
        digest = hashlib.sha1(note.encode("utf-8", "ignore")).hexdigest()
        if digest in _SEEN_NOTES:
            continue
        _SEEN_NOTES.add(digest)
        if len(_SEEN_NOTES) > 400:
            _SEEN_NOTES.clear()
        if not any(word in note.lower() for word in keywords):
            continue
        if _alert_once("note:" + digest, cooldown=3600):
            await asyncio.to_thread(
                send_telegram_notice, f"Windows bildirimi: {note}")


# --- Kullanici tanimli tetikleyiciler -------------------------------------

def _update_trigger(trigger_id: int, state: str, fired: bool = False) -> None:
    try:
        if fired:
            execute("UPDATE triggers SET state=?, last_fired=? WHERE id=?",
                    (state, time.time(), trigger_id))
        else:
            execute("UPDATE triggers SET state=? WHERE id=?", (state, trigger_id))
    except Exception as exc:  # noqa: BLE001
        log.debug("Tetikleyici durumu guncellenemedi: %s", exc)


def _notify_trigger(trigger: dict, extra: str = "") -> None:
    message = str(trigger.get("message") or "Tetikleyici")
    if extra:
        message = f"{message} {extra}"
    send_telegram_notice(message)


def _folder_names(path: Path) -> list[str]:
    try:
        names = [entry.name for entry in os.scandir(path) if entry.is_file()]
    except OSError:
        return []
    return sorted(names)[:2000]


def _check_folder_trigger(trigger: dict) -> None:
    path = Path(str(trigger.get("target") or ""))
    if not path.is_dir():
        return
    names = _folder_names(path)
    current = json.dumps(names, ensure_ascii=False)
    state_raw = str(trigger.get("state") or "")
    if not state_raw:
        _update_trigger(trigger["id"], current)
        return
    try:
        previous = set(json.loads(state_raw))
    except (ValueError, TypeError):
        previous = set()
    new_files = [name for name in names if name not in previous]
    _update_trigger(trigger["id"], current)
    if not new_files:
        return
    if not _alert_once(f"trigger:{trigger['id']}", cooldown=60):
        return
    sample = ", ".join(new_files[:10])
    _notify_trigger(trigger, f"Yeni: {sample}")


def _check_process_trigger(trigger: dict) -> None:
    import psutil

    from tools.process_killer import _name_matches

    target = str(trigger.get("target") or "").strip().casefold()
    if not target:
        return
    condition = str(trigger.get("condition") or "calisiyor")
    threshold = float(trigger.get("threshold") or 0)
    found = False
    total_mb = 0.0
    for proc in psutil.process_iter(["name"]):
        try:
            name = proc.info.get("name") or ""
        except Exception:  # noqa: BLE001
            continue
        if not _name_matches(name, target):
            continue
        found = True
        if condition == "ram_ustu":
            try:
                total_mb += proc.memory_info().rss / 1024 / 1024
            except Exception:  # noqa: BLE001
                pass
    if condition == "ram_ustu":
        triggered = total_mb >= threshold
        extra = f"({total_mb:.0f} MB)" if triggered else ""
    else:
        triggered = found
        extra = ""
    state_raw = str(trigger.get("state") or "")
    if not state_raw:
        # Ilk kontrol: sessiz baseline (eklenme aninda spam yok).
        _update_trigger(trigger["id"], "1" if triggered else "0")
        return
    was = state_raw == "1"
    if triggered != was:
        _update_trigger(trigger["id"], "1" if triggered else "0",
                        fired=triggered)
    if triggered and not was and _alert_once(
            f"trigger:{trigger['id']}", cooldown=TRIGGER_COOLDOWN):
        _notify_trigger(trigger, extra)


def _check_battery_trigger(trigger: dict) -> None:
    try:
        import psutil

        battery = psutil.sensors_battery()
    except Exception:  # noqa: BLE001
        battery = None
    if battery is None:
        return
    percent = float(battery.percent)
    condition = str(trigger.get("condition") or "altinda")
    threshold = float(trigger.get("threshold") or 20)
    triggered = (percent <= threshold if condition == "altinda"
                 else percent >= threshold)
    state_raw = str(trigger.get("state") or "")
    if not state_raw:
        _update_trigger(trigger["id"], "1" if triggered else "0")
        return
    was = state_raw == "1"
    if triggered != was:
        _update_trigger(trigger["id"], "1" if triggered else "0",
                        fired=triggered)
    if triggered and not was and _alert_once(
            f"trigger:{trigger['id']}", cooldown=TRIGGER_COOLDOWN):
        plugged = "sarjda" if getattr(battery, "power_plugged", False) else "pilde"
        _notify_trigger(trigger, f"(Pil %{percent:.0f}, {plugged})")


def _online() -> bool:
    for host in ("1.1.1.1", "8.8.8.8"):
        try:
            sock = socket.create_connection((host, 53), timeout=3)
            sock.close()
            return True
        except OSError:
            continue
    return False


def _check_network_trigger(trigger: dict) -> None:
    online = _online()
    state_raw = str(trigger.get("state") or "")
    if not state_raw:
        _update_trigger(trigger["id"], "1" if online else "0")
        return
    was_online = state_raw == "1"
    _update_trigger(trigger["id"], "1" if online else "0")
    condition = str(trigger.get("condition") or "kesildi")
    fired = ((condition == "kesildi" and not online and was_online)
             or (condition == "baglandi" and online and not was_online))
    if fired and _alert_once(f"trigger:{trigger['id']}",
                             cooldown=TRIGGER_COOLDOWN):
        _notify_trigger(trigger)


def _check_triggers() -> None:
    rows = query(
        "SELECT id, kind, target, condition, threshold, message, state "
        "FROM triggers WHERE enabled=1")
    for trigger in rows:
        kind = str(trigger.get("kind") or "").lower()
        try:
            if kind == "klasor":
                _check_folder_trigger(trigger)
            elif kind == "surec":
                _check_process_trigger(trigger)
            elif kind == "pil":
                _check_battery_trigger(trigger)
            elif kind == "ag":
                _check_network_trigger(trigger)
        except Exception as exc:  # noqa: BLE001
            log.warning("Tetikleyici %s hatasi: %s", trigger.get("id"), exc)


async def run_proactive_watcher() -> None:
    """Gozcu dongusu (run.py tarafindan calistirilir)."""
    log.info("Arka plan gozcusu basladi (hisse/sicaklik/guncelleme/bildirim/"
             "tetikleyici).")
    await asyncio.sleep(15)
    last_stock = last_temp = last_update = last_notify = last_trigger = 0.0
    while True:
        now = time.monotonic()
        try:
            if now - last_temp >= TEMP_INTERVAL:
                last_temp = now
                await _check_temps()
            if now - last_stock >= STOCK_INTERVAL:
                last_stock = now
                await _check_stocks()
            if now - last_update >= UPDATE_INTERVAL:
                last_update = now
                await _check_updates()
            if now - last_notify >= NOTIFY_INTERVAL:
                last_notify = now
                await _check_notifications()
            if now - last_trigger >= TRIGGER_INTERVAL:
                last_trigger = now
                await asyncio.to_thread(_check_triggers)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("Gozcu adimi hatasi: %s", exc)
        await asyncio.sleep(10)
