"""weather_tool — Open-Meteo ile ucretsiz hava durumu ve tahmin (Tool #22).

- Anlik durum (sicaklik, hissedilen, nem, ruzgar)
- Bugun / yarin ozeti (en yuksek, en dusuk, yagis olasiligi)
- 7 gunluk tahmin
- Saatlik tahmin (3 saatlik dilimler)

API anahtari gerektirmez. Kayitli sehir `user_memory` icinden okunur
(kategori='genel', anahtar='sehir'); istenirse parametreyle ezilir.
"""
from __future__ import annotations

import logging
from datetime import datetime

import requests

from tools.memory_music import get_preference

log = logging.getLogger("jarvis.weather")

GEO_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
TIMEOUT = 12

HAVA_DURUMU_SCHEMA = {
    "name": "hava_durumu",
    "description": (
        "Hava durumu ve tahmin verir. gun='bugun' anlik durum; gun='yarin' "
        "yarinin en yuksek/en dusuk sicakligi, yagis olasiligi ve durumu; "
        "gun='7gun' haftalik tahmin; gun='saatlik' saatlik tahmin. Kullanici "
        "'yarin hava nasil', '7 gunluk tahmin', 'yagmur yagacak mi' derse "
        "uygun gun degerini kullan. Sonuctaki summary'yi tam aktar."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "sehir": {"type": "string", "description": "Sehir adi (bos ise kayitli sehir)."},
            "gun": {
                "type": "string",
                "enum": ["bugun", "yarin", "7gun", "saatlik"],
                "description": "bugun | yarin | 7gun | saatlik (varsayilan bugun).",
            },
            "detay": {"type": "boolean", "description": "True ise ek degerler (nem, ruzgar)."},
        },
    },
}

WEATHER_CODES = {
    0: "acik", 1: "az bulutlu", 2: "parcali bulutlu", 3: "kapali",
    45: "puslu", 48: "kirmi", 51: "hafif ciseleme", 53: "ciseleme",
    55: "yogun ciseleme", 56: "donan ciseleme", 57: "yogun donan ciseleme",
    61: "hafif yagmur", 63: "yagmur", 65: "siddetli yagmur",
    66: "donan yagmur", 67: "siddetli donan yagmur",
    71: "hafif kar", 73: "kar", 75: "yogun kar", 77: "kar taneleri",
    80: "hafif saganak", 81: "saganak", 82: "siddetli saganak",
    85: "kar saganagi", 86: "yogun kar saganagi",
    95: "gok gurultulu firtina", 96: "dolulu firtina", 99: "siddetli dolulu firtina",
}


def _condition(code) -> str:
    try:
        return WEATHER_CODES.get(int(code), "bilinmiyor")
    except (TypeError, ValueError):
        return "bilinmiyor"


def _geocode(city: str) -> dict | None:
    city = (city or "").strip()
    candidates = [city]
    if "/" in city:
        parts = [part.strip() for part in city.split("/") if part.strip()]
        if parts:
            candidates.append(parts[0])
            if len(parts) > 1:
                candidates.append(f"{parts[-1]}, {parts[0]}")
    elif "," in city:
        parts = [part.strip() for part in city.split(",") if part.strip()]
        if parts:
            candidates.append(parts[0])
    seen: set[str] = set()
    for candidate in candidates:
        key = candidate.lower()
        if not candidate or key in seen:
            continue
        seen.add(key)
        try:
            resp = requests.get(GEO_URL, params={"name": candidate, "count": 1,
                                                "language": "tr", "format": "json"},
                                timeout=TIMEOUT)
            resp.raise_for_status()
            results = (resp.json() or {}).get("results") or []
        except Exception as exc:  # noqa: BLE001
            log.debug("Geocode hatasi (%s): %s", candidate, exc)
            continue
        if results:
            item = results[0]
            return {"name": item.get("name") or candidate,
                    "country": item.get("country") or "",
                    "latitude": item["latitude"], "longitude": item["longitude"]}
    return None


def _fetch(location: dict, gun: str) -> dict:
    params = {
        "latitude": location["latitude"],
        "longitude": location["longitude"],
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,"
                   "wind_speed_10m,weather_code",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
                 "apparent_temperature_max,apparent_temperature_min,"
                 "precipitation_probability_max,precipitation_sum,"
                 "wind_speed_10m_max,sunrise,sunset",
        "timezone": "auto",
        "forecast_days": 7,
    }
    if gun == "saatlik":
        params["hourly"] = ("temperature_2m,apparent_temperature,"
                            "precipitation_probability,weather_code")
        params["forecast_hours"] = 48
    resp = requests.get(FORECAST_URL, params=params, timeout=TIMEOUT)
    resp.raise_for_status()
    return resp.json() or {}


def _daily_rows(daily: dict) -> list[dict]:
    rows = []
    dates = daily.get("time") or []
    for index, date in enumerate(dates):
        def at(key):
            values = daily.get(key) or []
            return values[index] if index < len(values) else None
        rows.append({
            "date": date,
            "code": at("weather_code"),
            "condition": _condition(at("weather_code")),
            "temp_max": at("temperature_2m_max"),
            "temp_min": at("temperature_2m_min"),
            "apparent_max": at("apparent_temperature_max"),
            "apparent_min": at("apparent_temperature_min"),
            "rain_probability": at("precipitation_probability_max"),
            "rain_mm": at("precipitation_sum"),
            "wind_max": at("wind_speed_10m_max"),
            "sunrise": at("sunrise"),
            "sunset": at("sunset"),
        })
    return rows


def _hourly_rows(hourly: dict, limit: int | None = None) -> list[dict]:
    rows = []
    times = hourly.get("time") or []
    for index, stamp in enumerate(times):
        if limit is not None and len(rows) >= limit:
            break
        def at(key):
            values = hourly.get(key) or []
            return values[index] if index < len(values) else None
        rows.append({
            "time": stamp,
            "temperature": at("temperature_2m"),
            "apparent": at("apparent_temperature"),
            "rain_probability": at("precipitation_probability"),
            "code": at("weather_code"),
            "condition": _condition(at("weather_code")),
        })
    return rows


def hava_durumu(sehir: str = "", gun: str = "bugun", detay: bool = False) -> dict:
    city = (sehir or "").strip() or get_preference("genel", "sehir", "")
    if not city:
        return {"success": False,
                "error": ("Hangi sehir icin hava durumu istedigini soyle. "
                          "'Sehrim Istanbul' diyerek kalici kaydedebilirsin.")}
    try:
        location = _geocode(city)
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"Sehir bulunamadi: {exc}"}
    if not location:
        return {"success": False, "error": f"'{city}' icin konum bulunamadi."}
    gun = (gun or "bugun").strip().lower()
    if gun not in ("bugun", "yarin", "7gun", "saatlik"):
        gun = "bugun"
    try:
        data = _fetch(location, gun)
        current = data.get("current") or {}
        daily_rows = _daily_rows(data.get("daily") or {})
        hourly_rows = _hourly_rows(data.get("hourly") or {})
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"Hava durumu alinamadi: {exc}"}

    city_name = location["name"]
    result: dict = {"success": True, "city": city_name, "country": location["country"],
                    "mode": gun, "forecast": daily_rows, "hourly": hourly_rows}

    if gun == "yarin" and len(daily_rows) > 1:
        day = daily_rows[1]
        chance = day.get("rain_probability")
        text = (f"Yarin {city_name}'da en yuksek {day['temp_max']}C, en dusuk "
                f"{day['temp_min']}C, {day['condition']}.")
        if chance is not None:
            text += f" Yagis olasiligi %{chance}."
        if detay:
            text += (f" Hissedilen en yuksek {day.get('apparent_max')}C, "
                     f"ruzgar en fazla {day.get('wind_max')} km/s.")
        result.update({"day": day, "summary": text})
        return result

    if gun == "7gun":
        lines = []
        for day in daily_rows:
            chance = day.get("rain_probability")
            lines.append(
                f"{day['date']}: {day['temp_min']}-{day['temp_max']}C, "
                f"{day['condition']}" + (f", yagis %{chance}" if chance is not None else "")
            )
        result["summary"] = f"{city_name} 7 gunluk tahmin: " + " | ".join(lines)
        return result

    if gun == "saatlik":
        now_stamp = datetime.now().strftime("%Y-%m-%dT%H:00")
        upcoming = [row for row in hourly_rows if str(row["time"]) >= now_stamp][:8]
        if not upcoming:
            upcoming = hourly_rows[:8]
        lines = []
        for row in upcoming:
            stamp = str(row["time"]).replace("T", " ")[-5:]
            chance = row.get("rain_probability")
            lines.append(f"{stamp} {row['temperature']}C"
                         + (f" %{chance}" if chance is not None else ""))
        result["hourly"] = upcoming
        result["summary"] = f"{city_name} saatlik: " + " | ".join(lines)
        return result

    # Bugun: anlik + gunun ozeti
    temperature = current.get("temperature_2m")
    if temperature is None:
        return {"success": False, "error": "Sicaklik verisi gelmedi."}
    condition = _condition(current.get("weather_code"))
    text = (f"{city_name}'da hava {temperature}C, hissedilen "
            f"{current.get('apparent_temperature')}C, {condition}.")
    if daily_rows:
        today = daily_rows[0]
        chance = today.get("rain_probability")
        text += f" Bugun {today['temp_min']}-{today['temp_max']}C."
        if chance is not None:
            text += f" Yagis olasiligi %{chance}."
    if detay:
        text += (f" Nem %{current.get('relative_humidity_2m')}, "
                 f"ruzgar {current.get('wind_speed_10m')} km/s.")
    result.update({
        "temperature": temperature,
        "apparent_temperature": current.get("apparent_temperature"),
        "humidity": current.get("relative_humidity_2m"),
        "wind_speed": current.get("wind_speed_10m"),
        "condition": condition,
        "summary": text,
    })
    return result
