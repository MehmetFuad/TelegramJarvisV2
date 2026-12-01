"""window_manager — pencere ve coklu monitor yonetimi (pywin32 / Win32 API).

Tek tool: pencere_yonet(islem=...)
  liste          -> gorunur pencereleri listeler (baslik, pid, konum, monitor, aktif)
  aktif          -> su an odaklanmis pencereyi doner
  odaklan        -> baslikla eslesen pencereyi one getirir
  kucult/buyut/geri_yukle -> ilgili pencereyi kucultur/buyutur/geri yukler
  yasla          -> pencereyi monitorun yarisina/ceyregine yaslar (sol/sag/...)
  tasi           -> pencereyi verilen (x, y) noktasina tasir
  boyutlandir    -> pencereyi verilen genislik/yukseklik yapar
  hepsini_kucult -> (filtre verilmezse) arka plandaki tum pencereleri kucultur

Eslesme: once tam baslik (buyuk/kucuk harf duyarsiz), sonra alt-dizgi. Birden
fazla eslesme varsa tahmin etmez; butonlarla secim ister (ambiguous formati).
Varsayilan olarak pencerenin bulundugu monitor kullanilir; monitor=1..N ile
belirli bir monitor secilebilir.
"""
from __future__ import annotations

import ctypes
import logging

log = logging.getLogger("jarvis.window_manager")

_SNAP_ALIASES = {
    "sol": "sol", "left": "sol",
    "sag": "sag", "sağ": "sag", "right": "sag",
    "ust": "ust", "üst": "ust", "top": "ust",
    "alt": "alt", "bottom": "alt",
    "sol_ust": "sol_ust", "sol-üst": "sol_ust", "top_left": "sol_ust",
    "sag_ust": "sag_ust", "sağ_üst": "sag_ust", "top_right": "sag_ust",
    "sol_alt": "sol_alt", "bottom_left": "sol_alt",
    "sag_alt": "sag_alt", "sağ_alt": "sag_alt", "bottom_right": "sag_alt",
    "tam": "tam", "full": "tam", "maximize": "tam", "tam_ekran": "tam",
    "orta": "orta", "center": "orta", "centre": "orta",
}

_SKIP_CLASSES = {"progman", "workerw", "shell_traywnd"}
_SKIP_TITLES = {"jarvis hud"}

PENCERE_YONET_SCHEMA = {
    "name": "pencere_yonet",
    "description": (
        "Acik pencereleri ve coklu monitorleri yonetir. islem secenekleri: "
        "liste (pencereleri goster), aktif (odaklanan pencere), odaklan, kucult, "
        "buyut, geri_yukle, yasla (pencereyi ekranin sol/sag/ust/alt yarisina veya "
        "ceyregine yasla), tasi (x,y), boyutlandir (genislik,yukseklik), "
        "hepsini_kucult (arka plandaki pencereleri kucult). Ornekler: "
        "'Chrome'u sol ekrana, VS Code'u sag ekrana yasla', 'her seyi kucult', "
        "'su an hangi pencere acik'. baslik eslesmesi kismi yazimla calisir."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "islem": {
                "type": "string",
                "enum": ["liste", "aktif", "odaklan", "kucult", "buyut",
                         "geri_yukle", "yasla", "tasi", "boyutlandir",
                         "hepsini_kucult"],
                "description": "Yapilacak pencere islemi.",
            },
            "baslik": {
                "type": "string",
                "description": "Pencere basligi veya bir parcasi (kismi eslesir).",
            },
            "konum": {
                "type": "string",
                "enum": ["sol", "sag", "ust", "alt", "sol_ust", "sag_ust",
                         "sol_alt", "sag_alt", "tam", "orta"],
                "description": "yasla icin konum.",
            },
            "monitor": {
                "type": "integer",
                "description": "0 = pencerenin mevcut monitoru; 1..N belirli monitor.",
            },
            "x": {"type": "integer", "description": "tasi icin yatay piksel."},
            "y": {"type": "integer", "description": "tasi icin dikey piksel."},
            "genislik": {"type": "integer", "description": "boyutlandir icin genislik."},
            "yukseklik": {"type": "integer", "description": "boyutlandir icin yukseklik."},
            "filtre": {
                "type": "string",
                "description": "hepsini_kucult icin baslik filtresi (opsiyonel).",
            },
        },
        "required": ["islem"],
    },
}


def _win32():
    import win32api
    import win32con
    import win32gui
    import win32process

    return win32api, win32con, win32gui, win32process


def _process_name(pid: int) -> str:
    try:
        import psutil

        return psutil.Process(pid).name()
    except Exception:  # noqa: BLE001
        return ""


def _enum_monitors() -> list[dict]:
    win32api, _con, _gui, _proc = _win32()
    monitors: list[dict] = []
    try:
        raw = win32api.EnumDisplayMonitors()
    except Exception:  # noqa: BLE001
        raw = []
    for item in raw:
        handle = item[0] if isinstance(item, (tuple, list)) else item
        try:
            info = win32api.GetMonitorInfo(handle)
        except Exception:  # noqa: BLE001
            continue
        rect = info.get("Monitor")
        work = info.get("Work")
        if not rect or not work:
            continue
        monitors.append({
            "handle": handle,
            "primary": bool(info.get("Flags", 0) & 1),
            "rect": {"left": rect[0], "top": rect[1],
                     "right": rect[2], "bottom": rect[3]},
            "work": {"left": work[0], "top": work[1],
                     "right": work[2], "bottom": work[3]},
        })
    monitors.sort(key=lambda m: (m["rect"]["left"], m["rect"]["top"]))
    for index, monitor in enumerate(monitors, start=1):
        monitor["index"] = index
    return monitors


def _monitor_for_window(hwnd: int, monitors: list[dict]) -> dict | None:
    win32api, win32con, _gui, _proc = _win32()
    if not monitors:
        return None
    try:
        handle = win32api.MonitorFromWindow(hwnd, win32con.MONITOR_DEFAULTTONEAREST)
    except Exception:  # noqa: BLE001
        handle = None
    for monitor in monitors:
        if handle is not None and monitor["handle"] == handle:
            return monitor
    for monitor in monitors:
        if monitor["primary"]:
            return monitor
    return monitors[0]


def _window_info(hwnd: int, monitors: list[dict], foreground: int | None = None) -> dict | None:
    _api, _con, win32gui, win32process = _win32()
    try:
        title = win32gui.GetWindowText(hwnd)
        if not title.strip():
            return None
        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        _thread, pid = win32process.GetWindowThreadProcessId(hwnd)
        monitor = _monitor_for_window(hwnd, monitors)
        return {
            "hwnd": int(hwnd),
            "title": title,
            "pid": int(pid or 0),
            "process": _process_name(int(pid or 0)),
            "class": win32gui.GetClassName(hwnd),
            "rect": {"left": int(left), "top": int(top),
                     "width": max(0, int(right - left)),
                     "height": max(0, int(bottom - top))},
            "minimized": bool(win32gui.IsIconic(hwnd)),
            "maximized": bool(ctypes.windll.user32.IsZoomed(int(hwnd))),
            "monitor": monitor["index"] if monitor else 0,
            "active": bool(foreground == hwnd) if foreground is not None else False,
        }
    except Exception:  # noqa: BLE001
        return None


def _enum_windows() -> tuple[list[dict], int, list[dict]]:
    _api, _con, win32gui, _proc = _win32()
    monitors = _enum_monitors()
    try:
        foreground = win32gui.GetForegroundWindow()
    except Exception:  # noqa: BLE001
        foreground = 0
    windows: list[dict] = []

    def callback(hwnd, _extra):
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return True
            title = win32gui.GetWindowText(hwnd)
            if not title.strip():
                return True
            class_name = win32gui.GetClassName(hwnd).lower()
            if class_name in _SKIP_CLASSES:
                return True
            info = _window_info(hwnd, monitors, foreground)
            if info:
                windows.append(info)
        except Exception:  # noqa: BLE001
            pass
        return True

    win32gui.EnumWindows(callback, None)
    return windows, int(foreground or 0), monitors


def _find_matches(baslik: str) -> tuple[list[dict], list[dict]]:
    windows, _fg, monitors = _enum_windows()
    query = (baslik or "").strip()
    if not query:
        return [], windows
    if query.isdigit():
        for window in windows:
            if window["hwnd"] == int(query):
                return [window], windows
        # Gizli/kucultulmus olabilir; yine de dene.
        info = _window_info(int(query), monitors)
        return ([info] if info else []), windows

    needle = query.casefold()
    exact = [w for w in windows if w["title"].strip().casefold() == needle]
    if exact:
        return exact, windows
    partial = [w for w in windows if needle in w["title"].casefold()]
    return partial, windows


def _ambiguous(baslik: str, matches: list[dict], base_args: dict) -> dict:
    ordered = sorted(matches, key=lambda w: w["title"].casefold())
    return {
        "ambiguous": True,
        "prompt_text": f"'{baslik}' icin birden fazla pencere var, hangisini kullanayim?",
        "options": [
            {"id": str(index), "label": window["title"],
             "hwnd": window["hwnd"], "process": window["process"]}
            for index, window in enumerate(ordered[:8], start=1)
        ],
        "tool_name": "pencere_yonet",
        "base_args": base_args,
        "choice_param": "baslik",
    }


def _restore_if_needed(hwnd: int) -> None:
    _api, win32con, win32gui, _proc = _win32()
    try:
        if win32gui.IsIconic(hwnd) or ctypes.windll.user32.IsZoomed(int(hwnd)):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    except Exception:  # noqa: BLE001
        pass


def _focus(hwnd: int) -> bool:
    _api, win32con, win32gui, win32process = _win32()
    _restore_if_needed(hwnd)
    try:
        win32gui.SetForegroundWindow(hwnd)
        return True
    except Exception:  # noqa: BLE001
        pass
    # Alternatif: thread input birlestirip tekrar dene.
    try:
        import win32api

        foreground = win32gui.GetForegroundWindow()
        if not foreground:
            return False
        current_tid = win32api.GetCurrentThreadId()
        fg_tid = win32process.GetWindowThreadProcessId(foreground)[0]
        try:
            win32process.AttachThreadInput(current_tid, fg_tid, True)
            win32gui.BringWindowToTop(hwnd)
            win32gui.SetForegroundWindow(hwnd)
            return True
        finally:
            try:
                win32process.AttachThreadInput(current_tid, fg_tid, False)
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001
        return False


def _snap_target(work: dict, konum: str, current: dict) -> tuple[int, int, int, int]:
    left, top = int(work["left"]), int(work["top"])
    width = int(work["right"] - work["left"])
    height = int(work["bottom"] - work["top"])
    half_w = width // 2
    half_h = height // 2
    targets = {
        "sol": (left, top, half_w, height),
        "sag": (left + half_w, top, width - half_w, height),
        "ust": (left, top, width, half_h),
        "alt": (left, top + half_h, width, height - half_h),
        "sol_ust": (left, top, half_w, half_h),
        "sag_ust": (left + half_w, top, width - half_w, half_h),
        "sol_alt": (left, top + half_h, half_w, height - half_h),
        "sag_alt": (left + half_w, top + half_h, width - half_w, height - half_h),
        "tam": (left, top, width, height),
    }
    if konum == "orta":
        cw, ch = int(current.get("width", width // 2)), int(current.get("height", height // 2))
        cw = min(cw or width, width)
        ch = min(ch or height, height)
        return left + (width - cw) // 2, top + (height - ch) // 2, cw, ch
    return targets.get(konum, (left, top, half_w, height))


def pencere_yonet(islem: str = "", baslik: str = "", konum: str = "",
                  monitor: int = 0, x: int | None = None, y: int | None = None,
                  genislik: int | None = None, yukseklik: int | None = None,
                  filtre: str = "") -> dict:
    action = (islem or "").strip().lower()
    if not action:
        return {"success": False,
                "error": ("islem gerekli: liste, aktif, odaklan, kucult, buyut, "
                          "geri_yukle, yasla, tasi, boyutlandir, hepsini_kucult")}
    try:
        _win32()
    except ImportError:
        return {"success": False,
                "error": "pywin32 paketi kurulu degil ('pip install pywin32')."}

    if action in ("liste", "aktif"):
        windows, foreground, _monitors = _enum_windows()
        if action == "aktif":
            active = next((w for w in windows if w["hwnd"] == foreground), None)
            if not active:
                return {"success": True, "active": None,
                        "message": "Odaklanmis bir pencere bulunamadi."}
            return {"success": True, "active": active,
                    "message": f"Aktif pencere: {active['title']}"}
        windows.sort(key=lambda w: (not w["active"], w["title"].casefold()))
        return {"success": True, "count": len(windows),
                "windows": windows[:40],
                "message": f"{len(windows)} gorunur pencere var."}

    if action == "hepsini_kucult":
        windows, foreground, _monitors = _enum_windows()
        _api, win32con, win32gui, _proc = _win32()
        needle = (filtre or "").strip().casefold()
        minimized: list[str] = []
        for window in windows:
            title_fold = window["title"].casefold()
            if title_fold in _SKIP_TITLES:
                continue
            if needle:
                if needle not in title_fold:
                    continue
            elif window["hwnd"] == foreground:
                # Filtresiz modda kullanicinin aktif penceresini kucultme.
                continue
            try:
                win32gui.ShowWindow(window["hwnd"], win32con.SW_MINIMIZE)
                minimized.append(window["title"])
            except Exception:  # noqa: BLE001
                continue
        return {"success": True, "minimized": len(minimized),
                "titles": minimized[:20],
                "message": f"{len(minimized)} pencere kucultuldu."}

    # Tek pencere gerektiren islemler.
    matches, all_windows = _find_matches(baslik)
    if not matches:
        sample = [w["title"] for w in all_windows[:10]]
        return {"success": False, "not_found": True,
                "error": f"'{baslik}' basligiyla eslesen pencere bulunamadi."
                         if baslik else "Pencere basligi gerekli.",
                "available_windows": sample}
    if len(matches) > 1:
        base_args = {k: v for k, v in {
            "islem": islem, "konum": konum, "monitor": monitor, "x": x, "y": y,
            "genislik": genislik, "yukseklik": yukseklik, "filtre": filtre,
        }.items() if v not in (None, "", 0)}
        return _ambiguous(baslik, matches, base_args)

    window = matches[0]
    hwnd = window["hwnd"]
    _api, win32con, win32gui, _proc = _win32()

    if action == "odaklan":
        ok = _focus(hwnd)
        return {"success": ok, "window": window,
                "message": (f"'{window['title']}' one getirildi." if ok
                            else "Pencere one getirilemedi (Windows izni).")}

    if action == "kucult":
        win32gui.ShowWindow(hwnd, win32con.SW_MINIMIZE)
        return {"success": True, "window": window,
                "message": f"'{window['title']}' kucultuldu."}

    if action == "buyut":
        win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
        return {"success": True, "window": window,
                "message": f"'{window['title']}' buyutuldu."}

    if action == "geri_yukle":
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        return {"success": True, "window": window,
                "message": f"'{window['title']}' geri yuklendi."}

    if action in ("yasla", "tasi", "boyutlandir"):
        _restore_if_needed(hwnd)
        try:
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "error": f"Pencere konumu okunamadi: {exc}"}
        current_w, current_h = max(1, right - left), max(1, bottom - top)

        if action == "yasla":
            snap = _SNAP_ALIASES.get((konum or "").strip().lower(), "")
            if not snap:
                return {"success": False,
                        "error": "konum gecersiz (sol/sag/ust/alt/sol_ust/.../tam/orta)."}
            _monitors = _enum_monitors()
            if monitor and 1 <= int(monitor) <= len(_monitors):
                target_monitor = _monitors[int(monitor) - 1]
            else:
                target_monitor = _monitor_for_window(hwnd, _monitors)
            if not target_monitor:
                return {"success": False, "error": "Monitor bilgisi alinamadi."}
            current = {"width": current_w, "height": current_h}
            new_left, new_top, new_w, new_h = _snap_target(
                target_monitor["work"], snap, current)
            message = f"'{window['title']}' {snap} konumuna yaslandi."
        elif action == "tasi":
            if x is None and y is None:
                return {"success": False, "error": "tasi icin x ve/veya y gerekli."}
            new_left = int(x) if x is not None else left
            new_top = int(y) if y is not None else top
            new_w, new_h = current_w, current_h
            message = f"'{window['title']}' ({new_left},{new_top}) noktasina tasindi."
        else:
            if genislik is None and yukseklik is None:
                return {"success": False,
                        "error": "boyutlandir icin genislik ve/veya yukseklik gerekli."}
            new_left, new_top = left, top
            new_w = int(genislik) if genislik is not None else current_w
            new_h = int(yukseklik) if yukseklik is not None else current_h
            message = f"'{window['title']}' {new_w}x{new_h} boyutuna getirildi."

        try:
            win32gui.SetWindowPos(
                hwnd, 0, int(new_left), int(new_top), int(max(50, new_w)),
                int(max(50, new_h)),
                win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE
                | win32con.SWP_SHOWWINDOW,
            )
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "error": f"Pencere konumlandirilamadi: {exc}"}
        return {"success": True, "window": window,
                "rect": {"left": int(new_left), "top": int(new_top),
                         "width": int(new_w), "height": int(new_h)},
                "message": message}

    return {"success": False,
            "error": f"Bilinmeyen islem: {islem}. 'liste' veya 'aktif' deneyin."}


def aktif_pencere() -> dict:
    """Kisayol: aktif pencereyi doner (dogrudan cagri icin)."""
    return pencere_yonet("aktif")


def hung_windows() -> list[dict]:
    """Yanit vermeyen (hung) pencereleri doner (process_killer kullanir)."""
    try:
        _win32()
    except ImportError:
        return []
    _api, _con, win32gui, win32process = _win32()
    monitors = _enum_monitors()
    hung: list[dict] = []
    user32 = ctypes.windll.user32

    def callback(hwnd, _extra):
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return True
            title = win32gui.GetWindowText(hwnd)
            if not title.strip():
                return True
            if not user32.IsHungAppWindow(int(hwnd)):
                return True
            _thread, pid = win32process.GetWindowThreadProcessId(hwnd)
            info = _window_info(hwnd, monitors)
            hung.append({
                "hwnd": int(hwnd),
                "title": title,
                "pid": int(pid or 0),
                "process": _process_name(int(pid or 0)),
                "rect": info["rect"] if info else None,
            })
        except Exception:  # noqa: BLE001
            pass
        return True

    try:
        win32gui.EnumWindows(callback, None)
    except Exception:  # noqa: BLE001
        return []
    return hung
