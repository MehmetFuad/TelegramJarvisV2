"""video_tool — YouTube / uzun video ozetleyici (video_brain).

Arac: video_ozetle(url, soru="", dil="tr", max_dakika=0)
  1. YouTube video kimligini ayiklar.
  2. Altyaziyi/transkripti arka planda ceker (youtube-transcript-api).
  3. Zaman damgali metin bloklari olusturur ([MM:SS] ...).
  4. Gemini ile 10 maddelik ozet veya soruya timestampli cevap uretir.

Ornekler:
  "bu videoyu ozetle: https://youtu.be/..."
  "bu videoda X konusundan hangi dakikada bahsediyor?"
"""
from __future__ import annotations

import logging
import re

import requests

from config import settings

log = logging.getLogger("jarvis.video")

MAX_TRANSCRIPT_CHARS = 120000
MAX_SEGMENTS = 20000
_LANG_NAMES = {
    "tr": "Turkce", "en": "English", "de": "German", "fr": "French",
    "es": "Spanish", "ar": "Arabic", "ru": "Russian", "it": "Italian",
}

VIDEO_OZETLE_SCHEMA = {
    "name": "video_ozetle",
    "description": (
        "Bir YouTube videosunun altyazisini/transkriptini cekip zaman damgali "
        "ozet veya soruya cevap uretir. Kullanici bir YouTube linki verip "
        "'ozetle', 'onemli noktalari cikar' veya 'X konusundan hangi dakikada "
        "bahsediyor' derse kullan. soru verilirse ona odaklanir; max_dakika ile "
        "yalnizca ilk N dakika islenir. Ornek: 'bu videoyu ozetle: <link>'."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "YouTube video linki."},
            "soru": {
                "type": "string",
                "description": "Videoyla ilgili ozel soru (opsiyonel; timestampli cevap).",
            },
            "dil": {
                "type": "string",
                "description": "Ozet dili kodu: tr/en/de/fr/es... (varsayilan tr).",
            },
            "max_dakika": {
                "type": "integer",
                "description": "Yalnizca ilk N dakikayi isle (0 = tum video).",
            },
        },
        "required": ["url"],
    },
}

_YT_ID_PATTERNS = (
    re.compile(r"(?:youtube\.com/watch\?(?:.*&)?v=)([A-Za-z0-9_-]{11})"),
    re.compile(r"(?:youtu\.be/)([A-Za-z0-9_-]{11})"),
    re.compile(r"(?:youtube\.com/shorts/)([A-Za-z0-9_-]{11})"),
    re.compile(r"(?:youtube\.com/embed/)([A-Za-z0-9_-]{11})"),
    re.compile(r"(?:music\.youtube\.com/watch\?(?:.*&)?v=)([A-Za-z0-9_-]{11})"),
)


def extract_video_id(url: str) -> str:
    text = (url or "").strip()
    if not text:
        return ""
    for pattern in _YT_ID_PATTERNS:
        match = pattern.search(text)
        if match:
            return match.group(1)
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", text):
        return text
    return ""


def _fmt_ts(seconds: float) -> str:
    total = int(max(0, seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def _fetch_segments(video_id: str) -> tuple[list[dict], dict]:
    from youtube_transcript_api import YouTubeTranscriptApi

    api = YouTubeTranscriptApi()
    fetched = None
    if hasattr(api, "fetch"):
        errors = []
        for kwargs in ({"languages": ["tr", "en"]}, {"languages": ["en"]}, {}):
            try:
                fetched = api.fetch(video_id, **kwargs)
                break
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)
        if fetched is None:
            # Mevcut transkript listesinden ilkini dene.
            listing = api.list(video_id)
            transcript = next(iter(listing), None)
            if transcript is None:
                raise errors[-1] if errors else RuntimeError("Altyazi bulunamadi.")
            fetched = transcript.fetch()
        snippets = getattr(fetched, "snippets", None)
        if snippets is None:
            snippets = list(fetched)
        segments = []
        for snippet in snippets[:MAX_SEGMENTS]:
            text = getattr(snippet, "text", "") or ""
            start = float(getattr(snippet, "start", 0) or 0)
            duration = float(getattr(snippet, "duration", 0) or 0)
            if text.strip():
                segments.append({"text": text.strip().replace("\n", " "),
                                 "start": start, "duration": duration})
        meta = {
            "language": getattr(fetched, "language", "") or "",
            "language_code": getattr(fetched, "language_code", "") or "",
            "generated": bool(getattr(fetched, "is_generated", False)),
        }
        return segments, meta

    # Eski API (0.6.x)
    segments_raw = YouTubeTranscriptApi.get_transcript(
        video_id, languages=["tr", "en"])
    segments = [{"text": (s.get("text") or "").strip(),
                 "start": float(s.get("start") or 0),
                 "duration": float(s.get("duration") or 0)}
                for s in segments_raw if (s.get("text") or "").strip()]
    return segments[:MAX_SEGMENTS], {"language": "", "language_code": "", "generated": False}


def _timestamped(segments: list[dict], max_dakika: int = 0) -> tuple[str, bool]:
    limit = max_dakika * 60 if max_dakika and max_dakika > 0 else None
    blocks: list[str] = []
    current: list[str] = []
    block_start = None
    block_len = 0
    truncated = False
    for segment in segments:
        start = float(segment.get("start") or 0)
        if limit is not None and start > limit:
            truncated = True
            break
        text = (segment.get("text") or "").strip()
        if not text:
            continue
        if block_start is None:
            block_start = start
        current.append(text)
        block_len += len(text)
        if block_len >= 400:
            blocks.append(f"[{_fmt_ts(block_start)}] " + " ".join(current))
            current = []
            block_len = 0
            block_start = None
    if current and block_start is not None:
        blocks.append(f"[{_fmt_ts(block_start)}] " + " ".join(current))
    text = "\n".join(blocks)
    if len(text) > MAX_TRANSCRIPT_CHARS:
        text = text[:MAX_TRANSCRIPT_CHARS]
        truncated = True
    return text, truncated


def _video_info(video_id: str) -> tuple[str, str]:
    try:
        resp = requests.get(
            "https://www.youtube.com/oembed",
            params={"url": f"https://www.youtube.com/watch?v={video_id}",
                    "format": "json"},
            headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
        if resp.status_code == 200:
            data = resp.json()
            return str(data.get("title") or ""), str(data.get("author_name") or "")
    except Exception as exc:  # noqa: BLE001
        log.debug("Video bilgisi alinamadi: %s", exc)
    return "", ""


def _gemini(prompt: str) -> str:
    from google.genai import types

    from core.gemini_brain import generate_with_failover

    holder = {}

    def call(client, _index):
        response = client.models.generate_content(
            model=settings.gemini_model,
            contents=[types.Content(role="user",
                                    parts=[types.Part.from_text(text=prompt)])],
            config=types.GenerateContentConfig(temperature=0.2),
        )
        holder["text"] = (getattr(response, "text", None) or "").strip()
        return response

    generate_with_failover(call)
    return holder.get("text", "")


def video_ozetle(url: str, soru: str = "", dil: str = "tr",
                 max_dakika: int = 0) -> dict:
    video_id = extract_video_id(url)
    if not video_id:
        return {"success": False,
                "error": "Gecerli bir YouTube linki/kimligi ver (youtu.be/... veya watch?v=...)."}

    try:
        segments, meta = _fetch_segments(video_id)
    except ImportError:
        return {"success": False,
                "error": "youtube-transcript-api kurulu degil "
                         "('pip install youtube-transcript-api')."}
    except Exception as exc:  # noqa: BLE001
        log.warning("Transkript alinamadi (%s): %s", video_id, exc)
        return {"success": False, "video_id": video_id,
                "error": (f"Video altyazisi alinamadi: {exc}. Video ozel/ "
                          "altyazisiz olabilir; farkli bir video dene.")}

    if not segments:
        return {"success": False, "video_id": video_id,
                "error": "Videoda altyazi/transkript bulunamadi."}

    try:
        max_minutes = max(0, int(max_dakika or 0))
    except (TypeError, ValueError):
        max_minutes = 0
    timestamped, truncated = _timestamped(segments, max_minutes)
    if not timestamped.strip():
        return {"success": False, "video_id": video_id,
                "error": "Transkript metni bos."}

    title, author = _video_info(video_id)
    lang = _LANG_NAMES.get((dil or "tr").strip().lower()[:2], "Turkce")
    question = (soru or "").strip()

    if question:
        prompt = (
            f"Asagida bir YouTube videosunun zaman damgali transkripti var. "
            f"Kullanicinin sorusunu yalnizca transkripte dayanarak yanitla. "
            f"Cevabinda ilgili zaman damgalarini [MM:SS] biciminde ver. "
            f"Yanit dili: {lang}.\n\nVideo: {title or video_id}\n"
            f"Kullanici sorusu: {question}\n\nTranskript:\n{timestamped}"
        )
    else:
        prompt = (
            f"Asagida bir YouTube videosunun zaman damgali transkripti var. "
            f"Bu videonun en onemli noktalarini en fazla 10 maddede, net ve "
            f"ayrintili sekilde ozetle. Her maddeye ilgili zaman damgasini "
            f"[MM:SS] biciminde ekle. Sadece ozeti dondur, giris cumlesi yazma. "
            f"Yanit dili: {lang}.\n\nVideo: {title or video_id}"
            f"{' - ' + author if author else ''}\n\nTranskript:\n{timestamped}"
        )

    summary = ""
    try:
        summary = _gemini(prompt)
    except Exception as exc:  # noqa: BLE001
        log.warning("Video ozeti uretilemedi: %s", exc)

    if not summary:
        fallback = timestamped[:4000]
        return {
            "success": True,
            "video_id": video_id,
            "title": title,
            "author": author,
            "summary": "Ozet olusturulamadi; transkriptin basi asagida:\n" + fallback,
            "fallback": True,
            "segments": len(segments),
            "language": meta.get("language", ""),
            "generated": meta.get("generated", False),
            "message": "Gemini ozeti alinamadi; transkript dondu.",
        }

    return {
        "success": True,
        "video_id": video_id,
        "title": title,
        "author": author,
        "summary": summary,
        "segments": len(segments),
        "language": meta.get("language", ""),
        "language_code": meta.get("language_code", ""),
        "generated": meta.get("generated", False),
        "truncated": truncated or (max_minutes > 0),
        "chars": len(timestamped),
        "message": (f"Video ozetlendi ({len(segments)} altyazi parcasi). "
                    "Ozeti kullaniciya aktar."),
    }
