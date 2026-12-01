"""network_tools — ag ve baglanti teshis araci.

Tek tool: ag_araci(islem=...)
  ip       -> yerel IP, genel (public) IP, hostname, varsayilan ag gecidi
  ping     -> hedefe ping atar; kayip %, min/ortalama/maks gecikme
  hiz      -> indirme hizi testi (Mbps) [ucretsiz, API anahtari yok]
  site     -> bir sitenin/sunucunun acilip acilmadigini ve yanit suresini kontrol eder
  cihazlar -> yerel agda gorunen cihazlari ARP tablosundan listeler

Yonetici izni gerekmez. Tum agir cagrilar zaman asimlidir; hata durumunda
anlasilir mesaj doner, servisi cokertmez.
"""
from __future__ import annotations

import logging
import os
import re
import socket
import subprocess
import time

log = logging.getLogger("jarvis.network")

REQUEST_TIMEOUT = 12
MAX_SPEED_SECONDS = 20.0

AG_ARACI_SCHEMA = {
    "name": "ag_araci",
    "description": (
        "Ag ve baglanti teshisi yapar. islem: "
        "ip (yerel + genel IP, gateway), "
        "ping (hedefe gecikme/kayip testi; hedef bos ise 8.8.8.8), "
        "hiz (indirme hizi Mbps), "
        "site (bir URL'nin acilip acilmadigini ve yanit suresini kontrol eder; "
        "hedef=URL), "
        "cihazlar (yerel agdaki cihazlari listeler). "
        "Kullanici 'internet niye yavas', 'ip adresim ne', 'site coktu mu', "
        "'modeme kimler bagli' gibi sordugunda kullan."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "islem": {
                "type": "string",
                "enum": ["ip", "ping", "hiz", "site", "cihazlar"],
                "description": "Yapilacak ag islemi.",
            },
            "hedef": {
                "type": "string",
                "description": "ping icin host (orn. 8.8.8.8, google.com) veya site icin URL.",
            },
            "adet": {
                "type": "integer",
                "description": "ping paket sayisi (varsayilan 4, en fazla 10).",
            },
        },
        "required": ["islem"],
    },
}


def _run(command: list[str], timeout: float = 15.0) -> str:
    kwargs: dict = {"capture_output": True, "text": True, "errors": "replace",
                    "timeout": timeout}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(command, **kwargs)
    return proc.stdout or ""


def _local_ip() -> str:
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
        finally:
            sock.close()
    except Exception:  # noqa: BLE001
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:  # noqa: BLE001
            return ""


def _public_ip() -> str:
    import requests

    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    endpoints = (
        ("https://api.ipify.org?format=json", "json", "ip"),
        ("https://ifconfig.me/ip", "text", None),
        ("https://icanhazip.com", "text", None),
        ("https://ipinfo.io/ip", "text", None),
    )
    for url, kind, key in endpoints:
        try:
            resp = requests.get(url, headers=headers, timeout=8)
            if resp.status_code != 200:
                continue
            if kind == "json":
                value = (resp.json() or {}).get(key or "ip", "")
            else:
                value = resp.text
            value = (value or "").strip()
            if re.match(r"^\d{1,3}(?:\.\d{1,3}){3}$", value):
                return value
        except Exception:  # noqa: BLE001
            continue
    return ""


def _gateway() -> str:
    try:
        if os.name == "nt":
            out = _run(["ipconfig"], timeout=10)
        else:
            out = _run(["ip", "route"], timeout=8)
    except Exception:  # noqa: BLE001
        return ""
    pattern = (r"(?:Default Gateway|Varsay\w* A\w* Ge\w*idi|Gateway)"
               r"[ .:]*([0-9]{1,3}(?:\.[0-9]{1,3}){3})")
    match = re.search(pattern, out, re.IGNORECASE)
    if match:
        return match.group(1)
    if os.name != "nt":
        match = re.search(r"default via ([0-9.]+)", out)
        if match:
            return match.group(1)
    return ""


def _ip_info() -> dict:
    local = _local_ip()
    public = _public_ip()
    gateway = _gateway()
    try:
        hostname = socket.gethostname()
    except Exception:  # noqa: BLE001
        hostname = ""
    parts = []
    if local:
        parts.append(f"Yerel IP: {local}")
    if public:
        parts.append(f"Genel IP: {public}")
    if gateway:
        parts.append(f"Gateway: {gateway}")
    if hostname:
        parts.append(f"Bilgisayar: {hostname}")
    return {
        "success": bool(local or public),
        "local_ip": local,
        "public_ip": public,
        "gateway": gateway,
        "hostname": hostname,
        "summary": " | ".join(parts) if parts else "IP bilgisi alinamadi.",
    }


def _ping(hedef: str, adet: int) -> dict:
    target = (hedef or "8.8.8.8").strip()
    target = target.replace("http://", "").replace("https://", "").split("/")[0]
    try:
        adet = max(1, min(int(adet or 4), 10))
    except (TypeError, ValueError):
        adet = 4
    flag = "-n" if os.name == "nt" else "-c"
    try:
        out = _run(["ping", flag, str(adet), target], timeout=adet * 3 + 8)
    except subprocess.TimeoutExpired:
        return {"success": False, "target": target,
                "error": "Ping zaman asimina ugradi (hedef yanit vermiyor olabilir)."}
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "target": target, "error": f"Ping calistirilamadi: {exc}"}

    loss_match = re.search(r"(\d+)\s*%", out)
    loss = int(loss_match.group(1)) if loss_match else None
    recv_match = re.search(r"(?:Received|Al.nan)\s*=\s*(\d+)", out, re.IGNORECASE)
    received = int(recv_match.group(1)) if recv_match else None

    def _ms(label: str):
        match = re.search(label + r"\s*=\s*(\d+)\s*ms", out, re.IGNORECASE)
        return int(match.group(1)) if match else None

    avg = _ms(r"(?:Average|Ortalama)")
    low = _ms(r"(?:Minimum|En Az)")
    high = _ms(r"(?:Maximum|En Çok|En Cok)")
    if avg is None:
        rtts = [int(value) for value in re.findall(r"[=<]\s*(\d+)\s*ms", out)]
        if rtts:
            low = min(rtts)
            high = max(rtts)
            avg = int(round(sum(rtts) / len(rtts)))

    reachable = bool(received) if received is not None else (avg is not None)
    if loss is not None and loss >= 100:
        reachable = False
    if reachable:
        summary = f"{target} erisilebilir"
        if avg is not None:
            summary += f" · ortalama {avg} ms"
        if low is not None and high is not None:
            summary += f" (min {low} / maks {high})"
        if loss is not None:
            summary += f" · kayip %{loss}"
    else:
        summary = f"{target} yanit vermiyor (kayip %{loss if loss is not None else '?'})."
    return {
        "success": reachable,
        "target": target,
        "packets": adet,
        "received": received,
        "loss_percent": loss,
        "min_ms": low,
        "avg_ms": avg,
        "max_ms": high,
        "summary": summary,
        "raw": out.strip()[-600:],
    }


def _speed() -> dict:
    import requests

    urls = (
        "https://speed.cloudflare.com/__down?bytes=10000000",
        "https://proof.ovh.net/files/10Mb.dat",
        "https://download.thinkbroadband.com/10MB.zip",
    )
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    last_error = ""
    for url in urls:
        started = time.monotonic()
        total = 0
        try:
            with requests.get(url, headers=headers, stream=True, timeout=25) as resp:
                if resp.status_code not in (200, 206):
                    last_error = f"HTTP {resp.status_code}"
                    continue
                for chunk in resp.iter_content(chunk_size=65536):
                    if chunk:
                        total += len(chunk)
                    if time.monotonic() - started > MAX_SPEED_SECONDS:
                        break
            elapsed = max(time.monotonic() - started, 0.001)
            if total <= 0:
                last_error = "veri alinamadi"
                continue
            mbps = (total * 8.0) / elapsed / 1_000_000.0
            return {
                "success": True,
                "mbps": round(mbps, 2),
                "bytes": total,
                "seconds": round(elapsed, 2),
                "source": url,
                "summary": (f"Indirme hizi yaklasik {mbps:.1f} Mbps "
                            f"({total / 1024 / 1024:.1f} MB / {elapsed:.1f} sn)."),
            }
        except Exception as exc:  # noqa: BLE001
            last_error = str(exc)
            continue
    return {"success": False,
            "error": f"Hiz testi yapilamadi ({last_error or 'ag erisimi yok'})."}


def _site(hedef: str) -> dict:
    import requests

    url = (hedef or "").strip()
    if not url:
        return {"success": False, "error": "site icin bir URL/adres ver."}
    if not re.match(r"^https?://", url, re.IGNORECASE):
        url = "https://" + url
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    started = time.monotonic()
    try:
        resp = requests.get(url, headers=headers, timeout=REQUEST_TIMEOUT,
                            allow_redirects=True, stream=True)
        elapsed_ms = int((time.monotonic() - started) * 1000)
        status = int(resp.status_code)
        final_url = resp.url
        try:
            resp.close()
        except Exception:  # noqa: BLE001
            pass
        reachable = status < 500
        summary = (f"{final_url} · HTTP {status} · {elapsed_ms} ms"
                   + ("" if reachable else " (sunucu hatasi)"))
        return {
            "success": reachable,
            "url": url,
            "final_url": final_url,
            "status": status,
            "response_ms": elapsed_ms,
            "reachable": reachable,
            "summary": summary if reachable else f"{url} sorunlu gorunuyor: {summary}",
        }
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "url": url,
                "reachable": False,
                "error": f"{url} acilamadi: {exc}",
                "summary": f"{url} cevap vermiyor ({exc})."}


def _lan_devices() -> dict:
    try:
        out = _run(["arp", "-a"], timeout=12) if os.name == "nt" else _run(["arp", "-n"], timeout=12)
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"ARP tablosu okunamadi: {exc}"}

    pattern = re.compile(
        r"^\s*(\d{1,3}(?:\.\d{1,3}){3})\s+"
        r"([0-9a-fA-F]{2}(?:[-:][0-9a-fA-F]{2}){5})\s+([A-Za-z_]+)",
        re.MULTILINE,
    )
    devices: list[dict] = []
    seen: set[str] = set()
    own_ip = _local_ip()
    for ip, mac, kind in pattern.findall(out):
        if ip in seen:
            continue
        seen.add(ip)
        devices.append({
            "ip": ip,
            "mac": mac.replace(":", "-").upper(),
            "type": kind.lower(),
            "self": ip == own_ip,
        })
    devices.sort(key=lambda d: tuple(int(part) for part in d["ip"].split(".")))
    gateway = _gateway()
    for device in devices:
        if gateway and device["ip"] == gateway:
            device["gateway"] = True
    return {
        "success": bool(devices),
        "count": len(devices),
        "local_ip": own_ip,
        "gateway": gateway,
        "devices": devices[:60],
        "summary": (f"Yerel agda {len(devices)} cihaz gorunuyor (ARP tablosu)."
                    if devices else
                    "Yerel agda cihaz bulunamadi (ARP tablosu bos olabilir)."),
    }


def ag_araci(islem: str = "", hedef: str = "", adet: int = 4) -> dict:
    action = (islem or "").strip().lower()
    if not action:
        return {"success": False,
                "error": "islem gerekli: ip, ping, hiz, site, cihazlar"}
    if action in ("ip", "ip_adresi", "adres"):
        return _ip_info()
    if action == "ping":
        return _ping(hedef, adet)
    if action in ("hiz", "hiz_testi", "speed"):
        return _speed()
    if action in ("site", "site_kontrol", "erisim"):
        return _site(hedef)
    if action in ("cihazlar", "lan", "ag_tara", "cihaz"):
        return _lan_devices()
    return {"success": False,
            "error": f"Bilinmeyen islem: {islem}. Gecerli: ip, ping, hiz, site, cihazlar"}
