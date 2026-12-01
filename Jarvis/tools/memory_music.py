"""memory_music — kalici tercih hafizasi + akilli muzik (Tool #19 modulu).

Tablolar `core/db.py` tarafindan `data/jarvis.db` icinde olusturulur:
  user_memory(category, key, value)
  music_preferences(song, artist, platform, play_count)

Tool'lar:
  hafizaya_kaydet(kategori, anahtar, deger)
  hafizadan_getir(sorgu)
  akilli_muzik_cal(istek = "")
"""
from __future__ import annotations

import random
import re
import webbrowser
from urllib.parse import quote_plus

from core.db import execute, query

HAFIZA_KAYDET_SCHEMA = {
    "name": "hafizaya_kaydet",
    "description": (
        "Kullanicinin kalici tercihini/hafizasini kaydeder. Ornekler: sevilen "
        "sarki (kategori='sarki', anahtar=sarki adi, deger=sanatci VEYA video "
        "URL'si), varsayilan muzik platformu (kategori='muzik', anahtar='platform', "
        "deger='spotify' veya 'youtube'), sehir (kategori='genel', "
        "anahtar='sehir'), takip edilen hisse (kategori='hisse', anahtar=sembol). "
        "Sarki icin URL verilirse acarken dogrudan o URL kullanilir. Ayni "
        "kategori+anahtar tekrar kaydedilirse uzerine yazar."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "kategori": {"type": "string", "description": "Orn. 'sarki','muzik','genel','hisse'."},
            "anahtar": {"type": "string", "description": "Kisa anahtar (orn. 'platform', 'sehir', sarki adi)."},
            "deger": {"type": "string", "description": "Kaydedilecek deger (orn. 'spotify', 'Istanbul', sanatci)."},
        },
        "required": ["kategori", "anahtar", "deger"],
    },
}

HAFIZA_GETIR_SCHEMA = {
    "name": "hafizadan_getir",
    "description": (
        "Kalici hafizada arama yapar; tercih gerektiren durumlarda (sehir, "
        "platform, sevilen sarkilar, aliskanliklar) kullan. Bos sorgu son "
        "kayitlari doner."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "sorgu": {"type": "string", "description": "Aranacak kelime (opsiyonel)."},
        },
    },
}

AKILLI_MUZIK_SCHEMA = {
    "name": "akilli_muzik_cal",
    "description": (
        "Kullanici 'muzik ac', 'rastgele muzik', 'sevdigim sarkilardan cal' "
        "dediginde SORMADAN calar: kayitli favori sarkilari ve varsayilan "
        "platformu (Spotify/YouTube) kullanir. Kayitli sarkinin URL'si varsa "
        "arama yapmadan DOGRUDAN o video/sarki acilir. istek bos ise rastgele "
        "favori secer; istek bir sarki adi veya URL ise onu acar."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "istek": {"type": "string", "description": "Opsiyonel sarki/istek metni."},
        },
    },
}

_MUSIC_CATEGORIES = {"sarki", "song", "favori", "favoriler"}

PLATFORM_URLS = {
    "spotify": "https://open.spotify.com/search/{q}",
    "youtube": "https://www.youtube.com/results?search_query={q}",
    "youtube_music": "https://music.youtube.com/search?q={q}",
    "ytmusic": "https://music.youtube.com/search?q={q}",
}

_URL_ONLY = re.compile(r"https?://\S+", re.IGNORECASE)
_TR_FOLD = str.maketrans({
    "ı": "i", "İ": "i", "ş": "s", "Ş": "s", "ğ": "g", "Ğ": "g",
    "ü": "u", "Ü": "u", "ö": "o", "Ö": "o", "ç": "c", "Ç": "c",
})


def _is_url(text: str) -> bool:
    return bool(_URL_ONLY.match((text or "").strip()))


def _extract_url(text: str) -> str:
    match = _URL_ONLY.search(text or "")
    return match.group(0).strip() if match else ""


def _fold(text: str) -> str:
    return (text or "").translate(_TR_FOLD).lower()


def _platform_of_url(url: str, fallback: str) -> str:
    lowered = (url or "").lower()
    if "spotify.com" in lowered:
        return "spotify"
    if "music.youtube.com" in lowered:
        return "youtube_music"
    if "youtube.com" in lowered or "youtu.be" in lowered:
        return "youtube"
    return fallback


def _normalize_category(category: str) -> str:
    return (category or "").strip().lower()


def get_preference(category: str, key: str, default: str = "") -> str:
    rows = query(
        'SELECT value FROM user_memory WHERE lower(category)=? AND lower("key")=? '
        "ORDER BY updated_at DESC LIMIT 1",
        (_normalize_category(category), (key or "").strip().lower()),
    )
    return str(rows[0]["value"]) if rows else default


def get_recent_memories(limit: int = 12) -> list[dict]:
    limit = max(1, min(int(limit or 12), 50))
    return query(
        "SELECT category, key, value, updated_at FROM user_memory "
        "ORDER BY updated_at DESC LIMIT ?",
        (limit,),
    )


def get_music_preferences(limit: int = 20) -> list[dict]:
    limit = max(1, min(int(limit or 20), 100))
    return query(
        "SELECT song, artist, genre, platform, url, play_count FROM music_preferences "
        "ORDER BY play_count DESC, id DESC LIMIT ?",
        (limit,),
    )


def _add_music_preference(song: str, artist: str, platform: str = "",
                          url: str = "") -> None:
    execute(
        "INSERT INTO music_preferences(song, artist, platform, url) VALUES(?,?,?,?) "
        "ON CONFLICT(song, artist) DO UPDATE SET "
        "platform=CASE WHEN excluded.platform<>'' THEN excluded.platform ELSE platform END, "
        "url=CASE WHEN excluded.url<>'' THEN excluded.url ELSE url END",
        (song, artist, platform, url),
    )


def hafizaya_kaydet(kategori: str, anahtar: str, deger: str) -> dict:
    """Kalici tercih kaydeder (upsert). Muzik kategorilerinde favori de ekler."""
    kategori = (kategori or "").strip()
    anahtar = (anahtar or "").strip()
    deger = (deger or "").strip()
    if not kategori or not anahtar or not deger:
        return {"success": False, "error": "Kategori, anahtar ve deger bos olmamali."}
    execute(
        "INSERT INTO user_memory(category, key, value) VALUES(?,?,?) "
        'ON CONFLICT(category, key) DO UPDATE SET value=excluded.value, '
        "updated_at=datetime('now')",
        (kategori.lower(), anahtar, deger),
    )
    music_url = ""
    if _normalize_category(kategori) in _MUSIC_CATEGORIES:
        song, artist, music_url = anahtar, deger, ""
        if _is_url(deger):
            # Ornek: hafizaya_kaydet('sarki', 'Tokyo Drift', 'https://youtu.be/...')
            music_url, artist = deger, ""
        elif _is_url(anahtar) and not _is_url(deger):
            # Ornek: hafizaya_kaydet('sarki', 'https://youtu.be/...', 'Tokyo Drift')
            song, music_url, artist = deger, anahtar, ""
        platform = _platform_of_url(music_url, "") if music_url else ""
        _add_music_preference(song=song, artist=artist, platform=platform,
                              url=music_url)
    message = f"'{anahtar}' kaydedildi."
    if music_url:
        message += " Sarki baglantisi dogrudan acilacak."
    return {"success": True, "category": kategori, "key": anahtar, "value": deger,
            "url": music_url, "message": message}


def hafizadan_getir(sorgu: str = "") -> dict:
    """Hafizada kategori/anahtar/deger uzerinde arama yapar."""
    sorgu = (sorgu or "").strip()
    if sorgu:
        needle = f"%{sorgu}%"
        rows = query(
            "SELECT category, key, value, updated_at FROM user_memory "
            "WHERE category LIKE ? OR \"key\" LIKE ? OR value LIKE ? "
            "ORDER BY updated_at DESC LIMIT 25",
            (needle, needle, needle),
        )
    else:
        rows = get_recent_memories(25)
    return {"success": True, "count": len(rows), "records": rows,
            "message": (f"{len(rows)} kayit bulundu." if rows else "Kayit bulunamadi.")}


def _pick_song(istek: str) -> tuple[str, str, str, str]:
    """(arama_metni, sarki, sanatci, dogrudan_url) secer."""
    istek = (istek or "").strip()
    favorites = get_music_preferences(100)

    direct = _extract_url(istek)
    if direct:
        label = _URL_ONLY.sub("", istek).strip(" :-")
        return direct, label, "", direct

    request_fold = _fold(istek)
    if request_fold:
        # Kayitli bir sarkinin adi/sanatcisi istekte geciyor mu?
        matches = []
        for row in favorites:
            song = _fold(row.get("song", ""))
            artist = _fold(row.get("artist", ""))
            if (song and (song in request_fold or request_fold in song)) or (
                    artist and (artist in request_fold or request_fold in artist)):
                matches.append(row)
        if matches:
            match = next((row for row in matches if row.get("url")), matches[0])
            query_text = " ".join(part for part in
                                  (match.get("song", ""), match.get("artist", "")) if part)
            return (query_text or istek, match.get("song", ""),
                    match.get("artist", ""), match.get("url", ""))

    keywords = ("rastgele", "sevdig", "favori", "muzik", "sarki", "playlist")
    wants_favorite = not request_fold or any(word in request_fold for word in keywords)
    if favorites and wants_favorite:
        row = random.choice(favorites)
        query_text = " ".join(part for part in
                              (row.get("song", ""), row.get("artist", "")) if part)
        return (query_text or "muzik", row.get("song", ""),
                row.get("artist", ""), row.get("url", ""))

    if istek:
        return istek, istek, "", ""
    if favorites:
        row = favorites[0]
        query_text = " ".join(part for part in
                              (row.get("song", ""), row.get("artist", "")) if part)
        return (query_text or "muzik", row.get("song", ""),
                row.get("artist", ""), row.get("url", ""))
    return "muzik", "", "", ""


def akilli_muzik_cal(istek: str = "") -> dict:
    """Kayitli favoriler + platforma gore dogrudan muzik acar."""
    istek = (istek or "").strip()
    preferred = (get_preference("muzik", "platform", "")
                 or get_preference("genel", "muzik_platform", "")
                 or "youtube").lower()
    if preferred not in PLATFORM_URLS:
        preferred = "youtube"

    search_text, song, artist, direct_url = _pick_song(istek)
    if direct_url:
        platform = _platform_of_url(direct_url, preferred)
        url = direct_url
    else:
        platform = preferred
        url = PLATFORM_URLS[platform].format(q=quote_plus(search_text))

    try:
        webbrowser.open(url)
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"Tarayici acilamadi: {exc}"}
    if song:
        execute("UPDATE music_preferences SET play_count=play_count+1 "
                "WHERE song=? AND artist=?", (song, artist))
    detail = f"{song} - {artist}" if song and artist else (song or search_text)
    message = (f"{detail} aciliyor efendim." if direct_url
               else f"{detail} ({platform}) aciliyor efendim.")
    return {
        "success": True,
        "platform": platform,
        "song": song,
        "artist": artist,
        "url": url,
        "direct": bool(direct_url),
        "message": message,
    }
