"""tunnel_manager — cloudflared quick tunnel'i arka planda otomatik yonetir.

Davranis:
  - `cloudflared tunnel --url http://127.0.0.1:<port>` sürecini **CMD penceresi
    gostermeden** (CREATE_NO_WINDOW) baslatir.
  - stdout/stderr akisindan `https://*.trycloudflare.com` adresini yakalar;
    `settings.public_base_url` degerini ve `.env` icindeki `PUBLIC_TUNNEL_URL`
    satirini otomatik gunceller (atomik yazim).
  - Sürec beklenmedik sekilde kapanirsa 5 saniye sonra yeniden baslatir.
  - `stop()` ile süreci (ve varsa cocuklarini) temiz kapatir; yetim sürec birakmaz.
  - cloudflared kurulu degilse servisi cokertmez; 60 saniyede bir yeniden dener.

Harici bagimlilik yoktur (yalnizca standart kutuphane).
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

from config import BASE_DIR, settings

log = logging.getLogger("jarvis.tunnel")

RESTART_DELAY = 5.0
MISSING_RETRY = 60.0
URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com", re.IGNORECASE)
ENV_PATH = BASE_DIR / ".env"
_ENV_RE = re.compile(r"(?m)^\s*PUBLIC_TUNNEL_URL\s*=.*$")


def _find_binary() -> str | None:
    """cloudflared.exe'yi PATH + yaygin kurulum konumlarinda arar.

    winget bazen PATH'i mevcut süreclere yansitmaz; bu yuzden bilinen yollar
    da taranir. `CLOUDFLARED_PATH` ortam degiskeni her seyi ezer.
    """
    override = (os.environ.get("CLOUDFLARED_PATH") or "").strip().strip('"')
    if override and Path(override).is_file():
        return override
    found = shutil.which("cloudflared") or shutil.which("cloudflared.exe")
    if found:
        return found
    candidates = [
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "cloudflared" / "cloudflared.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "cloudflared" / "cloudflared.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links" / "cloudflared.exe",
        Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "chocolatey" / "bin" / "cloudflared.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    winget_root = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    try:
        if winget_root.is_dir():
            matches = list(winget_root.glob("Cloudflare.cloudflared_*/*/cloudflared.exe"))
            if not matches:
                matches = list(winget_root.glob("Cloudflare.cloudflared_*/cloudflared.exe"))
            if matches:
                return str(matches[0])
    except OSError:
        pass
    return None


class TunnelManager:
    def __init__(self) -> None:
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._proc: subprocess.Popen | None = None
        self._url = (settings.public_base_url or "").strip()
        self._last_error = ""

    # --- Durum -------------------------------------------------------------
    def info(self) -> dict:
        with self._lock:
            proc = self._proc
            running = bool(proc and proc.poll() is None)
            return {"url": self._url, "running": running,
                    "last_error": self._last_error}

    def current_url(self) -> str:
        return self._url

    # --- Yasam dongusu -----------------------------------------------------
    def start(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._supervise,
                                            name="jarvis-tunnel", daemon=True)
            self._thread.start()
        log.info("Tunnel yoneticisi baslatildi.")

    def stop(self, timeout: float = 10.0) -> None:
        self._stop.set()
        self._terminate_process()
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=timeout)
        with self._lock:
            self._thread = None
            self._proc = None
        log.info("Tunnel yoneticisi durduruldu.")

    # --- Ic isler ----------------------------------------------------------
    def _terminate_process(self) -> None:
        with self._lock:
            proc = self._proc
        if proc is None or proc.poll() is not None:
            return
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            try:
                proc.kill()
                proc.wait(timeout=3)
            except Exception:  # noqa: BLE001
                pass

    def _publish_url(self, url: str) -> None:
        url = url.rstrip("/")
        with self._lock:
            if url == self._url:
                return
            self._url = url
            self._last_error = ""
        settings.public_base_url = url
        try:
            _persist_env(url)
            log.info("Yeni tunnel adresi: %s (.env guncellendi)", url)
        except OSError as exc:
            log.warning("Tunnel adresi .env'e yazilamadi: %s", exc)

    def _supervise(self) -> None:
        while not self._stop.is_set():
            binary = _find_binary()
            if not binary:
                self._last_error = "cloudflared bulunamadi (PATH/Program Files)"
                log.warning("cloudflared bulunamadi; 60 sn sonra tekrar denenecek. "
                            "Kurulum: winget install --id Cloudflare.cloudflared "
                            "veya .env'de CLOUDFLARED_PATH ayarla.")
                if self._stop.wait(MISSING_RETRY):
                    break
                continue
            log.debug("cloudflared yolu: %s", binary)

            command = [binary, "tunnel", "--url",
                       f"http://127.0.0.1:{settings.dashboard_port}", "--no-autoupdate"]
            kwargs: dict = {
                "stdout": subprocess.PIPE,
                "stderr": subprocess.STDOUT,
                "stdin": subprocess.DEVNULL,
                "text": True, "encoding": "utf-8", "errors": "replace",
                "bufsize": 1,
            }
            if os.name == "nt":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            try:
                proc = subprocess.Popen(command, **kwargs)
            except Exception as exc:  # noqa: BLE001
                self._last_error = f"baslatilamadi: {exc}"
                log.warning("cloudflared baslatilamadi: %s", exc)
                if self._stop.wait(RESTART_DELAY):
                    break
                continue

            with self._lock:
                self._proc = proc
            self._last_error = ""
            log.info("cloudflared basladi (PID %s).", proc.pid)
            published_this_process = False

            try:
                if proc.stdout is not None:
                    for raw_line in iter(proc.stdout.readline, ""):
                        if self._stop.is_set():
                            break
                        line = raw_line.strip()
                        if not line:
                            continue
                        match = URL_RE.search(line)
                        if match:
                            candidate = match.group(0).rstrip("/")
                            if not published_this_process:
                                # Ilk gecerli adres hemen yayinlanir; Cloudflare
                                # bazen ayni akista eski/olu bir adres de basar,
                                # sonraki kopyalar yok sayilir.
                                self._publish_url(candidate)
                                published_this_process = True
                            else:
                                log.debug("Ek tunnel adresi yok sayildi: %s", candidate)
                        else:
                            log.debug("cloudflared: %s", line[:300])
            except Exception as exc:  # noqa: BLE001
                self._last_error = f"cikti okunamadi: {exc}"
                log.debug("cloudflared cikti hatasi: %s", exc)
            finally:
                try:
                    if proc.stdout is not None:
                        proc.stdout.close()
                except Exception:  # noqa: BLE001
                    pass

            with self._lock:
                self._proc = None
            if self._stop.is_set():
                break
            exit_code = proc.poll()
            self._last_error = f"cloudflared kapandi (kod {exit_code})"
            log.warning("cloudflared kapandi (kod=%s); %.0f sn sonra yeniden "
                        "baslatilacak.", exit_code, RESTART_DELAY)
            if self._stop.wait(RESTART_DELAY):
                break

        self._terminate_process()


def _persist_env(url: str) -> None:
    """`.env` icindeki PUBLIC_TUNNEL_URL satirini atomik olarak gunceller."""
    if not ENV_PATH.is_file():
        return
    text = ENV_PATH.read_text(encoding="utf-8")
    line = f"PUBLIC_TUNNEL_URL={url}"
    if _ENV_RE.search(text):
        updated = _ENV_RE.sub(line, text, count=1)
    else:
        updated = text.rstrip("\n") + "\n\n" + line + "\n"
    if updated == text:
        return
    temp_path = ENV_PATH.with_name(ENV_PATH.name + ".tmp")
    temp_path.write_text(updated, encoding="utf-8")
    os.replace(temp_path, ENV_PATH)


_manager = TunnelManager()


def start() -> None:
    """run.py acilisinda cagrilir."""
    _manager.start()


def stop() -> None:
    """run.py kapanirken cagrilir."""
    _manager.stop()


def info() -> dict:
    return _manager.info()


def current_url() -> str:
    return _manager.current_url()
