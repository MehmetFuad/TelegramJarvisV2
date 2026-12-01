"""uia_tool — Windows UI Automation (pywinauto) ile native kontrol otomasyonu.

Arac: arayuz(islem=...)
  pencere_listele  -> acik pencereleri listeler
  kontrol_listele  -> bir pencerenin buton/edit/menu gibi kontrollerini listeler
  tiklama          -> kontrolu ada/automation_id'ye gore tiklar
  yaz              -> kontrolun icine metin yazar
  menu             -> menu yolunu secer (orn. "Dosya > Kaydet" veya "File->Save")
  bilgi            -> pencere bilgisi

OCR/gorsel tiklamanin aksine kontrol adini kullanir; native uygulamalarda
(Notepad, Ayarlar, Office, oyun disi programlar) daha guvenilirdir.
"""
from __future__ import annotations

import logging
import re

log = logging.getLogger("jarvis.uia")

ARAYUZ_SCHEMA = {
    "name": "arayuz",
    "description": (
        "Windows UI Automation ile native uygulama kontrolu. islem: "
        "pencere_listele, kontrol_listele (baslik), tiklama (baslik+kontrol), "
        "yaz (baslik+kontrol+metin), menu (baslik+yol: 'Dosya > Kaydet'), "
        "bilgi (baslik). kontrol; gorunen ad veya automation_id'dir; tur ile "
        "(Button/Edit/MenuItem) daraltilabilir. Ornekler: 'Notepad'de Dosya "
        "menusunu ac', 'Ayarlar'da Wi-Fi'ye tikla'."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "islem": {
                "type": "string",
                "enum": ["pencere_listele", "kontrol_listele", "tiklama", "yaz",
                         "menu", "bilgi"],
                "description": "Yapilacak arayuz islemi.",
            },
            "baslik": {"type": "string", "description": "Pencere basligi/parcasi."},
            "kontrol": {
                "type": "string",
                "description": "Kontrol adi veya automation_id (kismi eslesir).",
            },
            "tur": {
                "type": "string",
                "description": "Kontrol tipi filtresi (Button, Edit, MenuItem, ...).",
            },
            "metin": {"type": "string", "description": "yaz icin metin."},
            "yol": {
                "type": "string",
                "description": "menu icin menu yolu (orn. 'Dosya > Kaydet').",
            },
        },
        "required": ["islem"],
    },
}

_INTERESTING = {"Button", "Edit", "ComboBox", "CheckBox", "RadioButton",
                "MenuItem", "TabItem", "ListItem", "Text", "Document",
                "Hyperlink", "SplitButton", "TreeItem"}


def _desktop():
    from pywinauto import Desktop

    return Desktop(backend="uia")


def _rect(wrapper) -> dict | None:
    try:
        rect = wrapper.rectangle()
        return {"left": rect.left, "top": rect.top,
                "width": max(0, rect.right - rect.left),
                "height": max(0, rect.bottom - rect.top)}
    except Exception:  # noqa: BLE001
        return None


def _find_window(baslik: str, base_args: dict) -> tuple[object | None, dict | None]:
    needle = (baslik or "").strip().casefold()
    if not needle:
        return None, {"success": False, "error": "Pencere basligi gerekli."}
    desktop = _desktop()
    windows = []
    for wrapper in desktop.windows():
        try:
            title = wrapper.window_text()
        except Exception:  # noqa: BLE001
            continue
        if title:
            windows.append(wrapper)
    exact = [w for w in windows if w.window_text().strip().casefold() == needle]
    matches = exact or [w for w in windows
                        if needle in w.window_text().strip().casefold()]
    if not matches:
        return None, {"success": False, "not_found": True,
                      "error": f"'{baslik}' basligiyla pencere bulunamadi.",
                      "available_windows": [w.window_text() for w in windows[:10]]}
    if len(matches) > 1:
        return None, {
            "ambiguous": True,
            "prompt_text": f"'{baslik}' icin birden fazla pencere var, hangisi?",
            "options": [{"id": str(i), "label": w.window_text()}
                        for i, w in enumerate(matches[:8], start=1)],
            "tool_name": "arayuz",
            "base_args": base_args,
            "choice_param": "baslik",
        }
    return matches[0], None


def _find_control(window, kontrol: str, tur: str = ""):
    value = (kontrol or "").strip()
    if not value:
        return None
    criteria = {"found_index": 0}
    if tur:
        criteria["control_type"] = tur
    try:
        ctrl = window.child_window(title_re=f".*{re.escape(value)}.*", **criteria)
        if ctrl.exists(timeout=3):
            return ctrl
    except Exception:  # noqa: BLE001
        pass
    try:
        criteria2 = {"found_index": 0, "automation_id": value}
        if tur:
            criteria2["control_type"] = tur
        ctrl = window.child_window(**criteria2)
        if ctrl.exists(timeout=2):
            return ctrl
    except Exception:  # noqa: BLE001
        pass
    # Automation id kismi eslesme: kontrolleri gez.
    try:
        for candidate in window.descendants(depth=6):
            try:
                auto_id = getattr(candidate.element_info, "automation_id", "") or ""
            except Exception:  # noqa: BLE001
                auto_id = ""
            if value.casefold() in auto_id.casefold():
                return candidate
    except Exception:  # noqa: BLE001
        pass
    return None


def _list_windows() -> dict:
    desktop = _desktop()
    items = []
    for wrapper in desktop.windows():
        try:
            title = wrapper.window_text()
            if not title.strip():
                continue
            items.append({
                "title": title,
                "handle": int(getattr(wrapper, "handle", 0) or 0),
                "pid": wrapper.process_id(),
                "rect": _rect(wrapper),
            })
        except Exception:  # noqa: BLE001
            continue
    items.sort(key=lambda item: item["title"].casefold())
    return {"success": True, "count": len(items), "windows": items[:60],
            "message": f"{len(items)} pencere var."}


def arayuz(islem: str = "", baslik: str = "", kontrol: str = "", tur: str = "",
           metin: str = "", yol: str = "") -> dict:
    action = (islem or "").strip().lower()
    if not action:
        return {"success": False,
                "error": ("islem gerekli: pencere_listele, kontrol_listele, "
                          "tiklama, yaz, menu, bilgi")}
    try:
        from pywinauto import Desktop  # noqa: F401
    except ImportError:
        return {"success": False,
                "error": "pywinauto paketi kurulu degil ('pip install pywinauto')."}

    if action in ("pencere_listele", "listele", "pencereler"):
        try:
            return _list_windows()
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "error": f"Pencereler listelenemedi: {exc}"}

    base_args = {"islem": islem, "kontrol": kontrol, "tur": tur,
                 "metin": metin, "yol": yol}
    window, error = _find_window(baslik, base_args)
    if error is not None:
        return error

    try:
        if action in ("bilgi", "info"):
            return {
                "success": True,
                "title": window.window_text(),
                "pid": window.process_id(),
                "rect": _rect(window),
                "enabled": window.is_enabled(),
                "message": f"Pencere: {window.window_text()}",
            }

        if action in ("kontrol_listele", "kontroller"):
            try:
                controls = window.descendants(depth=5)
            except Exception as exc:  # noqa: BLE001
                return {"success": False, "error": f"Kontroller alinamadi: {exc}"}
            items = []
            for ctrl in controls:
                try:
                    info = ctrl.element_info
                    ctype = getattr(info, "control_type", "") or ""
                    if ctype and ctype not in _INTERESTING:
                        continue
                    name = ctrl.window_text() or ""
                    auto_id = getattr(info, "automation_id", "") or ""
                    if not name and not auto_id:
                        continue
                    items.append({"name": name[:120], "type": ctype,
                                  "automation_id": auto_id[:120],
                                  "rect": _rect(ctrl)})
                except Exception:  # noqa: BLE001
                    continue
                if len(items) >= 120:
                    break
            return {"success": True, "title": window.window_text(),
                    "count": len(items), "controls": items,
                    "message": f"{len(items)} kontrol bulundu."}

        if action in ("tiklama", "tikla", "click"):
            ctrl = _find_control(window, kontrol, tur)
            if ctrl is None:
                return {"success": False,
                        "error": f"'{kontrol}' kontrolu bulunamadi (tur={tur or '-'})."}
            try:
                ctrl.click_input()
            except Exception:  # noqa: BLE001
                ctrl.invoke()
            return {"success": True, "title": window.window_text(),
                    "message": f"'{kontrol}' kontrolune tiklandi."}

        if action in ("yaz", "write", "type"):
            if not metin:
                return {"success": False, "error": "Yazilacak metin bos."}
            ctrl = _find_control(window, kontrol, tur) if kontrol else None
            target = ctrl if ctrl is not None else window
            try:
                if ctrl is not None:
                    ctrl.set_edit_text(metin)
                else:
                    window.set_focus()
                    window.type_keys(metin, with_spaces=True)
            except Exception:  # noqa: BLE001
                try:
                    target.set_focus()
                    target.type_keys(metin, with_spaces=True)
                except Exception as exc:  # noqa: BLE001
                    return {"success": False, "error": f"Yazilamadi: {exc}"}
            return {"success": True, "title": window.window_text(),
                    "message": "Metin yazildi."}

        if action in ("menu", "menü"):
            path = (yol or kontrol or "").strip()
            if not path:
                return {"success": False, "error": "Menu yolu gerekli (orn. 'Dosya > Kaydet')."}
            path = path.replace(">", "->").replace("-->", "->")
            try:
                window.menu_select(path)
            except Exception as exc:  # noqa: BLE001
                return {"success": False, "error": f"Menu secilemedi: {exc}"}
            return {"success": True, "title": window.window_text(),
                    "message": f"Menu secildi: {path}"}

    except Exception as exc:  # noqa: BLE001
        log.warning("arayuz hatasi (%s): %s", action, exc)
        return {"success": False, "error": f"Arayuz hatasi: {exc}"}

    return {"success": False,
            "error": f"Bilinmeyen islem: {islem}. Gecerli: pencere_listele, "
                     "kontrol_listele, tiklama, yaz, menu, bilgi"}
