"""system_control — parlaklik, gece modu, Wi-Fi, Bluetooth, geri donusum,
pil raporu ve disk bilgisi (ekran kilidi HARIC).

Bazi islemler (Wi-Fi/Bluetooth) Windows'ta yonetici izni isteyebilir; bu durumda
temiz bir hata mesaji doner. Yonetici izni gerektirmeyenler sorunsuz calisir.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
from pathlib import Path

import psutil

from config import settings

log = logging.getLogger("jarvis.sysctl")

SISTEM_KONTROL_SCHEMA = {
    "name": "sistem_kontrolu",
    "description": (
        "Windows sistem ayarlarini kontrol eder. islem: parlaklik (deger 0-100), "
        "gece_modu (deger 'ac'/'kapat'/'degistir'), wifi (deger 'ac'/'kapat'), "
        "bluetooth (deger 'ac'/'kapat'), geri_donusum (cop kutusunu bosalt), "
        "pil_raporu (HTML rapor uretir), disk (disk kullanimi), wifi_durumu. "
        "Ekran kilitleme YAPMAZ."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "islem": {
                "type": "string",
                "enum": ["parlaklik", "gece_modu", "wifi", "bluetooth",
                         "geri_donusum", "pil_raporu", "disk", "wifi_durumu"],
                "description": "Yapilacak islem.",
            },
            "deger": {
                "type": "string",
                "description": "Isleme gore deger (parlaklik: 0-100; wifi/bluetooth/gece_modu: ac/kapat/degistir).",
            },
        },
        "required": ["islem"],
    },
}


def _ps(script: str, timeout: float = 25.0) -> tuple[int, str, str]:
    kwargs: dict = {"capture_output": True, "text": True,
                    "encoding": "utf-8", "errors": "replace", "timeout": timeout}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script], **kwargs)
    return proc.returncode, (proc.stdout or "").strip(), (proc.stderr or "").strip()


def _brightness(value: str) -> dict:
    try:
        level = max(0, min(100, int(value)))
    except (TypeError, ValueError):
        return {"success": False, "error": "Parlaklik 0-100 arasi sayi olmali."}
    code, out, err = _ps(
        "$b=Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorBrightnessMethods "
        f"-ErrorAction Stop; $b.WmiSetBrightness(1,{level}); 'OK'", timeout=15)
    if code != 0 or "OK" not in out:
        return {"success": False,
                "error": ("Parlaklik ayarlanamadi (masaustu monitorde desteklenmez "
                          "veya erisim yok). " + (err or out))[:400]}
    return {"success": True, "level": level,
            "message": f"Parlaklik %{level} yapildi."}


def _night_mode(value: str) -> dict:
    current_code, current_out, _ = _ps(
        "$p='HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize';"
        "(Get-ItemProperty -Path $p -Name AppsUseLightTheme).AppsUseLightTheme")
    try:
        current = int(current_out.strip())
    except (TypeError, ValueError):
        current = 1
    action = (value or "degistir").strip().lower()
    if action in ("ac", "aç", "on"):
        target = 0
    elif action in ("kapat", "off"):
        target = 1
    else:
        target = 0 if current == 1 else 1
    code, _out, err = _ps(
        "$p='HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize';"
        f"Set-ItemProperty -Path $p -Name AppsUseLightTheme -Value {target};"
        f"Set-ItemProperty -Path $p -Name SystemUsesLightTheme -Value {target}")
    if code != 0:
        return {"success": False, "error": f"Gece modu degistirilemedi: {err[:300]}"}
    return {"success": True, "dark": target == 0,
            "message": ("Gece modu acildi." if target == 0 else "Gece modu kapatildi.")}


def _adapter_name() -> str:
    _code, out, _err = _ps(
        "Get-NetAdapter -Physical -ErrorAction SilentlyContinue | "
        "Where-Object {$_.InterfaceDescription -match 'Wi-Fi|Wireless|Kablosuz'} | "
        "Select-Object -First 1 -ExpandProperty Name", timeout=12)
    return out.strip() or "Wi-Fi"


def _wifi(value: str) -> dict:
    action = (value or "").strip().lower()
    if action in ("durum", "status"):
        return _wifi_status()
    if action not in ("ac", "aç", "on", "kapat", "off"):
        return {"success": False, "error": "wifi icin deger 'ac' veya 'kapat' olmali."}
    name = _adapter_name()
    admin = "enabled" if action in ("ac", "aç", "on") else "disabled"
    code, out, err = _ps(f'netsh interface set interface name="{name}" admin={admin}', timeout=20)
    if code != 0:
        return {"success": False,
                "error": f"Wi-Fi degistirilemedi (yonetici izni gerekebilir): {err or out}"[:400]}
    return {"success": True, "adapter": name,
            "message": f"{name} {'acildi' if admin == 'enabled' else 'kapatildi'}."}


def _wifi_status() -> dict:
    code, out, err = _ps("netsh wlan show interfaces", timeout=15)
    if code != 0:
        return {"success": False, "error": f"Wi-Fi durumu okunamadi: {err[:300]}"}
    state = ""
    ssid = ""
    for line in out.splitlines():
        if ":" not in line:
            continue
        key, _, val = line.partition(":")
        key = key.strip().lower()
        if key in ("state", "durum"):
            state = val.strip()
        elif key in ("ssid",):
            ssid = val.strip()
    return {"success": True, "state": state or "bilinmiyor", "ssid": ssid,
            "message": f"Wi-Fi: {state or 'bilinmiyor'}"
                       + (f" ({ssid})" if ssid else "")}


def _bluetooth(value: str) -> dict:
    action = (value or "").strip().lower()
    if action in ("ac", "aç", "on"):
        verb = "Enable-PnpDevice"
        status = "Error"
    elif action in ("kapat", "off"):
        verb = "Disable-PnpDevice"
        status = "OK"
    else:
        return {"success": False, "error": "bluetooth icin deger 'ac' veya 'kapat' olmali."}
    script = (
        "$d=Get-PnpDevice -Class Bluetooth -ErrorAction SilentlyContinue | "
        f"Where-Object {{$_.Status -eq '{status}'}};"
        f"if(-not $d){{'NODEV'}} else {{$d | {verb} -Confirm:$false -ErrorAction Stop; 'OK'}}"
    )
    code, out, err = _ps(script, timeout=25)
    if "NODEV" in out:
        return {"success": False, "error": "Uygun Bluetooth cihazi bulunamadi."}
    if code != 0 or "OK" not in out:
        return {"success": False,
                "error": f"Bluetooth degistirilemedi (yonetici izni gerekebilir): {err or out}"[:400]}
    return {"success": True, "message": "Bluetooth " + ("acildi." if action in ("ac", "aç", "on") else "kapatildi.")}


def _empty_recycle() -> dict:
    code, out, err = _ps("Clear-RecycleBin -Force -ErrorAction Stop; 'OK'", timeout=30)
    if code != 0:
        return {"success": False, "error": f"Geri donusum kutusu bosaltilamadi: {err or out}"[:300]}
    return {"success": True, "message": "Geri donusum kutusu bosaltildi."}


def _battery_report() -> dict:
    out_dir = settings.data_dir / "reports"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "battery_report.html"
    code, out, err = _ps(f'powercfg /batteryreport /output "{path}"', timeout=30)
    if code != 0 or not path.is_file():
        return {"success": False, "error": f"Pil raporu olusturulamadi: {err or out}"[:300]}

    def _mwh(label: str) -> float | None:
        try:
            html = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        match = re.search(label + r"[\s\S]{0,300}?([\d.,]+)\s*mWh", html, re.IGNORECASE)
        if not match:
            return None
        try:
            return float(match.group(1).replace(",", ""))
        except ValueError:
            return None

    try:
        html = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        html = ""
    design = _mwh("DESIGN CAPACITY")
    full = _mwh("FULL CHARGE CAPACITY")
    cycles_match = re.search(r"CYCLE COUNT[\s\S]{0,200}?(\d+)", html, re.IGNORECASE)
    cycles = int(cycles_match.group(1)) if cycles_match else None
    health = round(full / design * 100.0, 1) if design and full else None

    result: dict = {"success": True, "file_to_send": str(path)}
    if health is not None:
        result.update({"design_mwh": design, "full_mwh": full,
                       "health_percent": health, "cycles": cycles})
        message = (f"Pil raporu hazir: saglik %{health} "
                   f"({full:.0f} mWh / {design:.0f} mWh)")
        if cycles is not None:
            message += f", {cycles} dongu"
        result["message"] = message + "."
        result["summary"] = message + "."
    else:
        result["message"] = "Pil raporu olusturuldu (kapasite degerleri okunamadi)."
    return result


def _disk() -> dict:
    try:
        usage = psutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\")
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"Disk bilgisi alinamadi: {exc}"}
    return {
        "success": True,
        "total_gb": round(usage.total / 1024**3, 1),
        "used_gb": round(usage.used / 1024**3, 1),
        "free_gb": round(usage.free / 1024**3, 1),
        "percent": usage.percent,
        "message": f"Disk %{usage.percent} dolu; {usage.free / 1024**3:.1f} GB bos.",
    }


def sistem_kontrolu(islem: str = "", deger: str = "") -> dict:
    action = (islem or "").strip().lower()
    if not action:
        return {"success": False,
                "error": ("islem gerekli: parlaklik, gece_modu, wifi, bluetooth, "
                          "geri_donusum, pil_raporu, disk, wifi_durumu")}
    handlers = {
        "parlaklik": lambda: _brightness(deger),
        "gece_modu": lambda: _night_mode(deger),
        "wifi": lambda: _wifi(deger),
        "bluetooth": lambda: _bluetooth(deger),
        "geri_donusum": _empty_recycle,
        "pil_raporu": _battery_report,
        "disk": _disk,
        "wifi_durumu": _wifi_status,
    }
    handler = handlers.get(action)
    if handler is None:
        return {"success": False,
                "error": f"Bilinmeyen islem: {islem}. Gecerli: {', '.join(handlers)}"}
    try:
        return handler()
    except Exception as exc:  # noqa: BLE001
        log.exception("Sistem kontrolu hatasi (%s): %s", action, exc)
        return {"success": False, "error": f"Islem basarisiz: {exc}"}
