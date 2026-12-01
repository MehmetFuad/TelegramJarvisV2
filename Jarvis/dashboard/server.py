"""JARVIS dashboard backend — FastAPI, sadece 127.0.0.1 dinler.

Endpoint'ler:
    GET  /                        -> kontrol paneli (index.html)
    GET  /api/status              -> bot/Gemini durumu (boolean'lar, asla secret yok)
    GET  /api/logs?limit=50       -> son log kayitlari
    GET  /api/decisions?limit=50  -> onay/ret/secim gecmisi
    GET  /api/apps                -> kayitli uygulamalar
    POST /api/apps                -> {"action":"add","name","path"} veya {"action":"delete","name"}
    GET  /api/channels            -> kayitli kanallar
    POST /api/channels            -> {"action":"add","name","channel_id"} veya {"action":"delete","name"}
    GET  /api/health              -> {"status": "ok"}
    POST /api/shutdown            -> duzgun kapatma ister
    POST /api/chat                -> masaustu metin komutu (Telegram ile ayni cekirdek)
    POST /api/chat/resolve        -> masaustu onay/secim cozumu
    POST /api/voice_command       -> ses kaydi (base64) -> transkript + cevap
    GET  /api/files?rel=...       -> data/ altindaki uretilmis dosyalari indirir
    POST /api/scan-shortcuts      -> kisayol indeksini yeniler

run.py tarafindan ayni process'te calistirilir (run_dashboard).
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import subprocess
import sys
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, Response
from pydantic import BaseModel

from config import settings
from core import i18n, phone_call
from core import status as shared_status
from core.channel_flow import (
    DESKTOP_CHANNEL,
    process_text,
    resolve_choice,
    resolve_confirmation,
    session_key,
    transcribe_and_answer,
)
from core.logger import get_recent_decisions, get_recent_logs
from core.voice_engine import greeting_audio, synthesize
from tools.knowledge_base import bilgi_ara, not_ekle, not_sil
from tools.memory_music import get_music_preferences, get_recent_memories
from tools.portfolio_tracker import portfoy_durumu
from tools.reminders import (brifing_ayarla, brifing_listesi, hatirlatici_ekle,
                             hatirlatici_listele, hatirlatici_sil)
from tools.system_control import sistem_kontrolu
from tools.system_health import quick_status
from tools.weather_tool import hava_durumu

log = logging.getLogger("jarvis.dashboard")

BASE_DIR = Path(__file__).resolve().parent
INDEX_FILE = BASE_DIR / "static" / "index.html"
CALL_FILE = BASE_DIR / "static" / "call.html"

DESKTOP_KEY = session_key(DESKTOP_CHANNEL, "local")

app = FastAPI(title="JARVIS Dashboard", docs_url=None, redoc_url=None, openapi_url=None)


class AppChange(BaseModel):
    action: str  # "add" | "delete"
    name: str = ""
    path: str = ""


class ChannelChange(BaseModel):
    action: str  # "add" | "delete"
    name: str = ""
    channel_id: str = ""


@app.get("/")
async def index():
    if not INDEX_FILE.is_file():
        raise HTTPException(status_code=500, detail="Arayuz dosyasi bulunamadi.")
    return FileResponse(INDEX_FILE)


@app.get("/api/status")
async def api_status():
    from tools import list_tools

    try:
        from core.tunnel_manager import info as tunnel_info

        tunnel = tunnel_info()
    except Exception:  # noqa: BLE001
        tunnel = {}
    snap = shared_status.snapshot()
    last_msg = snap["last_message_at"]
    last_gem = snap["last_gemini_at"]
    try:
        from core import voice_engine

        voice_engine_name = voice_engine.engine_name()
        voice_ready = voice_engine.ready()
    except Exception:  # noqa: BLE001
        voice_engine_name, voice_ready = "", False
    return {
        "bot_running": snap["bot_running"],
        "gemini_ok": snap["gemini_ok"],
        "uptime_seconds": snap["uptime_seconds"],
        "message_count": snap["message_count"],
        "last_message_at": _fmt_ts(last_msg),
        "last_gemini_at": _fmt_ts(last_gem),
        # Sadece boolean: gercek degerler ASLA donulmez.
        "telegram_configured": bool(settings.telegram_bot_token),
        "gemini_configured": bool(settings.gemini_api_keys or settings.gemini_api_key),
        "gemini_key_count": len(settings.gemini_api_keys or []),
        "gemini_model": settings.gemini_model,
        "tool_count": len(list_tools()),
        "last_crash": snap.get("last_crash"),
        "tunnel_url": tunnel.get("url", ""),
        "tunnel_running": bool(tunnel.get("running")),
        "voice_engine": voice_engine_name,
        "voice_ready": voice_ready,
    }


@app.get("/api/health")
async def api_health():
    return {"status": "ok"}


@app.post("/api/shutdown")
async def api_shutdown():
    shared_status.request_stop()
    log.info("Dashboard: kapatma istendi.")
    return {"ok": True, "message": "Kapatiliyor."}


@app.post("/api/restart")
async def api_restart():
    """JARVIS'i (bot + dashboard + tunnel) tamamen yeniden baslatir."""
    global _RESTARTING
    if _RESTARTING:
        return {"ok": True, "message": "Yeniden baslatma zaten planlandi."}
    try:
        _schedule_restart()
    except Exception as exc:  # noqa: BLE001
        log.exception("Yeniden baslatma planlanamadi: %s", exc)
        raise HTTPException(status_code=500,
                            detail=f"Yeniden baslatma planlanamadi: {exc}")
    _RESTARTING = True
    log.info("Dashboard: yeniden baslatma istendi; yeni surec 5 sn sonra baslayacak.")
    asyncio.get_running_loop().call_later(0.8, shared_status.request_stop)
    return {"ok": True, "message": "Yeniden baslatiliyor (yaklasik 10-15 sn)."}


def _fmt_ts(epoch: float | None) -> str | None:
    if not epoch:
        return None
    import time

    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(epoch))


@app.get("/api/logs")
async def api_logs(limit: int = 50):
    return {"logs": get_recent_logs(limit)}


@app.get("/api/decisions")
async def api_decisions(limit: int = 50):
    return {"decisions": get_recent_decisions(limit)}


@app.get("/api/apps")
async def api_apps():
    from tools.open_application import load_apps

    apps = load_apps()
    return {"apps": [{"name": k, "path": v} for k, v in sorted(apps.items())]}


@app.post("/api/apps")
async def api_apps_change(change: AppChange):
    from tools.open_application import APPS_FILE, load_apps

    apps = load_apps()
    action = change.action.strip().lower()
    name = change.name.strip()
    if action == "add":
        if not name or not change.path.strip():
            raise HTTPException(status_code=400, detail="Uygulama adi ve dosya yolu gerekli.")
        apps[name] = change.path.strip()
        _write_flat(APPS_FILE, apps)
        log.info("Dashboard: uygulama eklendi: %s", name)
        return {"ok": True, "apps": [{"name": k, "path": v} for k, v in sorted(apps.items())]}
    if action == "delete":
        key = next((k for k in apps if k.lower() == name.lower()), None)
        if key is None:
            raise HTTPException(status_code=404, detail="Uygulama bulunamadi.")
        del apps[key]
        _write_flat(APPS_FILE, apps)
        log.info("Dashboard: uygulama silindi: %s", key)
        return {"ok": True, "apps": [{"name": k, "path": v} for k, v in sorted(apps.items())]}
    raise HTTPException(status_code=400, detail="action 'add' veya 'delete' olmali.")


def _write_flat(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


@app.get("/api/channels")
async def api_channels():
    from tools.youtube import load_channels

    channels = load_channels()
    return {"channels": [{"name": k, "channel_id": v} for k, v in sorted(channels.items())]}


@app.post("/api/channels")
async def api_channels_change(change: ChannelChange):
    from tools.youtube import load_channels, register_channel, save_channels

    action = change.action.strip().lower()
    name = change.name.strip().lower()
    if action == "add":
        result = register_channel(name, change.channel_id)
        if not result.get("success"):
            raise HTTPException(status_code=400, detail=result.get("error", "Kaydedilemedi."))
        log.info("Dashboard: kanal eklendi: %s", name)
        channels = load_channels()
        return {"ok": True, "channels": [{"name": k, "channel_id": v} for k, v in sorted(channels.items())]}
    if action == "delete":
        channels = load_channels()
        key = next((k for k in channels if k.lower() == name), None)
        if key is None:
            raise HTTPException(status_code=404, detail="Kanal bulunamadi.")
        del channels[key]
        save_channels(channels)
        log.info("Dashboard: kanal silindi: %s", key)
        return {"ok": True, "channels": [{"name": k, "channel_id": v} for k, v in sorted(channels.items())]}
    raise HTTPException(status_code=400, detail="action 'add' veya 'delete' olmali.")


class ChatIn(BaseModel):
    message: str = ""


class ChatResolveIn(BaseModel):
    kind: str = ""  # "confirm" | "choice"
    value: str = ""  # "yes" | "no" | option_id


class VoiceIn(BaseModel):
    audio_base64: str = ""
    mime_type: str = "audio/webm"


class ScanIn(BaseModel):
    force: bool = True


class CallIn(BaseModel):
    reason: str = ""


class TTSIn(BaseModel):
    text: str = ""


class ReminderIn(BaseModel):
    text: str = ""
    minutes: int = 0
    at: str = ""


class BriefingIn(BaseModel):
    saat: str = "08:00"
    kapat: bool = False


class NoteIn(BaseModel):
    title: str = ""
    content: str = ""
    tags: str = ""


class SystemControlIn(BaseModel):
    islem: str = ""
    deger: str = ""


class LanguageIn(BaseModel):
    lang: str = ""


_PF_CACHE: dict = {"at": 0.0, "data": None}
_WX_CACHE: dict = {}
_RESTARTING = False


def _schedule_restart() -> None:
    """run.py'yi kapatip birkac saniye sonra yeni bir surec baslatir."""
    base = Path(__file__).resolve().parent.parent
    python = Path(sys.executable)
    pythonw = python.with_name("pythonw.exe")
    launcher = pythonw if pythonw.is_file() else python
    code = (
        "import subprocess, time\n"
        "time.sleep(5)\n"
        f"subprocess.Popen([{str(launcher)!r}, {str(base / 'run.py')!r}], "
        f"cwd={str(base)!r}, creationflags=0x00000008 | 0x08000000, "
        "close_fds=True)\n"
    )
    flags = getattr(subprocess, "DETACHED_PROCESS", 0x00000008) | getattr(
        subprocess, "CREATE_NO_WINDOW", 0x08000000
    )
    subprocess.Popen([str(python), "-c", code], cwd=str(base),
                     creationflags=flags, close_fds=True)


def _file_refs(files: list[str]) -> list[dict]:
    """Mutlak dosya yollari -> guvenli indirme linkleri (data/ icinde olmali)."""
    refs = []
    data_root = settings.data_dir.resolve()
    for path in files or []:
        try:
            rel = Path(path).resolve().relative_to(data_root).as_posix()
        except (OSError, ValueError):
            continue
        refs.append({"name": Path(path).name, "url": f"/api/files?rel={rel}"})
    return refs


def _pending_view(pending: dict | None) -> dict | None:
    if not pending:
        return None
    return {
        "type": pending.get("type"),
        "options": [
            {"id": str(o.get("id")), "label": str(o.get("label", "?"))}
            for o in (pending.get("options") or [])
        ],
    }


@app.post("/api/chat")
async def api_chat(body: ChatIn):
    text = (body.message or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Mesaj bos olmamali.")
    result = await asyncio.to_thread(process_text, DESKTOP_KEY, text)
    return {"reply": result.get("reply", ""),
            "files": _file_refs(result.get("files", [])),
            "pending": _pending_view(result.get("pending"))}


@app.post("/api/chat/resolve")
async def api_chat_resolve(body: ChatResolveIn):
    kind = body.kind.strip().lower()
    value = body.value.strip()
    if kind == "confirm" and value in ("yes", "no"):
        result = await asyncio.to_thread(resolve_confirmation, DESKTOP_KEY, value == "yes")
    elif kind == "choice" and value:
        result = await asyncio.to_thread(resolve_choice, DESKTOP_KEY, value)
    else:
        raise HTTPException(status_code=400, detail="kind 'confirm'/'choice', value 'yes'/'no'/id olmali.")
    return {"reply": result.get("reply", ""),
            "files": _file_refs(result.get("files", [])),
            "pending": None}


@app.post("/api/voice_command")
async def api_voice_command(body: VoiceIn):
    try:
        audio = base64.b64decode(body.audio_base64 or "", validate=True)
    except Exception:  # noqa: BLE001
        raise HTTPException(status_code=400, detail="Ses verisi cozulemedi (base64).")
    result = await asyncio.to_thread(transcribe_and_answer, DESKTOP_KEY, audio,
                                     body.mime_type or "audio/webm")
    if result.get("error"):
        raise HTTPException(status_code=502, detail=result["error"])
    return {"transcript": result.get("transcript", ""),
            "reply": result.get("reply", ""),
            "files": _file_refs(result.get("files", [])),
            "pending": _pending_view(result.get("pending"))}


@app.get("/api/files")
async def api_files(rel: str = ""):
    data_root = settings.data_dir.resolve()
    try:
        target = (data_root / rel).resolve()
    except (OSError, ValueError):
        raise HTTPException(status_code=400, detail="Gecersiz dosya yolu.")
    try:
        target.relative_to(data_root)
    except ValueError:
        raise HTTPException(status_code=403, detail="Erisim engellendi.")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Dosya bulunamadi.")
    return FileResponse(target, filename=target.name)


@app.post("/api/scan-shortcuts")
async def api_scan_shortcuts(body: ScanIn):
    from tools.shortcut_scanner import scan_shortcuts

    result = await asyncio.to_thread(scan_shortcuts, body.force)
    if result.get("error"):
        raise HTTPException(status_code=500, detail=result["error"])
    return result


def _b64_audio(audio: bytes) -> str:
    return base64.b64encode(audio).decode("ascii") if audio else ""


@app.get("/call/{token}")
async def call_page(token: str):
    """Mobil arama sayfasi (tek kullanimlik token ile)."""
    if phone_call.peek_token(token) is None:
        return HTMLResponse(
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            "<body style='background:#050b14;color:#9fd8ef;font-family:monospace;"
            "display:flex;height:100vh;align-items:center;justify-content:center;"
            "text-align:center;padding:24px'>"
            "<div><h2>Baglanti gecersiz</h2>"
            "<p>Bu arama linki kullanilmis veya suresi dolmus.<br>"
            "Telegram'dan yeni bir arama linki isteyin.</p></div></body>",
            status_code=404,
        )
    if not CALL_FILE.is_file():
        raise HTTPException(status_code=500, detail="Arama arayuzu bulunamadi.")
    return FileResponse(CALL_FILE)


@app.websocket("/ws/call/{token}")
async def call_ws(websocket: WebSocket, token: str) -> None:
    """Telefon ile JARVIS arasinda gercek zamanli ses/metin koprusu."""
    info = phone_call.validate_token(token, consume=True)
    await websocket.accept()
    if info is None:
        await websocket.send_json({"type": "error",
                                   "message": "Baglanti gecersiz veya kullanilmis."})
        await websocket.close()
        return
    key = session_key("phone", token[:24])
    reason = (info.get("reason") or
              "Beni aradiniz efendim, size nasil yardimci olabilirim?")
    try:
        opening_audio = await greeting_audio(reason)
        await websocket.send_json({"type": "greeting", "text": reason,
                                   "audio": _b64_audio(opening_audio)})
        while True:
            message = await websocket.receive_json()
            kind = message.get("type")
            if kind == "ping":
                await websocket.send_json({"type": "pong"})
                continue
            if kind == "text":
                text = (message.get("text") or "").strip()
                if not text:
                    continue
                result = await asyncio.to_thread(process_text, key, text)
                reply = result.get("reply") or "Bos cevap geldi efendim."
                audio = await synthesize(reply)
                await websocket.send_json({"type": "reply", "text": reply,
                                           "audio": _b64_audio(audio)})
                continue
            if kind == "audio":
                try:
                    audio_in = base64.b64decode(message.get("data") or "", validate=True)
                except Exception:  # noqa: BLE001
                    await websocket.send_json({"type": "error",
                                               "message": "Ses verisi cozulemedi."})
                    continue
                result = await asyncio.to_thread(
                    transcribe_and_answer, key, audio_in,
                    message.get("mime") or "audio/webm")
                reply = (result.get("reply") or result.get("error")
                         or "Sizi anlayamadim efendim.")
                audio = await synthesize(reply)
                await websocket.send_json({
                    "type": "reply", "text": reply,
                    "transcript": result.get("transcript", ""),
                    "audio": _b64_audio(audio),
                })
    except WebSocketDisconnect:
        log.info("Telefon aramasi kapandi.")
    except Exception as exc:  # noqa: BLE001
        log.exception("Telefon aramasi hatasi: %s", exc)
        try:
            await websocket.send_json({"type": "error",
                                       "message": "Arama sirasinda hata olustu."})
        except Exception:  # noqa: BLE001
            pass
    finally:
        try:
            await websocket.close()
        except Exception:  # noqa: BLE001
            pass


@app.post("/api/call")
async def api_call(body: CallIn):
    """Arama linki uretir ve Telegram'a gonderir."""
    info = await asyncio.to_thread(phone_call.initiate_call, body.reason)
    return {"ok": True, **info,
            "tunnel_configured": bool(settings.public_base_url)}


@app.post("/api/tts")
async def api_tts(body: TTSIn):
    """Metni JARVIS sesiyle MP3 olarak dondurur (dashboard 'sesli oku')."""
    text = (body.text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Metin bos olmamali.")
    audio = await synthesize(text)
    if not audio:
        raise HTTPException(
            status_code=503,
            detail="Ses sentezi kullanilamiyor (piper-tts kurulu mu / model hazir mi?).",
        )
    return Response(audio, media_type="audio/mpeg",
                    headers={"Cache-Control": "no-store"})


@app.get("/api/system")
async def api_system():
    """HUD icin hafif sistem telemetrisi."""
    return await asyncio.to_thread(quick_status)


@app.get("/api/portfolio")
async def api_portfolio():
    """Portfoy + anlik fiyatlar (60 sn onbellek)."""
    now = time.time()
    if _PF_CACHE["data"] and now - float(_PF_CACHE["at"]) < 60:
        return _PF_CACHE["data"]
    data = await asyncio.to_thread(portfoy_durumu)
    _PF_CACHE.update({"at": now, "data": data})
    return data


@app.get("/api/memory")
async def api_memory(limit: int = 12):
    """Son hafiza kayitlari + muzik tercihleri."""
    return {
        "memories": get_recent_memories(limit),
        "music": get_music_preferences(8),
    }


@app.get("/api/reminders")
async def api_reminders():
    listed = hatirlatici_listele()
    return {"reminders": listed.get("reminders", []),
            "briefings": brifing_listesi()}


@app.post("/api/reminders")
async def api_reminder_add(body: ReminderIn):
    result = await asyncio.to_thread(
        hatirlatici_ekle, body.text, body.minutes, body.at)
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("error", "Eklenemedi."))
    return result


@app.delete("/api/reminders/{reminder_id}")
async def api_reminder_delete(reminder_id: int):
    result = await asyncio.to_thread(hatirlatici_sil, reminder_id)
    if not result.get("success"):
        raise HTTPException(status_code=404, detail=result.get("error", "Bulunamadi."))
    return result


@app.post("/api/briefing")
async def api_briefing(body: BriefingIn):
    result = await asyncio.to_thread(brifing_ayarla, body.saat, body.kapat)
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("error", "Ayarlanamadi."))
    return result


@app.get("/api/knowledge")
async def api_knowledge(q: str = "", limit: int = 8):
    result = await asyncio.to_thread(bilgi_ara, q, limit)
    return result


@app.post("/api/knowledge")
async def api_knowledge_add(body: NoteIn):
    result = await asyncio.to_thread(not_ekle, body.title, body.content, body.tags)
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("error", "Kaydedilemedi."))
    return result


@app.delete("/api/knowledge/{note_id}")
async def api_knowledge_delete(note_id: int):
    result = await asyncio.to_thread(not_sil, note_id)
    if not result.get("success"):
        raise HTTPException(status_code=404, detail=result.get("error", "Bulunamadi."))
    return result


@app.get("/api/weather")
async def api_weather(gun: str = "7gun"):
    cache_key = f"{gun}"
    now = time.time()
    cached = _WX_CACHE.get(cache_key)
    if cached and now - cached[0] < 300:
        return cached[1]
    data = await asyncio.to_thread(hava_durumu, "", gun, False)
    if data.get("success"):
        _WX_CACHE[cache_key] = (now, data)
    return data


@app.post("/api/system/control")
async def api_system_control(body: SystemControlIn):
    result = await asyncio.to_thread(sistem_kontrolu, body.islem, body.deger)
    if result.get("file_to_send"):
        result["files"] = _file_refs([result["file_to_send"]])
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("error", "Islem basarisiz."))
    return result


@app.get("/api/plugins")
async def api_plugins():
    from tools import list_tools
    from tools.plugin_loader import PLUGIN_INFO

    plugin_tools = [{"name": entry["name"], "description": entry["description"]}
                    for entry in list_tools() if entry.get("_plugin")]
    return {"files": PLUGIN_INFO, "tools": plugin_tools}


@app.get("/api/language")
async def api_language():
    return {"lang": i18n.current()}


@app.post("/api/language")
async def api_language_set(body: LanguageIn):
    if not i18n.set_language(body.lang):
        raise HTTPException(status_code=400, detail="Gecersiz dil (tr/en).")
    return {"ok": True, "lang": i18n.current()}


async def run_dashboard() -> None:
    """run.py tarafindan cagrilir: sadece localhost dinler.

    log_config=None ZORUNLU: uvicorn'un kendi dictConfig'i core/logger.py ile
    catisip "Unable to configure formatter" hatasiyla servisi dusuruyordu.
    Boylece tek logging kurulumu (bizimki) gecerli olur.
    """
    import uvicorn

    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host=settings.dashboard_host or "127.0.0.1",
            port=settings.dashboard_port,
            log_level="warning",
            log_config=None,
            access_log=False,
        )
    )
    log.info("Dashboard dinliyor: http://%s:%s", settings.dashboard_host or "127.0.0.1",
             settings.dashboard_port)
    await server.serve()
