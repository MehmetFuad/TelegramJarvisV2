"""fast_path — LLM'i atlayan sifir gecikmeli komut eslestirme.

Basit ve sik kullanilan komutlari (ses, medya, hava, ekran goruntusu, uygulama
acma, saat/tarih ...) Gemini API'ye hic istek atmadan yerel regex/anahtar
kelime eslesmesiyle dogrudan calistirir. Boylece:
  - yanit suresi ~0.1 sn'ye duser,
  - ucretsiz Gemini kotasi basit komutlar icin harcanmaz.

Guvenlik/kapsam:
  - Yalnizca KISA (<= 80 karakter) ve TAM eslesen kalipalar ele alinir; uzun
    veya baglam gerektiren istekler normal LLM akisina birakilir.
  - Tool tabanli hizli yollar yalnizca Turkce modda calisir; diger dillerde
    (ceviri/kalite icin) normal akis kullanilir.
  - Hicbir hata servisi cokertmez; eslesme/calistirma basarisiz olursa None
    doner ve normal akis devreye girer.
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime

from core import i18n
from core.session_state import add_message

log = logging.getLogger("jarvis.fast_path")

_TR_FOLD = str.maketrans({
    "ı": "i", "İ": "i", "ş": "s", "Ş": "s", "ğ": "g", "Ğ": "g",
    "ü": "u", "Ü": "u", "ö": "o", "Ö": "o", "ç": "c", "Ç": "c",
})

_TR_WEEKDAYS = ["Pazartesi", "Sali", "Carsamba", "Persembe", "Cuma",
                "Cumartesi", "Pazar"]
_EN_WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
                "Saturday", "Sunday"]

_SCREENSHOT = {
    "ekran goruntusu al", "ekran goruntusu cek", "ekran goruntusu",
    "ekran resmi al", "ekran resmi cek", "screenshot", "screenshot al",
}
_ANALYZE = {
    "ekrani analiz et", "ekrani yorumla", "ekran analizi", "ekranda ne var",
    "ekranda ne yaziyor", "ekranda ne gorunuyor", "ekranimi analiz et",
    "ekrani incele", "bu ekranda ne var",
}
_MUTE = {"sesi kapat", "sessize al", "sesi sustur", "sustur", "sessiz", "mute"}
_UNMUTE = {"sesi ac", "sesi geri ac", "sesi acar misin", "sessizden cikar",
           "unmute", "sesi geri getir"}
_PLAY_PAUSE = {"duraklat", "muzigi duraklat", "devam et", "oynat",
               "muzigi oynat", "play", "pause", "muzigi durdur"}
_NEXT = {"sonraki sarki", "sonraki parca", "sonraki", "next"}
_PREVIOUS = {"onceki sarki", "onceki parca", "onceki", "previous"}
_SMART_MUSIC = {"muzik ac", "muzik cal", "muzigi cal", "muzigi ac",
                "muzik baslat", "bir muzik ac", "rastgele muzik",
                "rastgele muzik cal", "sevdigim sarkilardan cal",
                "favori sarkilarimi cal", "favorilerimden cal"}

_SYSTEM = {"sistem durumu", "sistem sagligi", "sistem saglik", "sistem nasil",
           "bilgisayar durumu", "bilgisayar nasil", "bilgisayar sagligi",
           "cpu", "ram", "cpu ram", "gpu", "sicaklik", "sicakliklar", "isi",
           "sistem"}
_SYSTEM_DETAIL = {"cpu", "ram", "cpu ram", "gpu", "sicaklik", "sicakliklar",
                  "isi"}
_PORTFOLIO = {"portfoy durumum", "portfoy durumu", "portfoy", "portfoyum",
              "hisselerim", "borsa", "borsa durumu", "hisse durumum"}

_WEATHER_TODAY = {"hava nasil", "hava durumu", "hava", "bugun hava",
                  "bugun hava nasil", "hava durumu nasil", "hava kac derece",
                  "hava sicakligi", "weather"}
_WEATHER_TOMORROW = {"yarin hava", "yarin hava nasil", "yarinki hava",
                     "hava yarin", "hava yarin nasil", "yarin hava durumu"}
_WEATHER_WEEK = {"7 gunluk hava", "7 gunluk hava durumu", "haftalik hava",
                 "haftalik hava durumu", "haftalik tahmin", "7 gunluk tahmin"}
_WEATHER_HOURLY = {"saatlik hava", "saatlik hava durumu", "saatlik tahmin"}
_WEATHER_RESERVED = {"bugun", "bugunun", "yarin", "yarinki", "saatlik",
                     "haftalik", "7"}

_TIME = {"saat kac", "saat kacta", "saat kac oldu", "saat", "time",
         "what time is it"}
_DATE = {"bugun gunlerden ne", "hangi gun", "hangi gundeyiz", "bugunun tarihi",
         "tarih ne", "bugun ayin kaci", "what day is it", "today date"}

_SCROLL_DOWN = {"asagi kaydir", "asagi in", "sayfayi asagi kaydir",
                "sayfayi asagi indir"}
_SCROLL_UP = {"yukari kaydir", "yukari cik", "sayfayi yukari kaydir",
              "sayfayi yukari cikar"}
_PRESS = {"enter bas", "tab bas", "esc bas", "escape bas", "space bas",
          "bosluk bas", "backspace bas", "delete bas", "sil bas",
          "yukari bas", "asagi bas", "sol bas", "sag bas"}
_STOPWATCH_START = {"kronometre baslat", "kronometre basla"}
_STOPWATCH_STOP = {"kronometre durdur", "kronometre bitir", "kronometre dur"}
_POMODORO_DEFAULT = {"pomodoro", "pomodoro baslat"}

_CLIP_UPPER = {"panodaki metni buyuk harfe cevir", "panodaki yaziyi buyuk harfe cevir",
               "panodaki metni buyuk yap", "metni buyuk harfe cevir"}
_CLIP_LOWER = {"panodaki metni kucuk harfe cevir", "panodaki yaziyi kucuk harfe cevir",
               "panodaki metni kucuk yap", "metni kucuk harfe cevir"}
_CLIP_REVERSE = {"panodaki metni tersine cevir", "panodaki metni ters cevir",
                 "panodaki yaziyi ters cevir"}
_CLIP_LINKS = {"panodaki linkleri ayikla", "panodaki linkleri cikar",
               "panodaki linkleri goster"}
_CLIP_EMAILS = {"panodaki emailleri ayikla", "panodaki mailleri ayikla"}
_CLIP_NUMBERS = {"panodaki numaralari ayikla", "panodaki telefon numaralarini ayikla"}
_CLIP_EN = {"panodakini ingilizceye cevir", "panodaki metni ingilizceye cevir"}
_CLIP_TR = {"panodakini turkceye cevir", "panodaki metni turkceye cevir"}

_KEY_COMBO_RE = re.compile(r"^(.{2,40}?)\s+bas$")
_TIMER_DELAY_RE = re.compile(
    r"^(\d{1,3})\s*dakika sonra (?:bana seslen|seslen|hatirlat|uyar)$")
_POMODORO_RE = re.compile(r"^(\d{1,3})\s*dakika pomodoro(?: baslat)?$")
_CURRENCY_RE = re.compile(
    r"^(dolar|euro|sterlin|bitcoin|ethereum|gram altin|ceyrek altin|ons)"
    r"(?:\s+(?:kac|ne kadar)(?:\s+(?:tl|lira|dolar|usd))?)?$")
_UNIT_RE = re.compile(
    r"^(\d+(?:[.,]\d+)?)\s*([a-z0-9/]+)\s*(?:kac|to|=)\s*([a-z0-9/]+)$")

_VOLUME_RE = re.compile(
    r"^(?:sesi|ses|volume|ses seviyesi|ses seviyesini)\s*"
    r"(?:yuzde\s*|%\s*)?(\d{1,3})"
    r"(?:\s*(?:yap|ayarla|olsun|yapin|yapiniz|yapar misin|yapabilir misin))?$"
)
_OPEN_RE = re.compile(r"^(.{2,40}?)\s+(?:ac|baslat|calistir|open|launch)$")
_CITY_WEATHER_RE = re.compile(
    r"^(.{2,30}?)\s+(?:hava nasil|hava durumu|hava durumu nasil|hava kac derece)$"
)

_APP_ALIASES = {
    "chrome": "chrome", "google chrome": "chrome", "tarayici": "chrome",
    "browser": "chrome", "internet": "chrome",
    "notepad": "notepad", "not defteri": "notepad", "notdefteri": "notepad",
    "not defterini": "notepad",
    "hesap makinesi": "calculator", "hesap makinesini": "calculator",
    "hesap makinesi uygulamasini": "calculator", "calculator": "calculator",
    "calc": "calculator", "hesap": "calculator",
    "tarayiciyi": "chrome", "kamerayi": "camera",
    "paint": "paint", "boya": "paint", "ms paint": "paint",
    "spotify": "spotify", "steam": "steam", "discord": "discord",
    "telegram": "telegram", "whatsapp": "whatsapp",
    "vs code": "vs code", "vscode": "vs code",
    "visual studio code": "vs code",
    "terminal": "terminal", "cmd": "cmd", "komut istemi": "cmd",
    "powershell": "powershell", "powershell penceresi": "powershell",
    "dosya gezgini": "explorer", "explorer": "explorer",
    "bilgisayarim": "explorer", "ayarlar": "settings", "settings": "settings",
    "word": "word", "excel": "excel", "powerpoint": "powerpoint",
    "kamera": "camera", "camera": "camera",
}


def _fold(text: str) -> str:
    return (text or "").translate(_TR_FOLD).lower()


def _normalize(text: str) -> str:
    value = _fold(text).strip()
    value = re.sub(r"\s+", " ", value)
    value = re.sub(r"[!.?,;:]+$", "", value).strip()
    return value


def _match(norm: str) -> dict | None:
    if norm in _TIME:
        return {"kind": "time"}
    if norm in _DATE:
        return {"kind": "date"}

    if norm in _SCREENSHOT:
        return {"kind": "screenshot", "tool": "take_screenshot", "args": {}}
    if norm in _ANALYZE:
        return {"kind": "screen_analysis", "tool": "ekran_analizi", "args": {}}

    match = _VOLUME_RE.match(norm)
    if match:
        level = max(0, min(100, int(match.group(1))))
        return {"kind": "volume", "tool": "set_volume", "args": {"level": level}}
    if norm in _MUTE:
        return {"kind": "volume", "tool": "set_volume", "args": {"level": 0}}
    if norm in _UNMUTE:
        return {"kind": "volume", "tool": "set_volume", "args": {"level": 50}}

    if norm in _PLAY_PAUSE:
        return {"kind": "media", "tool": "media_control",
                "args": {"action": "play_pause"}}
    if norm in _NEXT:
        return {"kind": "media", "tool": "media_control", "args": {"action": "next"}}
    if norm in _PREVIOUS:
        return {"kind": "media", "tool": "media_control",
                "args": {"action": "previous"}}
    if norm in _SMART_MUSIC:
        return {"kind": "music", "tool": "akilli_muzik_cal", "args": {}}

    if norm in _WEATHER_TODAY:
        return {"kind": "weather", "tool": "hava_durumu", "args": {"gun": "bugun"}}
    if norm in _WEATHER_TOMORROW:
        return {"kind": "weather", "tool": "hava_durumu", "args": {"gun": "yarin"}}
    if norm in _WEATHER_WEEK:
        return {"kind": "weather", "tool": "hava_durumu", "args": {"gun": "7gun"}}
    if norm in _WEATHER_HOURLY:
        return {"kind": "weather", "tool": "hava_durumu", "args": {"gun": "saatlik"}}
    city_match = _CITY_WEATHER_RE.match(norm)
    if city_match:
        city = city_match.group(1).strip()
        # "izmir'de hava nasil" -> "izmir"; "ankarada" -> "ankara"
        city = re.sub(r"['’](de|da|te|ta)$", "", city).strip()
        if city and city not in _WEATHER_RESERVED:
            return {"kind": "weather", "tool": "hava_durumu",
                    "args": {"sehir": city, "gun": "bugun"}}

    if norm in _SYSTEM:
        return {"kind": "system", "tool": "sistem_sagligi",
                "args": {"detay": norm in _SYSTEM_DETAIL}}
    if norm in _PORTFOLIO:
        return {"kind": "portfolio", "tool": "portfoy_durumu", "args": {}}

    if norm in _CLIP_UPPER:
        return {"kind": "clipboard", "tool": "pano_donustur",
                "args": {"islem": "buyuk"}}
    if norm in _CLIP_LOWER:
        return {"kind": "clipboard", "tool": "pano_donustur",
                "args": {"islem": "kucuk"}}
    if norm in _CLIP_REVERSE:
        return {"kind": "clipboard", "tool": "pano_donustur",
                "args": {"islem": "ters"}}
    if norm in _CLIP_LINKS:
        return {"kind": "clipboard", "tool": "pano_donustur",
                "args": {"islem": "linkler"}}
    if norm in _CLIP_EMAILS:
        return {"kind": "clipboard", "tool": "pano_donustur",
                "args": {"islem": "emailler"}}
    if norm in _CLIP_NUMBERS:
        return {"kind": "clipboard", "tool": "pano_donustur",
                "args": {"islem": "numaralar"}}
    if norm in _CLIP_EN:
        return {"kind": "clipboard", "tool": "pano_donustur",
                "args": {"islem": "cevir", "dil": "en"}}
    if norm in _CLIP_TR:
        return {"kind": "clipboard", "tool": "pano_donustur",
                "args": {"islem": "cevir", "dil": "tr"}}

    if norm in _SCROLL_DOWN:
        return {"kind": "scroll", "tool": "klavye_fare",
                "args": {"islem": "kaydir", "miktar": -5}}
    if norm in _SCROLL_UP:
        return {"kind": "scroll", "tool": "klavye_fare",
                "args": {"islem": "kaydir", "miktar": 5}}
    if norm in _PRESS:
        return {"kind": "keys", "tool": "klavye_fare",
                "args": {"islem": "tus", "tuslar": [norm.split()[0]]}}
    combo = _KEY_COMBO_RE.match(norm)
    if combo and "+" in combo.group(1) and re.search(r"[a-z]", combo.group(1)):
        keys = [part.strip() for part in re.split(r"[+\s]+", combo.group(1))
                if part.strip()]
        if len(keys) >= 2:
            return {"kind": "keys", "tool": "klavye_fare",
                    "args": {"islem": "kisayol", "tuslar": keys}}

    if norm in _STOPWATCH_START:
        return {"kind": "timer", "tool": "zamanlayici",
                "args": {"islem": "kronometre_baslat"}}
    if norm in _STOPWATCH_STOP:
        return {"kind": "timer", "tool": "zamanlayici",
                "args": {"islem": "kronometre_durdur"}}
    delay = _TIMER_DELAY_RE.match(norm)
    if delay:
        return {"kind": "timer", "tool": "zamanlayici",
                "args": {"islem": "baslat", "dakika": int(delay.group(1))}}
    pomodoro = _POMODORO_RE.match(norm)
    if pomodoro:
        return {"kind": "timer", "tool": "zamanlayici",
                "args": {"islem": "pomodoro", "dakika": int(pomodoro.group(1))}}
    if norm in _POMODORO_DEFAULT:
        return {"kind": "timer", "tool": "zamanlayici",
                "args": {"islem": "pomodoro", "dakika": 25}}

    currency = _CURRENCY_RE.match(norm)
    if currency:
        return {"kind": "currency", "tool": "kur",
                "args": {"hedef": currency.group(1)}}
    unit = _UNIT_RE.match(norm)
    if unit:
        return {"kind": "unit", "tool": "birim_cevir",
                "args": {"deger": unit.group(1), "kaynak": unit.group(2),
                         "hedef": unit.group(3)}}

    open_match = _OPEN_RE.match(norm)
    if open_match:
        name = re.sub(r"['’].*$", "", open_match.group(1)).strip()
        name = re.sub(r"\b(uygulamasini|uygulama|programini|programi|oyunu)\b",
                      "", name).strip()
        name = re.sub(r"\s+", " ", name)
        alias = _APP_ALIASES.get(name)
        if alias:
            return {"kind": "open", "tool": "open_application",
                    "args": {"name": alias}}
    return None


def _direct_reply(kind: str, lang: str) -> str:
    now = datetime.now()
    if kind == "time":
        clock = now.strftime("%H:%M")
        return f"Saat {clock}." if lang != "en" else f"It is {clock}."
    weekday = (_EN_WEEKDAYS if lang == "en" else _TR_WEEKDAYS)[now.weekday()]
    date = now.strftime("%d.%m.%Y")
    if lang == "en":
        return f"Today is {weekday}, {date}."
    return f"Bugun {weekday}, {date}."


def _result_failed(result: dict) -> str:
    if result.get("success") is False:
        return str(result.get("error") or "")
    return ""


def _format(intent: dict, result: dict) -> str:
    error = _result_failed(result)
    if error:
        return error
    kind = intent.get("kind")
    if kind == "screenshot":
        return "Ekran goruntusu alindi efendim."
    if kind == "screen_analysis":
        return str(result.get("analysis") or result.get("message") or "")
    if kind == "volume":
        actual = result.get("actual_level")
        if result.get("success"):
            return str(result.get("message") or
                       (f"Ses seviyesi %{actual} yapildi." if actual is not None
                        else "Ses ayarlandi."))
        return str(result.get("error") or "Ses ayarlanamadi.")
    if kind == "media":
        return str(result.get("message") or "Medya komutu gonderildi.")
    if kind == "music":
        return str(result.get("message") or "Muzik aciliyor efendim.")
    if kind == "weather":
        return str(result.get("summary") or result.get("message") or "")
    if kind == "system":
        return str(result.get("summary") or result.get("message") or "")
    if kind == "portfolio":
        return str(result.get("summary") or result.get("message") or "")
    if kind == "open":
        if result.get("opened"):
            return str(result.get("message") or "Uygulama acildi.")
        return str(result.get("error") or result.get("message") or "")
    if kind in ("keys", "scroll", "timer"):
        return str(result.get("message") or "")
    if kind in ("currency", "unit"):
        return str(result.get("summary") or result.get("message") or "")
    if kind == "clipboard":
        message = str(result.get("message") or "")
        text = str(result.get("result") or "")
        if text:
            return (message + "\n" + text[:800]).strip()
        return message
    return str(result.get("message") or result.get("summary") or "")


def _remember(key: str, text: str, reply: str, tool: str | None = None,
              result: dict | None = None) -> None:
    try:
        add_message(key, "user", text)
        if tool and result is not None:
            try:
                summary = json.dumps(result, ensure_ascii=False, default=str)
            except (TypeError, ValueError):
                summary = str(result)
            add_message(key, "tool", f"Fast-path '{tool}' sonucu: {summary[:1500]}")
        add_message(key, "assistant", reply)
    except Exception:  # noqa: BLE001
        pass


def _try_routine(key: str, text: str, norm: str) -> dict | None:
    """Metin bir rutin adiyla tam eslesiyorsa rutini dogrudan calistirir."""
    try:
        from tools.routines import list_routines

        name = None
        for routine in list_routines():
            if _fold(routine.get("name") or "") == norm:
                name = routine.get("name")
                break
    except Exception:  # noqa: BLE001
        return None
    if not name:
        return None
    try:
        from tools import execute_tool

        result = execute_tool("rutin", {"islem": "calistir", "ad": name})
    except Exception as exc:  # noqa: BLE001
        log.warning("Rutin hizli yol hatasi: %s", exc)
        return None
    if not isinstance(result, dict):
        return None
    reply = str(result.get("message") or result.get("error")
                or "Rutin calistirildi.")
    _remember(key, text, reply, "rutin", result)
    log.info("Fast-path (rutin): %s", name)
    return {"reply": reply, "files": [], "pending": None}


def try_fast_path(key: str, text: str) -> dict | None:
    """Komut hizli yoldan cozulebilirse {reply, files, pending} doner; yoksa None."""
    norm = _normalize(text)
    if not norm or len(norm) > 80:
        return None
    intent = _match(norm)
    if intent is None:
        return _try_routine(key, text, norm)

    lang = i18n.current()
    if intent["kind"] in ("time", "date"):
        reply = _direct_reply(intent["kind"], lang)
        _remember(key, text, reply)
        log.info("Fast-path (dogrudan): %s", intent["kind"])
        return {"reply": reply, "files": [], "pending": None}

    # Tool tabanli hizli yollar: kalite/ceviri icin yalnizca Turkce modda.
    if lang != "tr":
        return None

    try:
        from tools import execute_tool

        result = execute_tool(intent["tool"], intent.get("args") or {})
    except Exception as exc:  # noqa: BLE001
        log.warning("Fast-path tool hatasi (%s): %s", intent.get("tool"), exc)
        return None
    if not isinstance(result, dict):
        return None

    if result.get("requires_confirmation") or result.get("ambiguous"):
        try:
            from core.gemini_brain import _pending_from_result, _pending_reply_text

            pending = _pending_from_result(intent["tool"],
                                           intent.get("args") or {}, result)
            reply = _pending_reply_text(result)
        except Exception:  # noqa: BLE001
            return None
        _remember(key, text, reply, intent["tool"], result)
        return {"reply": reply, "files": [], "pending": pending}

    files: list[str] = []
    file_path = result.get("file_to_send")
    if isinstance(file_path, str) and os.path.isfile(file_path):
        files.append(file_path)
    reply = _format(intent, result)
    if not reply:
        return None
    _remember(key, text, reply, intent["tool"], result)
    log.info("Fast-path: %s -> %s", intent["kind"], intent["tool"])
    return {"reply": reply, "files": files, "pending": None}
