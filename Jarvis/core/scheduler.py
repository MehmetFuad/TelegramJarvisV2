"""scheduler — hatirlatici ve gunluk brifing dongusu (hafif, asyncio).

Kurallar:
  - Hatirlatma vadesi JARVIS kapaliyken gectiyse acilista GONDERILMEZ;
    'missed' olarak isaretlenir. Sadece calisirken vadesi gelenler bildirilir.
  - Gunluk brifing yalnizca tam saatinde (±60 sn) ve JARVIS acikken tetiklenir.
    PC/JARVIS o saatte kapaliysa o gun atlanir, sonradan telafi edilmez.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime

from core import i18n
from core.db import execute, query
from core.phone_call import send_telegram_notice
from tools.portfolio_tracker import portfoy_durumu
from tools.weather_tool import hava_durumu

log = logging.getLogger("jarvis.scheduler")

SESSION_START = time.time()
TICK_SECONDS = 15
BRIEFING_WINDOW = 60


def _fmt(ts: float) -> str:
    return time.strftime("%d.%m.%Y %H:%M", time.localtime(ts))


def _notify(text: str) -> None:
    if not send_telegram_notice(text):
        log.warning("Zamanlayici bildirimi gonderilemedi: %s", text[:120])


def _build_briefing() -> str:
    english = i18n.current() == "en"
    sections: list[str] = []
    try:
        weather = hava_durumu(gun="bugun")
        tomorrow = hava_durumu(gun="yarin")
        if weather.get("success"):
            sections.append(("Weather: " if english else "Hava: ") + weather["summary"])
            if tomorrow.get("success"):
                sections.append(("Tomorrow: " if english else "Yarin: ") + tomorrow["summary"])
    except Exception as exc:  # noqa: BLE001
        log.debug("Brifing hava hatasi: %s", exc)

    try:
        portfolio = portfoy_durumu()
        if portfolio.get("success") and not portfolio.get("empty"):
            sections.append(("Portfolio: " if english else "Portfoy: ")
                            + str(portfolio.get("summary", ""))[:500])
    except Exception as exc:  # noqa: BLE001
        log.debug("Brifing portfoy hatasi: %s", exc)

    try:
        rows = query(
            "SELECT text, due_ts FROM reminders WHERE status='pending' "
            "ORDER BY due_ts ASC LIMIT 5"
        )
        if rows:
            label = "Reminders: " if english else "Hatirlatmalar: "
            sections.append(label + " | ".join(
                f"{row['text']} ({_fmt(float(row['due_ts']))})" for row in rows))
    except Exception as exc:  # noqa: BLE001
        log.debug("Brifing hatirlatma hatasi: %s", exc)

    header = "JARVIS morning briefing" if english else "JARVIS sabah brifingi"
    if not sections:
        return header + ("\nNo data available." if english else "\nVeri alinamadi.")
    return header + "\n\n" + "\n".join(sections)


def _process_due_reminders() -> None:
    now = time.time()
    rows = query(
        "SELECT id, text, due_ts, kind FROM reminders WHERE status='pending' "
        "AND due_ts<=? ORDER BY due_ts ASC LIMIT 20", (now,))
    for row in rows:
        reminder_id = int(row["id"])
        due_ts = float(row["due_ts"])
        if due_ts < SESSION_START - 30:
            # PC/JARVIS kapaliyken kacirilmis: sessizce atla.
            execute("UPDATE reminders SET status='missed' WHERE id=? AND status='pending'",
                    (reminder_id,))
            log.info("Kacirilan hatirlatma atlandi: %s", row["text"][:80])
            continue
        claimed = execute(
            "UPDATE reminders SET status='sent' WHERE id=? AND status='pending'",
            (reminder_id,))
        if claimed != 1:
            continue
        if (row.get("kind") or "reminder") == "timer":
            text = f"[Zamanlayici] {row['text']}"
        else:
            text = f"Hatirlatma: {row['text']}" if i18n.current() == "tr" \
                else f"Reminder: {row['text']}"
        _notify(text)


def _process_briefings() -> None:
    now = datetime.now()
    today = now.strftime("%Y-%m-%d")
    rows = query("SELECT id, time_hhmm, last_run_date FROM briefings WHERE enabled=1")
    for row in rows:
        if row.get("last_run_date") == today:
            continue
        try:
            hour, minute = [int(part) for part in str(row["time_hhmm"]).split(":", 1)]
        except (ValueError, TypeError):
            continue
        scheduled = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        delta = (now - scheduled).total_seconds()
        if delta < 0 or delta > BRIEFING_WINDOW:
            continue
        if scheduled.timestamp() < SESSION_START - BRIEFING_WINDOW:
            # JARVIS saatinden sonra acildi: bugun telafi yok.
            continue
        claimed = execute(
            "UPDATE briefings SET last_run_date=? WHERE id=? AND last_run_date<>?",
            (today, int(row["id"]), today))
        if claimed != 1:
            continue
        log.info("Sabah brifingi gonderiliyor (%s).", row["time_hhmm"])
        _notify(_build_briefing())


async def run_scheduler() -> None:
    """run.py tarafindan calistirilan hafif dongu."""
    log.info("Zamanlayici basladi (hatirlatici + brifing).")
    while True:
        try:
            await asyncio.to_thread(_process_due_reminders)
            await asyncio.to_thread(_process_briefings)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("Zamanlayici hatasi: %s", exc)
        await asyncio.sleep(TICK_SECONDS)
