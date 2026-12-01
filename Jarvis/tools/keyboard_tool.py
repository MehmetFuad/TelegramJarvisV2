"""keyboard_tool — genel klavye/fare kontrolu (pyautogui + pyperclip).

Tek tool: klavye_fare(islem=...)
  yaz        -> metni aktif alana yazar (Turkce karakterler panoyla korunur)
  tus        -> tek/ardisik tus basar (enter, tab, esc ...)
  kisayol    -> kombinasyon (ctrl+shift+t, win+d ...)
  kaydir     -> sayfa/asagi-yukari kaydirma
  tikla / cift_tikla / sag_tikla -> koordinata (veya mevcut konuma) tiklar
  surukle    -> (x,y) noktasindan (x2,y2) noktasina surukler

Var olan click_text/click_at/vision_click hedefli tiklamalar icindir; bu tool
"yaz / kisayol / kaydir / surukle" gibi genel etkilesim icindir.
"""
from __future__ import annotations

import logging
import re
import time

log = logging.getLogger("jarvis.keyboard")

KLAVYE_FARE_SCHEMA = {
    "name": "klavye_fare",
    "description": (
        "Klavye ve fareyi genel olarak kontrol eder. islem: "
        "yaz (metin yaz; Turkce karakterler korunur), "
        "tus (tek veya ardisik tus: enter/tab/esc), "
        "kisayol (kombinasyon: ctrl+shift+t, win+d), "
        "kaydir (miktar negatif=asagi, pozitif=yukari), "
        "tikla/cift_tikla/sag_tikla (x,y), surukle (x,y -> x2,y2). "
        "Ornekler: 'chrome'a yapay zeka yaz', 'Ctrl+Shift+T bas', "
        "'asagi kaydir', 'dosyayi diger klasore surukle'."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "islem": {
                "type": "string",
                "enum": ["yaz", "tus", "kisayol", "kaydir", "tikla",
                         "cift_tikla", "sag_tikla", "surukle"],
                "description": "Yapilacak klavye/fare islemi.",
            },
            "metin": {
                "type": "string",
                "description": "yaz icin metin.",
            },
            "tuslar": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "tus/kisayol icin tus listesi. Ornek: ['ctrl','shift','t'] "
                    "veya ['enter']. Tek 'ctrl+shift+t' metni de kabul edilir."
                ),
            },
            "miktar": {
                "type": "integer",
                "description": "kaydir icin miktar; negatif asagi, pozitif yukari (varsayilan -5).",
            },
            "x": {"type": "integer", "description": "tikla/surukle icin yatay piksel."},
            "y": {"type": "integer", "description": "tikla/surukle icin dikey piksel."},
            "x2": {"type": "integer", "description": "surukle icin bitis x."},
            "y2": {"type": "integer", "description": "surukle icin bitis y."},
            "aralik": {
                "type": "number",
                "description": "yaz karakterleri arasi saniye (varsayilan 0.02).",
            },
            "enter": {
                "type": "boolean",
                "description": "yaz isleminden sonra Enter'a basilsin mi.",
            },
        },
        "required": ["islem"],
    },
}

_KEY_ALIASES = {
    "kontrol": "ctrl", "control": "ctrl", "ctrl": "ctrl",
    "shift": "shift", "alt": "alt", "option": "alt",
    "win": "winleft", "windows": "winleft", "winleft": "winleft",
    "enter": "enter", "return": "enter", "gir": "enter",
    "esc": "esc", "escape": "esc", "tab": "tab",
    "space": "space", "bosluk": "space",
    "backspace": "backspace", "geri": "backspace",
    "delete": "delete", "del": "delete", "sil": "delete",
    "up": "up", "yukari": "up", "down": "down", "asagi": "down",
    "left": "left", "sol": "left", "right": "right", "sag": "right",
    "home": "home", "end": "end", "pageup": "pageup", "pagedown": "pagedown",
    "insert": "insert", "capslock": "capslock", "printscreen": "printscreen",
}


def _pyautogui():
    try:
        import pyautogui
    except ImportError as exc:
        raise RuntimeError(
            "pyautogui paketi kurulu degil ('pip install pyautogui')."
        ) from exc
    pyautogui.PAUSE = 0.05
    return pyautogui


def _keys(value) -> list[str]:
    if isinstance(value, (list, tuple)):
        parts = [str(part) for part in value]
    else:
        parts = re.split(r"[+,\s]+", str(value or ""))
    keys = []
    for part in parts:
        token = part.strip().lower()
        if not token:
            continue
        keys.append(_KEY_ALIASES.get(token, token))
    return keys


def _paste_text(pyautogui, text: str, interval: float, enter: bool) -> str:
    """Turkce karakter guvenli yazim: pano -> Ctrl+V, olmazsa typewrite."""
    method = "paste"
    try:
        import pyperclip

        pyperclip.copy(text)
        time.sleep(0.12)
        pyautogui.hotkey("ctrl", "v")
    except Exception:  # noqa: BLE001
        method = "typewrite"
        pyautogui.write(text, interval=float(interval or 0.02))
    if enter:
        time.sleep(0.2)
        pyautogui.press("enter")
    return method


def klavye_fare(islem: str = "", metin: str = "", tuslar=None, miktar: int = 0,
                x: int | None = None, y: int | None = None,
                x2: int | None = None, y2: int | None = None,
                aralik: float = 0.02, enter: bool = False) -> dict:
    action = (islem or "").strip().lower()
    if not action:
        if (metin or "").strip() and tuslar in (None, "", []):
            action = "yaz"
        elif tuslar not in (None, "", []):
            action = "tus"
        elif x is not None and y is not None:
            action = "tikla"
    if not action:
        return {"success": False,
                "error": ("islem belirtilmedi. Ornek: islem='yaz' + metin, "
                          "veya islem='kisayol' + tuslar.")}
    try:
        gui = _pyautogui()
    except RuntimeError as exc:
        return {"success": False, "error": str(exc)}

    try:
        if action == "yaz":
            text = str(metin or "")
            if not text:
                return {"success": False, "error": "Yazilacak metin bos."}
            method = _paste_text(gui, text, aralik, bool(enter))
            return {"success": True, "action": action, "method": method,
                    "chars": len(text),
                    "message": (f"{len(text)} karakter yazildi"
                                + (" ve Enter'a basildi." if enter else "."))}

        if action in ("tus", "kisayol"):
            raw = tuslar if tuslar not in (None, "", []) else metin
            keys = _keys(raw)
            if not keys:
                return {"success": False, "error": "Basilacak tus belirtilmedi."}
            if action == "kisayol" or (isinstance(raw, str) and "+" in raw
                                       and len(keys) > 1):
                gui.hotkey(*keys)
                return {"success": True, "action": "kisayol", "keys": keys,
                        "message": f"Kisayol gonderildi: {'+'.join(keys)}"}
            for key in keys:
                gui.press(key)
                time.sleep(0.06)
            return {"success": True, "action": action, "keys": keys,
                    "message": f"Tus(lar) basildi: {', '.join(keys)}"}

        if action == "kaydir":
            amount = int(miktar or 0)
            if amount == 0:
                amount = -5
            gui.scroll(amount)
            return {"success": True, "action": action, "amount": amount,
                    "message": ("Yukari kaydirildi." if amount > 0
                                else "Asagi kaydirildi.")}

        if action in ("tikla", "cift_tikla", "sag_tikla"):
            target = (int(x), int(y)) if x is not None and y is not None else None
            if action == "tikla":
                gui.click(target) if target else gui.click()
            elif action == "cift_tikla":
                gui.doubleClick(target) if target else gui.doubleClick()
            else:
                gui.rightClick(target) if target else gui.rightClick()
            suffix = f" ({target[0]},{target[1]})" if target else ""
            return {"success": True, "action": action,
                    "message": f"Tiklama yapildi{suffix}."}

        if action == "surukle":
            if None in (x, y, x2, y2):
                return {"success": False,
                        "error": "surukle icin x, y, x2, y2 gerekli."}
            gui.moveTo(int(x), int(y), duration=0.2)
            time.sleep(0.1)
            gui.dragTo(int(x2), int(y2), duration=0.6, button="left")
            return {"success": True, "action": action,
                    "message": f"({x},{y}) -> ({x2},{y2}) suruklendi."}

    except Exception as exc:  # noqa: BLE001
        log.warning("klavye_fare hatasi (%s): %s", action, exc)
        return {"success": False, "error": f"Islem basarisiz: {exc}"}

    return {"success": False,
            "error": f"Bilinmeyen islem: {islem}. Gecerli: yaz, tus, kisayol, "
                     "kaydir, tikla, cift_tikla, sag_tikla, surukle"}
