"""browser_session — kalici Playwright oturumu (tek arka plan thread'i).

Playwright'in senkron API'si thread'e baglidir; bu yuzden tum tarayici
islemleri tek bir daemon thread'de (kuyruk uzerinden) calistirilir. Boylece
tool cagrilari hangi worker thread'den gelirse gelsin guvenlidir.

- Chrome kuruluysa `channel="chrome"` ile kullanilir (indirme gerekmez).
- Oturum `data/browser_profile` altinda kalicidir; cerezler/girisler korunur.
- Sunucu kapanirken `shutdown()` cagrilir (run.py finally + atexit).
"""
from __future__ import annotations

import atexit
import concurrent.futures
import logging
import queue
import re
import threading
from pathlib import Path
from urllib.parse import quote_plus

from config import settings

log = logging.getLogger("jarvis.browser")

_SEARCH_URLS = {
    "youtube": "https://www.youtube.com/results?search_query={q}",
    "youtu": "https://www.youtube.com/results?search_query={q}",
    "google": "https://www.google.com/search?q={q}",
    "bing": "https://www.bing.com/search?q={q}",
    "duckduckgo": "https://duckduckgo.com/?q={q}",
    "ddg": "https://duckduckgo.com/?q={q}",
    "yandex": "https://yandex.com/search/?text={q}",
}


def _clean_url(raw: str) -> str:
    url = (raw or "").strip().strip('"').strip("'")
    if not url:
        return ""
    if url.startswith("//"):
        url = "https:" + url
    if not re.match(r"^https?://", url, re.IGNORECASE):
        url = "https://" + url
    return url


class _BrowserWorker:
    def __init__(self) -> None:
        self._queue: queue.Queue = queue.Queue()
        self._thread = threading.Thread(target=self._loop, name="jarvis-browser",
                                        daemon=True)
        self._pw = None
        self._context = None
        self._page = None
        self._thread.start()

    # --- thread dongusu ---------------------------------------------------
    def _loop(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                self._close()
                return
            func, args, future = item
            try:
                future.set_result(func(*args))
            except BaseException as exc:  # noqa: BLE001
                try:
                    future.set_exception(exc)
                except Exception:  # noqa: BLE001
                    pass

    def submit(self, func, *args, timeout: float = 120.0):
        future: concurrent.futures.Future = concurrent.futures.Future()
        self._queue.put((func, args, future))
        return future.result(timeout=timeout)

    # --- tarayici yasam dongusu ------------------------------------------
    def ensure(self):
        try:
            if self._context is not None:
                pages = [p for p in self._context.pages if not p.is_closed()]
                if self._page is None or self._page.is_closed():
                    self._page = pages[0] if pages else self._context.new_page()
                return self._page
        except Exception:  # noqa: BLE001 — kapanmis olabilir; yeniden baslat
            self._context = None
            self._page = None

        from playwright.sync_api import sync_playwright

        if self._pw is None:
            self._pw = sync_playwright().start()
        profile = settings.data_dir / "browser_profile"
        try:
            profile.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        kwargs = {"headless": False, "no_viewport": True}
        try:
            self._context = self._pw.chromium.launch_persistent_context(
                str(profile), channel="chrome", **kwargs)
        except Exception as exc:  # noqa: BLE001
            log.warning("Chrome kanali acilamadi (%s); paketlenmis Chromium "
                        "deneniyor (gerekirse: playwright install chromium).", exc)
            self._context = self._pw.chromium.launch_persistent_context(
                str(profile), **kwargs)
        pages = self._context.pages
        self._page = pages[0] if pages else self._context.new_page()
        log.info("Tarayici oturumu acildi (profil: %s).", profile)
        return self._page

    def _close(self) -> None:
        try:
            if self._context is not None:
                self._context.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            if self._pw is not None:
                self._pw.stop()
        except Exception:  # noqa: BLE001
            pass
        self._context = None
        self._pw = None
        self._page = None

    def shutdown(self) -> None:
        try:
            self._queue.put(None, timeout=2)
        except Exception:  # noqa: BLE001
            pass
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=5)


def _dispatch(worker: _BrowserWorker, action: str, params: dict) -> dict:
    page = worker.ensure()
    context = worker._context
    action = (action or "").strip().lower()

    if action in ("ac", "goto", "navigate"):
        url = _clean_url(params.get("url", ""))
        if not url:
            return {"success": False, "error": "Acilacak URL gerekli."}
        resp = page.goto(url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(400)
        return {"success": True, "url": page.url, "title": page.title(),
                "status": resp.status if resp else None,
                "message": f"Sayfa acildi: {page.title() or page.url}"}

    if action == "ara":
        site = (params.get("site") or "").strip().lower()
        query = (params.get("sorgu") or params.get("metin") or "").strip()
        if not query:
            return {"success": False, "error": "Arama metni (sorgu) gerekli."}
        template = None
        for key, value in _SEARCH_URLS.items():
            if key in site:
                template = value
                break
        if template:
            url = template.format(q=quote_plus(query))
        elif site.startswith("http"):
            url = site
        else:
            url = _SEARCH_URLS["google"].format(q=quote_plus(query))
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(800)
        opened = ""
        if params.get("ilk_sonuc") and "youtube" in site:
            try:
                link = page.locator("a[href*='/watch']").first.get_attribute("href")
                if link:
                    page.goto(link if link.startswith("http") else
                              "https://www.youtube.com" + link,
                              wait_until="domcontentloaded", timeout=30000)
                    page.wait_for_timeout(500)
                    opened = " (ilk video acildi)"
            except Exception:  # noqa: BLE001
                pass
        return {"success": True, "url": page.url, "title": page.title(),
                "message": f"'{query}' arandi{opened}: {page.title() or page.url}"}

    if action == "tikla":
        selector = (params.get("secici") or "").strip()
        text = (params.get("metin") or "").strip()
        x, y = params.get("x"), params.get("y")
        if selector:
            page.locator(selector).first.click(timeout=15000)
            detail = f"secici={selector}"
        elif text:
            page.get_by_text(text, exact=False).first.click(timeout=15000)
            detail = f"metin={text!r}"
        elif x is not None and y is not None:
            page.mouse.click(int(x), int(y))
            detail = f"({x},{y})"
        else:
            return {"success": False, "error": "secici, metin veya x/y gerekli."}
        page.wait_for_timeout(600)
        return {"success": True, "url": page.url, "title": page.title(),
                "message": f"Tiklandi ({detail})."}

    if action == "yaz":
        value = str(params.get("metin") or "")
        selector = (params.get("secici") or "").strip()
        label = (params.get("etiket") or "").strip()
        placeholder = (params.get("placeholder") or "").strip()
        if not value:
            return {"success": False, "error": "Yazilacak metin gerekli."}
        target = None
        if selector:
            target = page.locator(selector).first
        elif label:
            target = page.get_by_label(label).first
        elif placeholder:
            target = page.get_by_placeholder(placeholder).first
        if target is not None:
            target.fill(value, timeout=15000)
        else:
            page.keyboard.insert_text(value)
        if params.get("enter"):
            page.keyboard.press("Enter")
            page.wait_for_timeout(600)
        return {"success": True, "url": page.url, "title": page.title(),
                "message": "Metin yazildi." + (" Enter'a basildi." if params.get("enter") else "")}

    if action == "oku":
        try:
            max_chars = max(500, min(int(params.get("max_chars") or 8000), 30000))
        except (TypeError, ValueError):
            max_chars = 8000
        text = page.inner_text("body")
        return {"success": True, "url": page.url, "title": page.title(),
                "chars": len(text), "truncated": len(text) > max_chars,
                "text": text[:max_chars],
                "message": "Sayfa metni okundu. Icerigi kullaniciya gore ozetle."}

    if action == "baslik":
        return {"success": True, "url": page.url, "title": page.title(),
                "message": f"{page.title()} - {page.url}"}

    if action == "sekmeler":
        tabs = []
        pages = context.pages
        for index, tab in enumerate(pages):
            try:
                tabs.append({"index": index, "url": tab.url, "title": tab.title(),
                             "active": tab == worker._page})
            except Exception:  # noqa: BLE001
                continue
        return {"success": True, "tabs": tabs,
                "message": f"{len(tabs)} sekme acik."}

    if action == "yeni_sekme":
        new_page = context.new_page()
        worker._page = new_page
        url = _clean_url(params.get("url", ""))
        if url:
            new_page.goto(url, wait_until="domcontentloaded", timeout=30000)
        return {"success": True, "url": new_page.url, "title": new_page.title(),
                "message": "Yeni sekme acildi."}

    if action in ("sekme_sec", "sekme_kapat"):
        try:
            index = int(params.get("index") or 0)
        except (TypeError, ValueError):
            index = 0
        pages = context.pages
        if not (0 <= index < len(pages)):
            return {"success": False, "error": f"Gecersiz sekme index: {index}"}
        target = pages[index]
        if action == "sekme_sec":
            target.bring_to_front()
            worker._page = target
            return {"success": True, "url": target.url, "title": target.title(),
                    "message": f"Sekme {index} secildi."}
        target.close()
        pages = [p for p in context.pages if not p.is_closed()]
        worker._page = pages[0] if pages else context.new_page()
        return {"success": True, "message": f"Sekme {index} kapatildi."}

    if action in ("geri", "ileri", "yenile"):
        if action == "geri":
            page.go_back(wait_until="domcontentloaded", timeout=30000)
        elif action == "ileri":
            page.go_forward(wait_until="domcontentloaded", timeout=30000)
        else:
            page.reload(wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(400)
        return {"success": True, "url": page.url, "title": page.title(),
                "message": f"{action} yapildi."}

    if action in ("ekran", "ekran_goruntusu"):
        out_dir = settings.data_dir / "screenshots"
        out_dir.mkdir(parents=True, exist_ok=True)
        from datetime import datetime

        path = out_dir / f"tarayici_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        page.screenshot(path=str(path), full_page=False)
        return {"success": True, "file_to_send": str(path), "url": page.url,
                "title": page.title(),
                "message": "Tarayici ekran goruntusu alindi."}

    if action in ("kapat", "close"):
        worker._close()
        return {"success": True, "message": "Tarayici kapatildi."}

    return {"success": False,
            "error": f"Bilinmeyen islem: {action}. Gecerli: ac, ara, tikla, yaz, "
                     "oku, baslik, sekmeler, yeni_sekme, sekme_sec, sekme_kapat, "
                     "geri, ileri, yenile, ekran, kapat"}


_worker: _BrowserWorker | None = None
_lock = threading.Lock()


def get_worker() -> _BrowserWorker:
    global _worker
    with _lock:
        if _worker is None:
            _worker = _BrowserWorker()
        return _worker


def run_action(action: str, params: dict) -> dict:
    worker = get_worker()
    return worker.submit(_dispatch, worker, action, params or {})


def shutdown() -> None:
    global _worker
    with _lock:
        worker = _worker
        _worker = None
    if worker is not None:
        worker.shutdown()


atexit.register(shutdown)
