"""Ortak konusma cekirdegi — Telegram, masaustu metin ve ses ayni akisi kullanir.

Her kanal kendi session anahtariyla calisir ("telegram:<id>", "desktop_app:local"),
boylece gecmis ve bekleyen onaylar kanallar arasi karismaz.

Fonksiyonlar telegram/HTTP bagimsizdir; arayuz katmani (bot.py / server.py)
sadece sonucu gosterir (mesaj gonderme, buton, dosya linki).
"""
from __future__ import annotations

import logging
import os
import re
from html.parser import HTMLParser

from config import settings
from core.fast_path import try_fast_path
from core.gemini_brain import finalize_with_tool_result, run_conversation
from core.logger import log_decision
from core.pending_flow import find_option, is_explicit_answer
from core.session_state import (
    add_message,
    clear_pending_action,
    get_history,
    get_pending_action,
)
from tools import execute_tool

log = logging.getLogger("jarvis.flow")

TELEGRAM_CHANNEL = "telegram"
DESKTOP_CHANNEL = "desktop_app"

TIMEOUT_TEXT = "Bu islem zaman asimina ugradi, tekrar dener misin?"


def session_key(channel: str, user: str | int) -> str:
    return f"{channel}:{user}"


def _uid_from_key(key: str) -> int:
    try:
        tail = str(key).rsplit(":", 1)[1]
        return int(tail) if tail.isdigit() else 0
    except (IndexError, ValueError):
        return 0


_TR_FOLD = str.maketrans({
    "ı": "i", "İ": "i", "ş": "s", "Ş": "s", "ğ": "g", "Ğ": "g",
    "ü": "u", "Ü": "u", "ö": "o", "Ö": "o", "ç": "c", "Ç": "c",
})


def _fold_tr(text: str) -> str:
    """Turkce karakterleri sadelestirip kucuk harfe indirir (komut eslesmesi)."""
    return " ".join((text or "").translate(_TR_FOLD).lower().split())


def process_text(key: str, text: str, progress=None) -> dict:
    """Bir metin komutu uctan uca isler: {reply, files, pending|None}.

    `progress`, uzun tool dongusunde ara adimlari disari bildirmek icin
    opsiyonel bir geri cagridir (Telegram canli ilerleme mesaji kullanir).
    """
    uid = _uid_from_key(key)

    # Bekleyen aksiyon varken acik cevap degilse eski aksiyon iptal olur.
    pending = get_pending_action(key)
    if pending is not None:
        answer = is_explicit_answer(text)
        ptype = pending.get("type")
        if (ptype == "confirmation" and answer in ("yes", "no")) or (
            ptype == "choice" and answer is not None and answer.startswith("choice:")
        ):
            if answer in ("yes", "no"):
                return resolve_confirmation(key, answer == "yes")
            return resolve_choice(key, answer.split(":", 1)[1])
        clear_pending_action(key)
        log_decision(uid, "IPTAL", f"yeni mesaj eski aksiyonu iptal etti: {text[:80]!r}")
        add_message(key, "tool", "Bekleyen soru iptal edildi, kullanici yeni bir sey sordu.")

    # Telefon aramasi: dogal dilde "beni ara" (Telegram / masaustu ortak).
    normalized = _fold_tr(text)
    call_triggers = ("beni ara", "beni arar misin", "beni ararmisin",
                     "beni arayabilir misin", "beni telefonla ara",
                     "telefonla ara", "arama linki", "aramak istiyorum")
    if any(trigger in normalized for trigger in call_triggers):
        try:
            from core.phone_call import build_call_message, create_call

            info = create_call(text)
            reply = build_call_message(info["reason"], info["url"], info["ttl"])
            if not settings.public_base_url:
                reply += ("\nNot: Telefonun erisebilmesi icin .env'de "
                          "PUBLIC_TUNNEL_URL (Cloudflare Tunnel) ayarlanmali.")
            add_message(key, "user", text)
            add_message(key, "assistant", reply)
            log.info("Arama linki istendi [%s].", key)
            return {"reply": reply, "files": [], "pending": None}
        except Exception as exc:  # noqa: BLE001
            log.warning("Arama linki olusturulamadi: %s", exc)

    # Hizli yol: basit/sik komutlari Gemini'ye gitmeden yerel olarak coz.
    fast = try_fast_path(key, text)
    if fast is not None:
        log.info("Fast-path yaniti [%s]: %r", key, text[:80])
        return fast

    history = get_history(key)
    add_message(key, "user", text)
    log.info("Komut [%s]: %r", key, text[:200])
    result = run_conversation(text, history, progress=progress)
    for entry in result.get("transcript", []):
        add_message(key, entry.get("role", "tool"), entry.get("content", ""))
    reply = result.get("reply", "Bos cevap geldi, tekrar dener misin?")
    add_message(key, "assistant", reply)
    return {"reply": reply, "files": result.get("files", []), "pending": result.get("pending")}


def resolve_confirmation(key: str, decision: bool) -> dict:
    """Onay cozumu: {reply, files}. Buton ve yazi cevaplari ortaktir."""
    uid = _uid_from_key(key)
    pending = get_pending_action(key)
    if pending is None or pending.get("type") != "confirmation":
        return {"reply": TIMEOUT_TEXT if pending is None else "Bekleyen bir onay yok.",
                "files": [], "expired": True}
    clear_pending_action(key)
    tool_name = pending.get("tool_name", "?")
    tool_args = pending.get("tool_args", {})
    if not decision:
        log_decision(uid, "RET", f"{tool_name} {tool_args}",
                     tool_name=tool_name, tool_args=tool_args, user_choice="HAYIR")
        add_message(key, "tool", "Kullanici onayi: HAYIR (islem iptal edildi).")
        add_message(key, "assistant", "Iptal edildi.")
        return {"reply": "Iptal edildi.", "files": []}

    log_decision(uid, "ONAY", f"{tool_name} {tool_args}",
                 tool_name=tool_name, tool_args=tool_args, user_choice="EVET")
    add_message(key, "tool", "Kullanici onayi: EVET.")
    result = execute_tool(tool_name, tool_args, confirmed=True)
    files = [result["file_to_send"]] if result.get("file_to_send") else []
    summary = {k: v for k, v in result.items() if k != "file_to_send"}
    add_message(key, "tool", f"Onayli calisma sonucu: {summary}"[:1500])
    event = f"Kullanici islemi onayladi ve '{tool_name}' calisti. Sonuc: {summary}."
    reply = finalize_with_tool_result(get_history(key), event)
    add_message(key, "assistant", reply)
    return {"reply": reply, "files": files}


def resolve_choice(key: str, option_id: str) -> dict:
    """Secim cozumu: {reply, files}."""
    uid = _uid_from_key(key)
    pending = get_pending_action(key)
    if pending is None or pending.get("type") != "choice":
        return {"reply": TIMEOUT_TEXT if pending is None else "Bekleyen bir secim yok.",
                "files": [], "expired": True}
    option = find_option(pending.get("options", []), option_id)
    if option is None:
        return {"reply": "Gecersiz secim, listeden bir secenek sec.",
                "files": [], "expired": False}
    clear_pending_action(key)
    tool_name = pending.get("tool_name", "?")
    label = str(option.get("label", "?"))
    log_decision(uid, "SECIM", f"{tool_name} -> {label}", tool_name=tool_name, user_choice=label)
    add_message(key, "tool", f"Kullanici secimi: {label}.")

    files: list[str] = []
    summary: dict = {}
    if option.get("path") and os.path.isfile(str(option["path"])):
        files = [str(option["path"])]
        summary = {"sent_file": label}
    else:
        choice_param = pending.get("choice_param")
        if choice_param:
            args = dict(pending.get("base_args", {}))
            args[choice_param] = label
            result = execute_tool(tool_name, args)
            if result.get("file_to_send"):
                files = [result["file_to_send"]]
            summary = {k: v for k, v in result.items() if k != "file_to_send"}
        else:
            summary = {"secim": label, "uyari": "secim cozumu tanimsiz"}
    add_message(key, "tool", f"Secim sonucu: {summary}"[:1500])
    event = f"Kullanici '{label}' secenegini secti. Sonuc: {summary}."
    reply = finalize_with_tool_result(get_history(key), event)
    add_message(key, "assistant", reply)
    return {"reply": reply, "files": files}


def transcribe_and_answer(key: str, audio_bytes: bytes, mime_type: str = "audio/webm") -> dict:
    """Ses kaydini metne cevirip normal akisa sokar: {transcript, reply, files}."""
    from core.status import mark_gemini

    try:
        from google import genai  # noqa: F401  (paket kontrolu)
    except ImportError:
        return {"error": "Ses icin google-genai paketi gerekli ('pip install google-genai')."}
    from config import settings as _settings
    if not (_settings.gemini_api_keys or _settings.gemini_api_key):
        return {"error": "GEMINI_API_KEY_1 eksik."}
    if not audio_bytes or len(audio_bytes) > 8 * 1024 * 1024:
        return {"error": "Ses verisi bos veya cok buyuk (en fazla 8 MB)."}
    try:
        from core.gemini_brain import transcribe_with_failover

        transcript = transcribe_with_failover(audio_bytes, mime_type or "audio/webm")
        mark_gemini(True)
        if not transcript:
            return {"error": "Seste anlasilir bir konusma bulunamadi."}
        if len(transcript) < 4:
            # Cok kisa/belirsiz transkript: yanlis islem yapma, tekrar iste.
            # (Orn. "beni ara" gibi yanlis anlasilmis tek kelimelik cikti.)
            return {
                "transcript": transcript,
                "reply": (
                    f"Sizi tam anlayamadim, kulagima '{transcript}' gibi geldi. "
                    "Lutfen komutu biraz daha yavas ve net tekrar soyler misin?"
                ),
                "files": [],
                "pending": None,
            }
        out = process_text(key, transcript)
        out["transcript"] = transcript
        return out
    except Exception as exc:  # noqa: BLE001
        log.exception("Ses isleme hatasi: %s", exc)
        try:
            mark_gemini(False)
        except Exception:  # noqa: BLE001
            pass
        return {"error": "Ses islenemedi, tekrar dener misin? (Detay terminalde.)"}


MEDIA_MAX_BYTES = 15 * 1024 * 1024
_IMAGE_MIMES = {"image/jpeg", "image/png", "image/webp", "image/gif", "image/bmp"}


class _HTMLTextExtractor(HTMLParser):
    """HTML'den script/style disindaki gorunen metni cikarir (token tasarrufu)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag.lower() in ("script", "style", "noscript"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag.lower() in ("script", "style", "noscript") and self._skip > 0:
            self._skip -= 1

    def handle_data(self, data):
        if self._skip == 0 and data.strip():
            self._parts.append(data.strip())

    def text(self) -> str:
        return re.sub(r"\s+", " ", " ".join(self._parts)).strip()


def _html_to_text(html: str) -> str:
    parser = _HTMLTextExtractor()
    try:
        parser.feed(html)
        return parser.text()
    except Exception:  # noqa: BLE001
        return re.sub(r"<[^>]+>", " ", html)


def _extract_docx_text(data: bytes) -> str:
    import io

    from docx import Document

    document = Document(io.BytesIO(data))
    parts = [paragraph.text for paragraph in document.paragraphs if paragraph.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n".join(parts)


def process_media(key: str, data: bytes, mime_type: str, caption: str = "",
                  filename: str = "") -> dict:
    """Telegram/ses dosyasi, foto veya PDF/Word belgesini analiz eder."""
    if not data:
        return {"error": "Dosya bos geldi."}
    if len(data) > MEDIA_MAX_BYTES:
        return {"error": "Dosya cok buyuk (en fazla 15 MB)."}

    from core.gemini_brain import analyze_media, analyze_text_document

    lower_name = (filename or "").lower()
    extension = os.path.splitext(lower_name)[1]
    mime = (mime_type or "").lower()
    prompt = (caption or "").strip() or (
        "Analyze this content in detail and summarize the key points."
    )

    try:
        if extension == ".docx" or "wordprocessingml" in mime:
            text = _extract_docx_text(data)
            if not text.strip():
                return {"error": "Word belgesinde okunabilir metin bulunamadi."}
            reply = analyze_text_document(text, prompt)
        elif extension == ".pdf" or mime == "application/pdf":
            reply = analyze_media(data, "application/pdf", prompt)
        elif mime in _IMAGE_MIMES or extension in {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}:
            if mime not in _IMAGE_MIMES:
                mime = "image/jpeg"
            reply = analyze_media(data, mime, prompt)
        else:
            text_extensions = {".txt", ".md", ".markdown", ".csv", ".json",
                               ".py", ".log", ".ini", ".yaml", ".yml"}
            html_extensions = {".html", ".htm"}
            if (extension not in text_extensions | html_extensions
                    and not mime.startswith("text/")):
                return {"error": ("Bu dosya turu desteklenmiyor. Foto, PDF, Word "
                                  "veya metin dosyasi gonder.")}
            try:
                text = data.decode("utf-8", errors="replace")
            except Exception:  # noqa: BLE001
                return {"error": "Metin dosyasi okunamadi."}
            if extension in html_extensions or "html" in mime:
                text = _html_to_text(text)[:60000]
            reply = analyze_text_document(text, prompt)
    except Exception as exc:  # noqa: BLE001
        log.exception("Medya analizi hatasi: %s", exc)
        from core.gemini_brain import _friendly_error

        return {"error": _friendly_error(exc)}

    if not reply:
        return {"error": "Icerik analiz edilemedi; tekrar dener misin?"}
    label = filename or "ek"
    add_message(key, "user", f"[dosya: {label}] {caption}".strip())
    add_message(key, "assistant", reply)
    return {"reply": reply, "files": [], "pending": None}
