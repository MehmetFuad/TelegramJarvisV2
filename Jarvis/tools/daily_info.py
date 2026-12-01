"""daily_info — gunluk bilgi araclari: kur, haberler, birim_cevir.

- kur(hedef): dolar/euro/sterlin, bitcoin/ethereum, gram/ceyrek altin (ucretsiz API)
- haberler(kategori): NTV/BBC Turkce/Webrazzi RSS basliklari (ozet modelin isi)
- birim_cevir(deger, kaynak, hedef): uzunluk, agirlik, hacim, hiz, alan,
  veri, zaman ve sicaklik donusumleri (yerel, API'siz)

API anahtari gerekmez; agir bagimlilik yoktur. Sonuclar 10 dk onbelleklenir.
"""
from __future__ import annotations

import logging
import re
import time

import requests

log = logging.getLogger("jarvis.daily_info")

_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
_TIMEOUT = 15
_CACHE: dict[str, tuple[float, object]] = {}
_TTL = 600

_TR_FOLD = str.maketrans({
    "ı": "i", "İ": "i", "ş": "s", "Ş": "s", "ğ": "g", "Ğ": "g",
    "ü": "u", "Ü": "u", "ö": "o", "Ö": "o", "ç": "c", "Ç": "c",
})


def _fold(text: str) -> str:
    return (text or "").translate(_TR_FOLD).lower().strip()


def _fmt(value: float, digits: int = 2) -> str:
    try:
        text = f"{float(value):,.{digits}f}"
    except (TypeError, ValueError):
        return str(value)
    return text.replace(",", "X").replace(".", ",").replace("X", ".")


def _cached(key: str, producer, ttl: int = _TTL):
    now = time.time()
    hit = _CACHE.get(key)
    if hit and now - hit[0] < ttl:
        return hit[1]
    value = producer()
    _CACHE[key] = (now, value)
    return value


def _fetch_json(url: str):
    try:
        resp = requests.get(url, headers=_UA, timeout=_TIMEOUT)
        if resp.status_code != 200:
            return None
        return resp.json()
    except Exception as exc:  # noqa: BLE001
        log.debug("JSON alinamadi (%s): %s", url, exc)
        return None


def _tr_number(value) -> float | None:
    text = str(value or "").strip()
    text = re.sub(r"[^\d.,-]", "", text)
    if not text:
        return None
    if "." in text and "," in text:
        text = text.replace(".", "").replace(",", ".")
    elif "," in text:
        text = text.replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


# --------------------------------------------------------------------- KUR

_CURRENCIES = {
    "dolar": "USD", "usd": "USD", "dollar": "USD",
    "euro": "EUR", "eur": "EUR",
    "sterlin": "GBP", "gbp": "GBP", "pound": "GBP",
    "frank": "CHF", "chf": "CHF", "isvicre frangi": "CHF",
    "yen": "JPY", "jpy": "JPY",
    "ruble": "RUB", "rub": "RUB",
    "riyal": "SAR", "sar": "SAR",
    "dirhem": "AED", "aed": "AED",
    "kanada dolari": "CAD", "cad": "CAD",
    "avustralya dolari": "AUD", "aud": "AUD",
}
_CURRENCY_LABEL = {
    "USD": "Dolar", "EUR": "Euro", "GBP": "Sterlin", "CHF": "Fransiz Frangi",
    "JPY": "Japon Yeni", "RUB": "Ruble", "SAR": "Suudi Riyali",
    "AED": "Dirhem", "CAD": "Kanada Dolari", "AUD": "Avustralya Dolari",
}
_CRYPTOS = {
    "bitcoin": "bitcoin", "btc": "bitcoin",
    "ethereum": "ethereum", "eth": "ethereum",
    "solana": "solana", "sol": "solana",
    "dogecoin": "dogecoin", "doge": "dogecoin",
    "ripple": "ripple", "xrp": "ripple",
    "cardano": "cardano", "ada": "cardano",
}
_CRYPTO_LABEL = {
    "bitcoin": "Bitcoin", "ethereum": "Ethereum", "solana": "Solana",
    "dogecoin": "Dogecoin", "ripple": "Ripple (XRP)", "cardano": "Cardano",
}
_GOLD = {
    "gram altin": "gram-altin", "gram": "gram-altin",
    "gram-altin": "gram-altin", "has altin": "gram-has-altin",
    "ceyrek altin": "ceyrek-altin", "ceyrek": "ceyrek-altin",
    "ceyrek-altin": "ceyrek-altin",
    "yarim altin": "yarim-altin", "yarim": "yarim-altin",
    "tam altin": "tam-altin", "tam": "tam-altin",
    "cumhuriyet altini": "cumhuriyet-altini",
    "ata altin": "ata-altin", "resat altin": "resat-altin",
    "ons altin": "ons", "ons": "ons",
    "gumus": "gumus",
}
_GOLD_LABEL = {
    "gram-altin": "Gram altin", "gram-has-altin": "Gram has altin",
    "ceyrek-altin": "Ceyrek altin", "yarim-altin": "Yarim altin",
    "tam-altin": "Tam altin", "cumhuriyet-altini": "Cumhuriyet altini",
    "ata-altin": "Ata altin", "resat-altin": "Resat altin",
    "ons": "Ons altin", "gumus": "Gumus",
}


def _rates() -> dict | None:
    data = _cached("rates", lambda: _fetch_json(
        "https://open.er-api.com/v6/latest/USD"))
    if not isinstance(data, dict) or data.get("result") != "success":
        return None
    return data.get("rates") or None


def _currency_value(code: str) -> dict | None:
    rates = _rates()
    if not rates:
        return None
    try_rate = rates.get("TRY")
    if not try_rate:
        return None
    if code == "USD":
        value = float(try_rate)
    else:
        per_usd = rates.get(code)
        if not per_usd:
            return None
        value = float(try_rate) / float(per_usd)
    return {"name": _CURRENCY_LABEL.get(code, code), "code": code,
            "value_try": round(value, 4),
            "summary": f"{_CURRENCY_LABEL.get(code, code)}: {_fmt(value)} TL"}


def _crypto_value(cid: str) -> dict | None:
    url = (f"https://api.coingecko.com/api/v3/simple/price?ids={cid}"
           "&vs_currencies=usd,try")
    data = _cached(f"crypto:{cid}", lambda: _fetch_json(url), ttl=120)
    if not isinstance(data, dict) or cid not in data:
        return None
    item = data[cid] or {}
    usd = item.get("usd")
    tl = item.get("try")
    label = _CRYPTO_LABEL.get(cid, cid.title())
    parts = []
    if usd is not None:
        parts.append(f"{_fmt(usd)} USD")
    if tl is not None:
        parts.append(f"{_fmt(tl)} TL")
    if len(parts) == 2:
        summary = f"{label}: {parts[0]} ({parts[1]})"
    elif parts:
        summary = f"{label}: {parts[0]}"
    else:
        summary = label
    return {"name": label, "id": cid, "usd": usd, "try": tl,
            "summary": summary}


def _gold_item(key: str) -> dict | None:
    data = _cached("gold", lambda: _fetch_json(
        "https://finans.truncgil.com/today.json"))
    if not isinstance(data, dict):
        return None
    raw = data.get(key)
    if not isinstance(raw, dict):
        return None
    buy = sell = None
    for name, value in raw.items():
        label = str(name)
        if label.startswith("Al") and buy is None:
            buy = _tr_number(value)
        elif label.startswith("Sat") and sell is None:
            sell = _tr_number(value)
    value = buy if buy is not None else sell
    if value is None:
        return None
    label = _GOLD_LABEL.get(key, key)
    return {"name": label, "key": key, "buy": buy, "sell": sell,
            "summary": f"{label}: {_fmt(value)} TL"}


def kur(hedef: str = "") -> dict:
    query = _fold(hedef)
    if not query or query in ("hepsi", "ozet", "kur", "doviz"):
        items = []
        for code in ("USD", "EUR", "GBP"):
            item = _currency_value(code)
            if item:
                items.append(item)
        for cid in ("bitcoin", "ethereum"):
            item = _crypto_value(cid)
            if item:
                items.append(item)
        for key in ("gram-altin", "ceyrek-altin"):
            item = _gold_item(key)
            if item:
                items.append(item)
        if not items:
            return {"success": False, "error": "Kur verisi alinamadi."}
        return {"success": True, "items": items,
                "summary": " | ".join(i["summary"] for i in items)}

    if query in _GOLD:
        item = _gold_item(_GOLD[query])
        if not item:
            return {"success": False, "error": f"'{hedef}' altin verisi bulunamadi."}
        return {"success": True, "item": item, "summary": item["summary"]}

    if query in _CRYPTOS:
        item = _crypto_value(_CRYPTOS[query])
        if not item:
            return {"success": False, "error": f"'{hedef}' kripto verisi alinamadi."}
        return {"success": True, "item": item, "summary": item["summary"]}

    code = _CURRENCIES.get(query, query.upper() if len(query) == 3 else "")
    if code:
        item = _currency_value(code)
        if item:
            return {"success": True, "item": item, "summary": item["summary"]}

    return {"success": False,
            "error": (f"'{hedef}' icin kur bulunamadi. Ornek: dolar, euro, "
                      "sterlin, bitcoin, gram altin, ceyrek altin.")}


KUR_SCHEMA = {
    "name": "kur",
    "description": (
        "Doviz, kripto ve altin fiyatlarini verir (ucretsiz, anahtarsiz). "
        "hedef bos ise dolar/euro/sterlin + bitcoin/ethereum + gram/ceyrek altin "
        "ozeti doner. Ornekler: 'dolar kac TL', 'bitcoin kac dolar', "
        "'gram altin ne kadar', 'ceyrek altin'."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "hedef": {
                "type": "string",
                "description": "dolar, euro, sterlin, bitcoin, ethereum, gram altin, ceyrek altin vb.",
            },
        },
    },
}


# ----------------------------------------------------------------- HABERLER

_NEWS_FEEDS = {
    "gundem": [("NTV", "https://www.ntv.com.tr/gundem.rss"),
               ("BBC Turkce", "https://www.bbc.com/turkce/index.xml")],
    "teknoloji": [("NTV Teknoloji", "https://www.ntv.com.tr/teknoloji.rss"),
                  ("Webrazzi", "https://webrazzi.com/feed/")],
    "ekonomi": [("NTV Ekonomi", "https://www.ntv.com.tr/ekonomi.rss"),
                ("BBC Turkce", "https://www.bbc.com/turkce/index.xml")],
    "dunya": [("NTV Dunya", "https://www.ntv.com.tr/dunya.rss"),
              ("BBC Turkce", "https://www.bbc.com/turkce/index.xml")],
    "spor": [("NTV Spor", "https://www.ntv.com.tr/sporskor.rss")],
    "saglik": [("NTV Saglik", "https://www.ntv.com.tr/saglik.rss")],
}
_NEWS_ALIASES = {
    "gundem": "gundem", "haber": "gundem", "haberler": "gundem",
    "teknoloji": "teknoloji", "tech": "teknoloji", "bilim": "teknoloji",
    "ekonomi": "ekonomi", "finans": "ekonomi", "piyasa": "ekonomi",
    "dunya": "dunya", "global": "dunya",
    "spor": "spor", "saglik": "saglik", "health": "saglik",
}


def _clean_html(text: str) -> str:
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text or "")
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _published_ts(entry) -> float:
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        value = entry.get(key)
        if value:
            try:
                return time.mktime(value)
            except (TypeError, ValueError, OverflowError):
                continue
    return 0.0


def _collect_news(category: str, limit: int) -> list[dict]:
    feeds = _NEWS_FEEDS.get(category, _NEWS_FEEDS["gundem"])
    items: list[dict] = []
    seen: set[str] = set()
    for source, url in feeds:
        try:
            resp = requests.get(url, headers=_UA, timeout=12)
            if resp.status_code != 200:
                continue
            import feedparser

            feed = feedparser.parse(resp.content)
        except Exception as exc:  # noqa: BLE001
            log.debug("RSS alinamadi (%s): %s", url, exc)
            continue
        for entry in (getattr(feed, "entries", None) or [])[:limit * 2]:
            title = _clean_html(entry.get("title", ""))
            if not title:
                continue
            key = _fold(title)
            if key in seen:
                continue
            seen.add(key)
            items.append({
                "title": title,
                "link": entry.get("link", ""),
                "source": source,
                "published": entry.get("published") or entry.get("updated") or "",
                "ts": _published_ts(entry),
                "summary": _clean_html(entry.get("summary", ""))[:300],
            })
    items.sort(key=lambda item: item.get("ts", 0), reverse=True)
    return items[:limit]


def haberler(kategori: str = "gundem", limit: int = 5) -> dict:
    category = _NEWS_ALIASES.get(_fold(kategori), "gundem")
    try:
        limit = max(1, min(int(limit or 5), 10))
    except (TypeError, ValueError):
        limit = 5
    items = _cached(f"news:{category}:{limit}",
                    lambda: _collect_news(category, limit), ttl=600)
    if not items:
        return {"success": False,
                "error": "Haber akisi alinamadi (RSS kaynagina ulasilamadi)."}
    return {
        "success": True,
        "category": category,
        "count": len(items),
        "items": items,
        "message": (f"{category} icin {len(items)} haber basligi alindi. "
                    "Basliklari kullaniciya kisa ve akici sekilde ozetle."),
    }


HABERLER_SCHEMA = {
    "name": "haberler",
    "description": (
        "Guncel haber basliklarini RSS'ten getirir (NTV, BBC Turkce, Webrazzi). "
        "kategori: gundem, teknoloji, ekonomi, dunya, spor, saglik. "
        "Donen basliklari kendi cumlelerinle kisaca ozetle."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "kategori": {
                "type": "string",
                "enum": ["gundem", "teknoloji", "ekonomi", "dunya", "spor", "saglik"],
                "description": "Haber kategorisi (varsayilan gundem).",
            },
            "limit": {"type": "integer", "description": "Haber sayisi (1-10)."},
        },
    },
}


# -------------------------------------------------------------- BIRIM CEVIR

_LENGTH = {
    "m": 1.0, "metre": 1.0, "meter": 1.0,
    "km": 1000.0, "kilometre": 1000.0, "kilometer": 1000.0,
    "cm": 0.01, "santimetre": 0.01, "centimeter": 0.01,
    "mm": 0.001, "milimetre": 0.001, "millimeter": 0.001,
    "mi": 1609.344, "mil": 1609.344, "mile": 1609.344,
    "ft": 0.3048, "fit": 0.3048, "feet": 0.3048, "foot": 0.3048,
    "in": 0.0254, "inc": 0.0254, "inch": 0.0254,
    "yd": 0.9144, "yarda": 0.9144, "yard": 0.9144,
    "nmi": 1852.0, "deniz mili": 1852.0,
}
_MASS = {
    "kg": 1.0, "kilogram": 1.0,
    "g": 0.001, "gram": 0.001,
    "mg": 1e-6, "miligram": 1e-6,
    "t": 1000.0, "ton": 1000.0,
    "lb": 0.45359237, "libre": 0.45359237, "pound": 0.45359237,
    "oz": 0.028349523125, "ons": 0.028349523125, "ounce": 0.028349523125,
    "st": 6.35029318, "stone": 6.35029318,
}
_VOLUME = {
    "l": 1.0, "litre": 1.0, "liter": 1.0,
    "ml": 0.001, "mililitre": 0.001,
    "cl": 0.01, "dl": 0.1,
    "m3": 1000.0, "metrekup": 1000.0,
    "gal": 3.785411784, "galon": 3.785411784,
    "qt": 0.946352946, "quart": 0.946352946,
    "pt": 0.473176473, "pint": 0.473176473,
    "cup": 0.2365882365, "bardak": 0.2365882365,
    "floz": 0.0295735295625,
}
_SPEED = {
    "ms": 1.0, "m/s": 1.0, "metre/saniye": 1.0,
    "kmh": 0.2777777778, "km/h": 0.2777777778, "km/s": 0.2777777778,
    "km/saat": 0.2777777778, "km/saniye": 1000.0,
    "mph": 0.44704, "mil/saat": 0.44704,
    "knot": 0.5144444444, "knots": 0.5144444444,
}
_AREA = {
    "m2": 1.0, "metrekare": 1.0,
    "km2": 1_000_000.0, "kilometrekare": 1_000_000.0,
    "cm2": 0.0001,
    "ha": 10_000.0, "hektar": 10_000.0,
    "donum": 1000.0,
    "acre": 4046.8564224,
    "ft2": 0.09290304, "in2": 0.00064516,
}
_DATA = {
    "b": 1.0, "byte": 1.0,
    "kb": 1024.0, "kilobyte": 1024.0,
    "mb": 1024.0 ** 2, "megabyte": 1024.0 ** 2,
    "gb": 1024.0 ** 3, "gigabyte": 1024.0 ** 3,
    "tb": 1024.0 ** 4, "terabyte": 1024.0 ** 4,
}
_TIME = {
    "s": 1.0, "sn": 1.0, "saniye": 1.0, "sec": 1.0, "second": 1.0,
    "min": 60.0, "dakika": 60.0, "minute": 60.0,
    "h": 3600.0, "saat": 3600.0, "hour": 3600.0,
    "gun": 86400.0, "day": 86400.0,
    "hafta": 604800.0, "week": 604800.0,
}
_TEMP = {
    "c": "C", "celsius": "C", "santigrat": "C", "derece": "C",
    "f": "F", "fahrenheit": "F",
    "k": "K", "kelvin": "K",
}
_UNIT_GROUPS = {
    "uzunluk": _LENGTH, "agirlik": _MASS, "hacim": _VOLUME,
    "hiz": _SPEED, "alan": _AREA, "veri": _DATA, "zaman": _TIME,
    "sicaklik": {},
}


def _parse_number(raw) -> float | None:
    text = str(raw or "").strip().replace(" ", "")
    if not text:
        return None
    if "." in text and "," in text:
        text = text.replace(".", "").replace(",", ".")
    elif "," in text:
        text = text.replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


def _unit(value: str) -> str:
    text = _fold(value).replace("°", "").strip()
    text = re.sub(r"\s+", " ", text)
    text = text.replace(" / ", "/").replace(" /", "/").replace("/ ", "/")
    text = text.replace("kilometre/saat", "km/saat")
    return text


def _convert_temp(value: float, src: str, dst: str) -> float:
    if src == "C":
        celsius = value
    elif src == "F":
        celsius = (value - 32.0) * 5.0 / 9.0
    else:
        celsius = value - 273.15
    if dst == "C":
        return celsius
    if dst == "F":
        return celsius * 9.0 / 5.0 + 32.0
    return celsius + 273.15


def _fmt_smart(value: float) -> str:
    magnitude = abs(value)
    if magnitude >= 1000:
        digits = 2
    elif magnitude >= 1:
        digits = 3
    else:
        digits = 5
    return _fmt(value, digits)


def birim_cevir(deger, kaynak: str, hedef: str) -> dict:
    value = _parse_number(deger)
    if value is None:
        return {"success": False, "error": "Cevrilecek deger sayi olmali."}
    src = _unit(kaynak)
    dst = _unit(hedef)
    if not src or not dst:
        return {"success": False, "error": "Kaynak ve hedef birim gerekli."}

    if src in _TEMP or dst in _TEMP:
        if src not in _TEMP or dst not in _TEMP:
            return {"success": False,
                    "error": "Sicaklik birimini diger birimlerle ceviremezsin."}
        result = _convert_temp(value, _TEMP[src], _TEMP[dst])
        return {"success": True, "value": value, "from": kaynak, "to": hedef,
                "result": round(result, 4),
                "summary": f"{_fmt(value, 2)} {kaynak} = {_fmt_smart(result)} {hedef}"}

    for group_name, table in _UNIT_GROUPS.items():
        if src in table and dst in table:
            result = value * (table[src] / table[dst])
            return {"success": True, "group": group_name, "value": value,
                    "from": kaynak, "to": hedef, "result": round(result, 6),
                    "summary": (f"{_fmt(value, 3)} {kaynak} = "
                                f"{_fmt_smart(result)} {hedef}")}

    return {"success": False,
            "error": (f"'{kaynak}' -> '{hedef}' donusumu desteklenmiyor. "
                      "Uzunluk, agirlik, hacim, hiz, alan, veri, zaman veya "
                      "sicaklik birimleri kullan.")}


BIRIM_CEVIR_SCHEMA = {
    "name": "birim_cevir",
    "description": (
        "Birim donusumu yapar: uzunluk (km, mil, m, cm, ft, inc), agirlik "
        "(kg, g, lb, oz, ton), hacim (l, ml, galon), hiz (km/saat, mph, m/s), "
        "alan (m2, donum, acre), veri (kb, mb, gb, tb), zaman (saniye, dakika, "
        "saat, gun) ve sicaklik (C, F, K). Ornek: '100 mil kac km', '70 F kac C'."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "deger": {"type": "number", "description": "Cevrilecek sayisal deger."},
            "kaynak": {"type": "string", "description": "Kaynak birim (orn. mil, F)."},
            "hedef": {"type": "string", "description": "Hedef birim (orn. km, C)."},
        },
        "required": ["deger", "kaynak", "hedef"],
    },
}
