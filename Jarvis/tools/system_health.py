"""system_health — hafif sistem sagligi, sicaklik, Windows Update ve bildirimler.

RAM/CPU: psutil. GPU: varsa `nvidia-smi`. CPU sicakligi: WMI
`MSAcpi_ThermalZoneTemperature` (desteklenmiyorsa None). Windows Update:
Update Session COM (normal kullanici). Bildirimler: Windows bildirim
veritabaninin kopyasi uzerinden best-effort okuma.

Agir servis/PowerShell cagrilari onbelleklenir; dashboard 3 saniyede bir
sorgulasa bile CPU'yu yormaz.
"""
from __future__ import annotations

import html
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time
from pathlib import Path

import psutil

log = logging.getLogger("jarvis.health")

_CACHE: dict[str, tuple[float, object]] = {}

SISTEM_SAGLIGI_SCHEMA = {
    "name": "sistem_sagligi",
    "description": (
        "CPU/GPU sicakligi, RAM kullanimi, bekleyen Windows Update ve son "
        "Windows bildirimlerini kontrol eder. Ozet istendiginde kisa cevap "
        "verir; detay/derece istenirse tam degerleri doner."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "detay": {"type": "boolean", "description": "True ise tam sicaklik/kullanim dokumu."},
            "bildirimler": {"type": "boolean", "description": "True ise son Windows bildirimlerini de oku."},
        },
    },
}


def _cached(key: str, ttl: float, producer):
    now = time.time()
    hit = _CACHE.get(key)
    if hit and now - hit[0] < ttl:
        return hit[1]
    try:
        value = producer()
    except Exception as exc:  # noqa: BLE001
        log.debug("%s alinamadi: %s", key, exc)
        value = None
    _CACHE[key] = (now, value)
    return value


def _run(command: list[str], timeout: float = 20.0) -> str:
    kwargs: dict = {"capture_output": True, "text": True,
                    "encoding": "utf-8", "errors": "replace", "timeout": timeout}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(command, **kwargs)
    return (proc.stdout or "").strip()


def _powershell(script: str, timeout: float = 20.0) -> str:
    return _run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], timeout)


def _cpu_temp() -> float | None:
    def produce():
        if os.name != "nt":
            try:
                temps = psutil.sensors_temperatures() or {}
                for entries in temps.values():
                    for entry in entries:
                        if entry.current:
                            return round(float(entry.current), 1)
            except Exception:  # noqa: BLE001
                return None
            return None
        output = _powershell(
            "(Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature "
            "-ErrorAction Stop | Measure-Object -Property CurrentTemperature -Maximum).Maximum",
            timeout=12,
        )
        try:
            raw = float(output.strip().replace(",", "."))
        except (TypeError, ValueError):
            return None
        celsius = raw / 10.0 - 273.15
        if -40 < celsius < 150:
            return round(celsius, 1)
        return None

    return _cached("cpu_temp", 90.0, produce)


def _gpu_status() -> dict | None:
    def produce():
        if shutil.which("nvidia-smi") is None:
            return None
        output = _run(
            ["nvidia-smi", "--query-gpu=name,temperature.gpu,utilization.gpu,memory.used,memory.total",
             "--format=csv,noheader,nounits"],
            timeout=8,
        )
        line = (output or "").splitlines()[0] if output else ""
        parts = [part.strip() for part in line.split(",")]
        if len(parts) < 5:
            return None
        return {
            "name": parts[0],
            "temp": float(parts[1]),
            "util": float(parts[2]),
            "memory_used_mb": float(parts[3]),
            "memory_total_mb": float(parts[4]),
        }

    return _cached("gpu", 12.0, produce)


def quick_temps() -> dict:
    """Gozcu icin hizli sicaklik/kullanim ozeti."""
    memory = psutil.virtual_memory()
    gpu = _gpu_status() or {}
    return {
        "cpu_temp": _cpu_temp(),
        "gpu_temp": gpu.get("temp"),
        "gpu_util": gpu.get("util"),
        "ram_percent": round(memory.percent, 1),
        "ram_used_mb": round(memory.used / (1024 * 1024), 1),
        "ram_total_mb": round(memory.total / (1024 * 1024), 1),
    }


def quick_status() -> dict:
    """Dashboard HUD icin agir sorgular olmadan anlik durum."""
    memory = psutil.virtual_memory()
    gpu = _gpu_status() or {}
    return {
        "cpu_percent": psutil.cpu_percent(interval=None),
        "ram_percent": round(memory.percent, 1),
        "ram_used_mb": round(memory.used / (1024 * 1024), 1),
        "ram_total_mb": round(memory.total / (1024 * 1024), 1),
        "cpu_temp": _cpu_temp(),
        "gpu": gpu or None,
        "time": time.strftime("%H:%M:%S"),
    }


def windows_update_pending() -> int | None:
    def produce():
        script = (
            "$s=New-Object -ComObject Microsoft.Update.Session;"
            "$r=$s.CreateUpdateSearcher().Search('IsInstalled=0 and IsHidden=0');"
            "$r.Updates.Count"
        )
        output = _powershell(script, timeout=30)
        try:
            return int(output.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return None

    return _cached("windows_update", 1800.0, produce)


def _extract_texts(payload: str) -> list[str]:
    if not payload:
        return []
    texts = re.findall(r"<text[^>]*>(.*?)</text>", payload, flags=re.DOTALL | re.IGNORECASE)
    if not texts:
        texts = re.findall(r"<body[^>]*>(.*?)</body>", payload, flags=re.DOTALL | re.IGNORECASE)
    cleaned = []
    for text in texts:
        value = re.sub(r"<[^>]+>", " ", text)
        value = html.unescape(value).strip()
        value = re.sub(r"\s+", " ", value)
        if value and value not in cleaned:
            cleaned.append(value[:180])
    return cleaned


def recent_notifications(limit: int = 5) -> list[str]:
    """Windows bildirim merkezindeki son bildirimleri (best-effort) okur."""
    def produce():
        base = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Windows" / "Notifications"
        database = base / "wpndatabase.db"
        if not database.is_file():
            return []
        temp_path = Path(tempfile.gettempdir()) / f"jarvis_wpn_{int(time.time())}.db"
        try:
            shutil.copy2(database, temp_path)
            conn = sqlite3.connect(str(temp_path), timeout=5.0)
            try:
                rows = conn.execute(
                    "SELECT Payload FROM Notification ORDER BY Id DESC LIMIT 40"
                ).fetchall()
            finally:
                conn.close()
        except Exception as exc:  # noqa: BLE001
            log.debug("Bildirim veritabani okunamadi: %s", exc)
            return []
        finally:
            try:
                temp_path.unlink()
            except OSError:
                pass
        found: list[str] = []
        for (payload,) in rows:
            for text in _extract_texts(payload or ""):
                if text not in found:
                    found.append(text)
                if len(found) >= limit:
                    return found[:limit]
        return found[:limit]

    return _cached("notifications", 120.0, produce) or []


def sistem_sagligi(detay: bool = False, bildirimler: bool = False) -> dict:
    """Tool: sistem sagligi ozeti/detayi (+ opsiyonel bildirimler)."""
    memory = psutil.virtual_memory()
    cpu = psutil.cpu_percent(interval=0.3)
    cpu_temp = _cpu_temp()
    gpu = _gpu_status()
    pending = windows_update_pending()
    data = {
        "cpu_percent": cpu,
        "ram_percent": round(memory.percent, 1),
        "ram_used_mb": round(memory.used / (1024 * 1024), 1),
        "ram_total_mb": round(memory.total / (1024 * 1024), 1),
        "cpu_temp": cpu_temp,
        "gpu": gpu,
        "windows_update_pending": pending,
    }
    if detay:
        parts = [f"CPU %{cpu:.0f}", f"RAM %{memory.percent:.0f} "
                 f"({memory.used / (1024**3):.1f}/{memory.total / (1024**3):.1f} GB)"]
        parts.append(f"CPU sicaklik {cpu_temp}C" if cpu_temp is not None else "CPU sicaklik okunamadi")
        if gpu:
            parts.append(f"GPU {gpu['name']} {gpu['temp']:.0f}C, %{gpu['util']:.0f}, "
                         f"VRAM {gpu['memory_used_mb']:.0f}/{gpu['memory_total_mb']:.0f} MB")
        else:
            parts.append("GPU sicakligi okunamadi (nvidia-smi yok)")
        if pending is not None:
            parts.append(f"Bekleyen Windows Update: {pending}")
        summary = "; ".join(parts) + "."
    else:
        hot = max([value for value in (cpu_temp, (gpu or {}).get("temp")) if value is not None],
                  default=None)
        if hot is None:
            summary = (f"Sicakliklar okunamadi efendim; CPU %{cpu:.0f}, "
                       f"RAM %{memory.percent:.0f}.")
        elif hot >= 85:
            summary = (f"Dikkat efendim, sicaklik yuksek: {hot:.0f}C. "
                       f"CPU %{cpu:.0f}, RAM %{memory.percent:.0f}.")
        else:
            summary = (f"Sicakliklar ideal seviyede efendim ({hot:.0f}C). "
                       f"CPU %{cpu:.0f}, RAM %{memory.percent:.0f}.")
        if pending:
            summary += f" {pending} bekleyen Windows Update var."
    result = {"success": True, "summary": summary, "data": data}
    if bildirimler:
        notes = recent_notifications(6)
        result["notifications"] = notes
        if notes:
            summary += " Son bildirimler: " + " | ".join(notes[:3])
            result["summary"] = summary
    return result
