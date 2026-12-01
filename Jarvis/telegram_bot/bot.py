"""JARVIS Telegram bot — Faz 8: ortak cekirdek (channel_flow) uzerinden calisir.

Telegram kanali session anahtari "telegram:<user_id>"dir; masaustu
uygulamasi "desktop_app:local" kullanir (karismaz).
Buton verisi callback_data'da degil session_state'teki pending_action'da tutulur.
"""
from __future__ import annotations

import asyncio
import io
import logging
import os
import time

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatAction
from telegram.error import Conflict
from telegram.request import HTTPXRequest
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from config import settings
from core import channel_flow as flow
from core import i18n, phone_call
from core.pending_flow import MAX_BUTTONS, parse_callback
from core.session_state import (
    clear_history,
    clear_pending_action,
    get_pending_action,
    set_pending_action,
)
from core.status import mark_message, request_stop, set_bot_running
from telegram_bot.auth import is_authorized, reject_unauthorized

log = logging.getLogger("jarvis.bot")

MAX_MESSAGE_LEN = 4000
PHOTO_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
TIMEOUT_TEXT = "Bu islem zaman asimina ugradi, tekrar dener misin?"


def _key(user_id: int) -> str:
    return flow.session_key(flow.TELEGRAM_CHANNEL, user_id)


async def send_processing_notice(update: Update) -> None:
    if update.effective_message:
        await update.effective_message.reply_text(
            "Isleniyor, birazdan sonucu gonderecegim..."
        )


async def send_long_text(update: Update, text: str) -> None:
    message = update.effective_message
    if message is None:
        return
    for i in range(0, len(text), MAX_MESSAGE_LEN):
        await message.reply_text(text[i : i + MAX_MESSAGE_LEN])


async def send_files(update: Update, files: list[str]) -> None:
    """Tool'larin urettigi dosyalari Telegram'a gonderir."""
    message = update.effective_message
    chat = update.effective_chat
    if message is None or chat is None:
        return
    for path in files:
        if not path or not os.path.isfile(path):
            log.warning("Gonderilecek dosya bulunamadi: %r", path)
            continue
        try:
            ext = os.path.splitext(path)[1].lower()
            if ext in PHOTO_EXTENSIONS:
                with open(path, "rb") as fh:
                    await chat.send_photo(photo=fh, caption=os.path.basename(path))
            else:
                with open(path, "rb") as fh:
                    await chat.send_document(document=fh, filename=os.path.basename(path))
            log.info("Dosya gonderildi: %s", path)
        except Exception as exc:  # noqa: BLE001
            log.exception("Dosya gonderilemedi (%s): %s", path, exc)
            await message.reply_text(f"Dosya bulunmustu ama gonderilemedi: {os.path.basename(path)}")


async def send_files_from_chat(chat, notify, files: list[str]) -> None:
    for path in files:
        if not path or not os.path.isfile(path):
            continue
        try:
            ext = os.path.splitext(path)[1].lower()
            if ext in PHOTO_EXTENSIONS:
                with open(path, "rb") as fh:
                    await chat.send_photo(photo=fh, caption=os.path.basename(path))
            else:
                with open(path, "rb") as fh:
                    await chat.send_document(document=fh, filename=os.path.basename(path))
        except Exception as exc:  # noqa: BLE001
            log.exception("Dosya gonderilemedi (%s): %s", path, exc)
            await notify.reply_text(f"Dosya gonderilemedi: {os.path.basename(path)}")


async def _keep_typing(chat, stop_event: asyncio.Event) -> None:
    """Gemini cevaplarken typing gostergesini canli tutar."""
    try:
        while not stop_event.is_set():
            try:
                await chat.send_action(ChatAction.TYPING)
            except Exception:  # noqa: BLE001 — gosterge basarisizligi onemsiz
                pass
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=4.0)
            except asyncio.TimeoutError:
                pass
    except asyncio.CancelledError:
        pass


_TOOL_LABELS = {
    "web_fetch": "Sayfa okunuyor",
    "ekran_analizi": "Ekran analiz ediliyor",
    "read_screen": "Ekran okunuyor",
    "vision_click": "Gorsel ogeler inceleniyor",
    "ekran_dogrula": "Sonuc dogrulaniyor",
    "open_application": "Uygulama aciliyor",
    "find_file": "Dosya araniyor",
    "klasor_duzenle": "Dosyalar duzenleniyor",
    "pdf_birlestir": "PDF'ler birlestiriliyor",
    "resim_donustur": "Resimler donusturuluyor",
    "pencere_yonet": "Pencereler duzenleniyor",
    "ag_araci": "Ag testi yapiliyor",
    "surec_yonet": "Surecler yonetiliyor",
    "web_search": "Internette araniyor",
    "browser_search": "Tarayici yonlendiriliyor",
    "whatsapp_send": "Mesaj gonderiliyor",
    "portfoy_durumu": "Portfoy kontrol ediliyor",
    "hava_durumu": "Hava durumu aliniyor",
    "sistem_sagligi": "Sistem kontrol ediliyor",
    "create_document": "Belge olusturuluyor",
    "take_screenshot": "Ekran goruntusu aliniyor",
    "bilgi_ara": "Bilgi tabani araniyor",
    "not_ekle": "Not kaydediliyor",
    "hatirlatici_ekle": "Hatirlatici kuruluyor",
    "hisse_ekle": "Hisse ekleniyor",
    "beni_ara": "Arama linki hazirlaniyor",
    "klavye_fare": "Klavye/fare kontrol ediliyor",
    "rutin": "Rutin calistiriliyor",
    "kur": "Kur bilgisi aliniyor",
    "haberler": "Haberler aliniyor",
    "birim_cevir": "Birim cevriliyor",
    "zamanlayici": "Zamanlayici ayarlaniyor",
    "winget_yonet": "winget islemi yapiliyor",
    "bolge_oku": "Ekran bolgesi okunuyor",
    "pano_donustur": "Pano donusturuluyor",
    "dosya_hijyeni": "Dosya hijyeni calisiyor",
    "tarayici": "Tarayici yonetiliyor",
    "arayuz": "Arayuz kontrol ediliyor",
    "belge_ozetle": "Belge ozetleniyor",
    "tetikleyici": "Tetikleyici ayarlaniyor",
    "video_ozetle": "Video ozetleniyor",
}


class _ProgressReporter:
    """Uzun gorevlerde Telegram mesajini canli gunceller (edit_message_text).

    `report()` worker thread'den cagrilir; asyncio kuyruguna thread-safe sekilde
    birakir. Ilk 2 saniye icinde is biterse hic mesaj gonderilmez (spam yok).
    """

    def __init__(self, base_message, loop) -> None:
        self._base = base_message
        self._loop = loop
        self._live = None
        self._closed = False
        self._queue: asyncio.Queue = asyncio.Queue()
        self._last_edit = 0.0
        self._task = asyncio.create_task(self._run())

    async def _run(self) -> None:
        try:
            await asyncio.sleep(2.0)
        except asyncio.CancelledError:
            return
        if self._closed:
            return
        try:
            self._live = await self._base.reply_text("⏳ İşleniyor...")
        except Exception:  # noqa: BLE001
            self._live = None
            return
        try:
            while True:
                text = await self._queue.get()
                if text is None:
                    break
                # Kuyrugun son halini al (hizli ardisik guncellemeleri birlestir).
                while not self._queue.empty():
                    nxt = self._queue.get_nowait()
                    if nxt is None:
                        return
                    text = nxt
                wait = 0.9 - (time.monotonic() - self._last_edit)
                if wait > 0:
                    await asyncio.sleep(wait)
                self._last_edit = time.monotonic()
                try:
                    await self._live.edit_text(text)
                except Exception:  # noqa: BLE001 — ayni metin/rate limit
                    pass
        except asyncio.CancelledError:
            pass

    def report(self, payload) -> None:
        if self._closed:
            return
        try:
            self._loop.call_soon_threadsafe(self._queue.put_nowait,
                                            self._format(payload))
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def _format(payload) -> str:
        if not isinstance(payload, dict):
            return "⏳ İşleniyor..."
        if payload.get("type") == "tool":
            tool = str(payload.get("tool") or "")
            label = _TOOL_LABELS.get(tool, tool or "işlem")
            step = payload.get("step") or "?"
            return f"⏳ Adım {step}: {label}..."
        step = payload.get("step")
        return f"⏳ Düşünüyor... (adım {step})" if step else "⏳ İşleniyor..."

    async def close(self) -> None:
        self._closed = True
        try:
            self._queue.put_nowait(None)
        except Exception:  # noqa: BLE001
            pass
        task = self._task
        if task is not None and not task.done():
            try:
                await asyncio.wait_for(task, timeout=0.8)
            except Exception:  # noqa: BLE001
                task.cancel()
        if self._live is not None:
            try:
                await self._live.delete()
            except Exception:  # noqa: BLE001
                pass


def _confirmation_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("Evet", callback_data="confirm:yes"),
          InlineKeyboardButton("Hayir", callback_data="confirm:no")]]
    )


def _choice_keyboard(options: list[dict]) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(str(opt.get("label", "?"))[:60], callback_data=f"choice:{opt.get('id')}")]
        for opt in (options or [])[:MAX_BUTTONS]
    ]
    return InlineKeyboardMarkup(rows)


async def _remove_markup(context: ContextTypes.DEFAULT_TYPE, key: str, message=None) -> None:
    """Butonlari kaldir (cift tiklamayi onler)."""
    try:
        if message is not None:
            await message.edit_reply_markup(reply_markup=None)
            return
        pending = get_pending_action(key)
        if pending and pending.get("chat_id") and pending.get("message_id"):
            await context.bot.edit_message_reply_markup(
                chat_id=pending["chat_id"], message_id=pending["message_id"], reply_markup=None
            )
    except Exception:  # noqa: BLE001 — mesaj silinmisse onemsiz
        pass


async def _deliver_resolution(chat, notify, result: dict) -> None:
    """Cozum sonucunu gonder: once dosyalar, sonra metin."""
    if result.get("files"):
        await send_files_from_chat(chat, notify, result["files"])
    await notify.reply_text((result.get("reply") or "")[:MAX_MESSAGE_LEN])


# --- Komutlar ---

async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update.effective_user.id if update.effective_user else None):
        await reject_unauthorized(update)
        return
    await update.effective_message.reply_text(
        "Merhaba! Ben JARVIS.\n"
        "Su an Faz 8 modundayim: uygulamalarini ismen bulup acabilir, medyayi kontrol edebilirim.\n"
        "Komutlar: /help /ping /reset /kapat"
    )


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update.effective_user.id if update.effective_user else None):
        await reject_unauthorized(update)
        return
    await update.effective_message.reply_text(
        "JARVIS Faz 8 yardim:\n"
        "/start - selamlama\n"
        "/help - bu mesaj\n"
        "/ping - botun yasadigini dogrular\n"
        "/reset - konusma gecmisini temizler\n"
        "/ara - telefonuna JARVIS arama linki gonderir\n"
        "/dil tr|en - asistan dilini degistirir\n"
        "/kapat - JARVIS'i duzgunce kapatir\n\n"
        "Ornekler: 'Notepad ac', 'Steam ac', 'sesi 20 yap', 'muzigi duraklat'.\n"
        "Sesli mesaj, foto, PDF ve Word belgesi de gonderebilirsin."
    )


async def ping_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update.effective_user.id if update.effective_user else None):
        await reject_unauthorized(update)
        return
    await update.effective_message.reply_text("Pong! JARVIS aktif.")


async def dil_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Asistan dilini degistirir: /dil tr veya /dil en."""
    if not is_authorized(update.effective_user.id if update.effective_user else None):
        await reject_unauthorized(update)
        return
    args = (context.args or [])
    if not args:
        await update.effective_message.reply_text(
            i18n.t("language_current") + "\n/dil tr | /dil en"
        )
        return
    if i18n.set_language(args[0]):
        await update.effective_message.reply_text(i18n.t("language_changed"))
    else:
        await update.effective_message.reply_text(i18n.t("language_invalid"))


async def reset_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update.effective_user.id if update.effective_user else None):
        await reject_unauthorized(update)
        return
    key = _key(update.effective_user.id)
    clear_history(key)
    clear_pending_action(key)
    log.info("Gecmis+pending temizlendi: %s", key)
    await update.effective_message.reply_text(
        "Konusma gecmisini temizledim, sifirdan basliyoruz."
    )


async def kapat_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update.effective_user.id if update.effective_user else None):
        await reject_unauthorized(update)
        return
    log.info("Kapatma istendi: user_id=%s", update.effective_user.id)
    await update.effective_message.reply_text("Kapatiliyor, gorusuruz!")
    request_stop()


async def ara_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Telefon aramasi linki uretir ve Telegram'a gonderir."""
    if not is_authorized(update.effective_user.id if update.effective_user else None):
        await reject_unauthorized(update)
        return
    args = " ".join(context.args or []).strip()
    reason = args or "Beni aradiniz efendim, size nasil yardimci olabilirim?"
    info = await asyncio.to_thread(phone_call.create_call, reason)
    text = phone_call.build_call_message(info["reason"], info["url"], info["ttl"])
    if not settings.public_base_url:
        text += ("\nNot: Telefonun erisebilmesi icin .env'de PUBLIC_TUNNEL_URL "
                 "(Cloudflare Tunnel) ayarlanmali.")
    log.info("Arama linki olusturuldu (/ara).")
    await update.effective_message.reply_text(text)


# --- Callback handler ---

async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if query is None or update.effective_user is None:
        return
    if not is_authorized(update.effective_user.id):
        await reject_unauthorized(update)
        try:
            await query.answer()
        except Exception:  # noqa: BLE001
            pass
        return
    key = _key(update.effective_user.id)
    kind, value = parse_callback(query.data or "")
    try:
        await query.answer()
    except Exception:  # noqa: BLE001
        pass

    if kind is None:
        await query.message.reply_text("Bilinmeyen buton.")
        return
    if get_pending_action(key) is None:
        from core.logger import log_decision

        log_decision(update.effective_user.id, "ZAMANASIMI", f"callback={query.data}")
        try:
            await query.edit_message_reply_markup(reply_markup=None)
        except Exception:  # noqa: BLE001
            pass
        await query.message.reply_text(TIMEOUT_TEXT)
        return

    if kind == "confirm":
        await _remove_markup(context, key, message=query.message)
        result = flow.resolve_confirmation(key, value == "yes")
    else:
        await _remove_markup(context, key, message=query.message)
        result = flow.resolve_choice(key, value)
    await _deliver_resolution(update.effective_chat, query.message, result)


# --- Sohbet (ortak cekirdek) ---

async def chat_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update.effective_user.id if update.effective_user else None):
        await reject_unauthorized(update)
        return
    if update.effective_message is None:
        return
    key = _key(update.effective_user.id)
    text = update.effective_message.text or ""
    mark_message()

    had_pending = get_pending_action(key) is not None
    if had_pending:
        # Butonlu sorunun butonlarini temizle (yazi ile cevap verildiyse).
        await _remove_markup(context, key)

    stop_event = asyncio.Event()
    typing_task = asyncio.create_task(_keep_typing(update.effective_chat, stop_event))
    reporter = _ProgressReporter(update.effective_message,
                                 asyncio.get_running_loop())
    try:
        result = await asyncio.to_thread(flow.process_text, key, text,
                                         reporter.report)
    finally:
        stop_event.set()
        typing_task.cancel()
        await reporter.close()

    new_pending = result.get("pending")
    if new_pending:
        if new_pending.get("type") == "confirmation":
            markup = _confirmation_keyboard()
        else:
            markup = _choice_keyboard(new_pending.get("options", []))
        sent = await update.effective_message.reply_text(
            result["reply"][:MAX_MESSAGE_LEN], reply_markup=markup)
        new_pending["chat_id"] = sent.chat_id
        new_pending["message_id"] = sent.message_id
        from core.session_state import set_pending_action

        set_pending_action(key, new_pending)
        return

    await send_files(update, result.get("files", []))
    await send_long_text(update, result["reply"])


async def _send_tts_reply(update: Update, text: str) -> None:
    """Yaniti JARVIS sesiyle MP3 olarak Telegram'a gonderir."""
    if not text:
        return
    try:
        from core.voice_engine import synthesize

        audio = await synthesize(text)
        if audio and update.effective_chat:
            await update.effective_chat.send_audio(
                audio=io.BytesIO(audio), filename="jarvis_reply.mp3",
                title="JARVIS", caption="JARVIS",
            )
    except Exception as exc:  # noqa: BLE001
        log.warning("Sesli yanit gonderilemedi: %s", exc)


async def _deliver_media_result(update: Update, key: str, result: dict,
                                send_voice: bool = False) -> None:
    message = update.effective_message
    if message is None:
        return
    pending = result.get("pending")
    if pending:
        if pending.get("type") == "confirmation":
            markup = _confirmation_keyboard()
        else:
            markup = _choice_keyboard(pending.get("options", []))
        sent = await message.reply_text(
            (result.get("reply") or "")[:MAX_MESSAGE_LEN], reply_markup=markup
        )
        pending["chat_id"] = sent.chat_id
        pending["message_id"] = sent.message_id
        set_pending_action(key, pending)
        return
    await send_files(update, result.get("files", []))
    reply = result.get("reply") or result.get("error") or "Islem tamamlanamadi."
    await send_long_text(update, reply)
    if send_voice:
        await _send_tts_reply(update, reply)


async def voice_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Telegram sesli mesaj / ses dosyasi: transkript + yanit (+ sesli yanit)."""
    if not is_authorized(update.effective_user.id if update.effective_user else None):
        await reject_unauthorized(update)
        return
    message = update.effective_message
    if message is None:
        return
    media = message.voice or message.audio
    if media is None:
        return
    if media.file_size and media.file_size > 8 * 1024 * 1024:
        await message.reply_text("Ses dosyasi cok buyuk (en fazla 8 MB).")
        return
    key = _key(update.effective_user.id)
    try:
        telegram_file = await media.get_file()
        data = bytes(await telegram_file.download_as_bytearray())
    except Exception as exc:  # noqa: BLE001
        await message.reply_text(f"Ses dosyasi indirilemedi: {exc}")
        return
    mime = getattr(media, "mime_type", None) or (
        "audio/ogg" if message.voice else "audio/mpeg")
    try:
        await message.chat.send_action(ChatAction.TYPING)
    except Exception:  # noqa: BLE001
        pass
    result = await asyncio.to_thread(flow.transcribe_and_answer, key, data, mime)
    transcript = result.get("transcript")
    if transcript:
        await message.reply_text(f"🗣 {transcript}")
    await _deliver_media_result(update, key, result, send_voice=True)


async def photo_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Foto analizi (Gemini multimodal)."""
    if not is_authorized(update.effective_user.id if update.effective_user else None):
        await reject_unauthorized(update)
        return
    message = update.effective_message
    if message is None or not message.photo:
        return
    key = _key(update.effective_user.id)
    try:
        telegram_file = await message.photo[-1].get_file()
        data = bytes(await telegram_file.download_as_bytearray())
    except Exception as exc:  # noqa: BLE001
        await message.reply_text(f"Fotograf indirilemedi: {exc}")
        return
    caption = (message.caption or "").strip()
    result = await asyncio.to_thread(
        flow.process_media, key, data, "image/jpeg", caption, "photo.jpg")
    await _deliver_media_result(update, key, result)


async def document_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """PDF / Word / metin belgesi analizi."""
    if not is_authorized(update.effective_user.id if update.effective_user else None):
        await reject_unauthorized(update)
        return
    message = update.effective_message
    document = message.document if message else None
    if message is None or document is None:
        return
    if document.file_size and document.file_size > 15 * 1024 * 1024:
        await message.reply_text("Belge cok buyuk (en fazla 15 MB).")
        return
    key = _key(update.effective_user.id)
    try:
        telegram_file = await document.get_file()
        data = bytes(await telegram_file.download_as_bytearray())
    except Exception as exc:  # noqa: BLE001
        await message.reply_text(f"Belge indirilemedi: {exc}")
        return
    mime = document.mime_type or "application/octet-stream"
    filename = document.file_name or "belge"
    caption = (message.caption or "").strip()
    result = await asyncio.to_thread(
        flow.process_media, key, data, mime, caption, filename)
    await _deliver_media_result(update, key, result)


async def non_text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update.effective_user.id if update.effective_user else None):
        await reject_unauthorized(update)
        return
    await update.effective_message.reply_text(
        "Bu tur desteklenmiyor. Sesli mesaj, foto, PDF veya Word belgesi gonderebilirsin."
    )


def build_application() -> Application:
    if not settings.telegram_bot_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN bulunamadi. .env dosyasini olusturun.")
    # Ag/VPN kaynakli kisa timeout'lar botun sessizce cevap vermemesine yol
    # aciyordu; daha uzun baglanti/okuma suresi ve ayri updates istegi kullaniyoruz.
    api_request = HTTPXRequest(connect_timeout=20.0, read_timeout=30.0)
    updates_request = HTTPXRequest(connect_timeout=20.0, read_timeout=40.0)
    app = (
        Application.builder()
        .token(settings.telegram_bot_token)
        .request(api_request)
        .get_updates_request(updates_request)
        .build()
    )
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("ping", ping_cmd))
    app.add_handler(CommandHandler("reset", reset_cmd))
    app.add_handler(CommandHandler("ara", ara_cmd))
    app.add_handler(CommandHandler("dil", dil_cmd))
    app.add_handler(CommandHandler("kapat", kapat_cmd))
    app.add_handler(CallbackQueryHandler(callback_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, chat_handler))
    app.add_handler(MessageHandler(filters.VOICE & ~filters.COMMAND, voice_handler))
    app.add_handler(MessageHandler(filters.AUDIO & ~filters.COMMAND, voice_handler))
    app.add_handler(MessageHandler(filters.PHOTO & ~filters.COMMAND, photo_handler))
    app.add_handler(MessageHandler(filters.Document.ALL & ~filters.COMMAND, document_handler))
    app.add_handler(
        MessageHandler(
            (filters.VIDEO | filters.ATTACHMENT) & ~filters.COMMAND
            & ~filters.VOICE & ~filters.AUDIO & ~filters.PHOTO & ~filters.Document.ALL,
            non_text_handler,
        )
    )
    return app


async def run_polling() -> None:
    """Polling dongusu. Conflict olursa (baska ornek calisiyorsa) sessizce cekilir.

    Normal donus / Conflict durumunda exception firlatilmaz; boylece run.py'deki
    crash-recovery bu ornegi yeniden baslatmaya calismaz (dashboard yasamaya
    devam eder, diger ornek Telegram'i tasir).
    """
    app = build_application()
    log.info("JARVIS Telegram botu baslatiliyor (polling)...")
    await app.initialize()
    await app.start()
    try:
        try:
            await app.updater.start_polling(drop_pending_updates=True)
        except Conflict:
            log.error(
                "JARVIS zaten baska bir yerde calisiyor, bu ornek Telegram "
                "baglantisi kurmayacak. (Conflict: ayni token ile baska bir "
                "bot polling yapiyor.)"
            )
            return
        set_bot_running(True)
        log.info("Bot calisiyor. Durdurmak icin Ctrl+C.")
        import asyncio as _asyncio

        stop = _asyncio.Event()
        try:
            await stop.wait()
        except (_asyncio.CancelledError, KeyboardInterrupt):
            pass
    finally:
        set_bot_running(False)
        log.info("Bot kapatiliyor...")
        try:
            await app.updater.stop()
        except Exception:
            pass
        try:
            await app.stop()
        except Exception:
            pass
        try:
            await app.shutdown()
        except Exception:
            pass
