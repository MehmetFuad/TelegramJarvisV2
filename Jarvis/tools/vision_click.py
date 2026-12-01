"""vision_click — Gemini multimodal ile gorsel nesne bulma + DPI kalibreli tiklama.

Tesseract'a bagimli DEGILDIR. Ekrandaki ikon, oynat tusu, renk alani, resim veya
metinsiz herhangi bir ogeyi (ve istenirse yaziyi) Gemini'nin multimodal
yetenekleriyle bulur; [ymin, xmin, ymax, xmax] (0-1000 normalize) kutusunu
piksel/dogal ekran koordinatina cevirip fareyle tiklar.

Tasarim kararlari (neden bunlar?):
- Goruntu yakalama: **mss** — GDI tabanli, hizli, coklu monitoru tek karede
  alir, harici DLL/derleme gerektirmez.
- Fare: **Win32 ctypes** (SetCursorPos + mouse_event) — pyautogui'nin aksine
  coklu monitor/negatif koordinat ve DPI virtualizasyonunda tutarli davranir;
  ek bagimlilik yok.
- DPI: Surec DPI-farkindaligi (Per-Monitor V2 -> shcore -> SetProcessDPIAware)
  acilir. Tiklama koordinati, yakalanan goruntunun normalize kutusundan
  **fare koordinat uzayina** (GetSystemMetrics sanal ekran dikdörtgeni)
  eslenir; boylece %125/%150 olcekte dahi kayma olmaz. Ek olarak DPI olcegi
  raporlanir.
- Model cagrisi: mevcut `core.gemini_brain.generate_with_failover` kullanilir;
  `.env` icindeki GEMINI_API_KEY_1/_2/_3 sirasiyla denenir, GEMINI_MODEL
  kullanilir, sohbet baglami etkilenmez.
- Yanit ayrisma: markdown ```json bloklari, onunde/sonunda metin, trailing
  comma ve [ymin,xmin,ymax,xmax] / [x1,y1,x2,y2] / {top,left,bottom,right}
  gibi varyantlar tolere edilir.

Guvenlik:
- Model `found=false` derse veya kutu gecersizse **tiklama yapilmaz**.
- Koordinatlar sanal ekran sinirlarina kelepcelenir.
- `dry_run=True` ile sadece konum bulunur, tiklama yapilmaz.
- Hicbir hata servisi cokertmez; her durumda dict doner.

Windows'a ozeldir (proje geneli gibi). Yonetici izni gerektirmez.
"""
from __future__ import annotations

import ctypes
import io
import json
import logging
import math
import os
import random
import re
import time
from datetime import datetime

from config import settings

log = logging.getLogger("jarvis.vision_click")

# --- Tool semasi (OpenAI function calling uyumlu JSON Schema) ----------------

TOOL_SCHEMA = {
    "name": "vision_click",
    "description": (
        "Ekrandaki GORSEL ogeleri (ikon, oynat tusu, renk alani, video, resim, "
        "metinsiz buton) Gemini multimodal ile bulur ve fareyle tiklar. DPI "
        "olcegini otomatik kalibre eder. Metin icin read_screen/click_text daha "
        "hizlidir; ancak OCR yoksa veya hedef gorsel ise bunu kullan. "
        "target: ne tiklaneceginin dogal dil tarifi (orn. 'kirmizi oynat dugmesi', "
        "'sag ustteki kapatma ikonu', 'mavi abone ol butonu', 'yesil devam et')."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "target": {
                "type": "string",
                "description": "Tiklanacak gorsel ogenin dogal dil tarifi.",
            },
            "double_click": {
                "type": "boolean",
                "description": "True ise cift tiklar (varsayilan false).",
            },
            "dry_run": {
                "type": "boolean",
                "description": (
                    "True ise yalnizca konumu bulur ve raporlar; tiklama YAPMAZ "
                    "(teshis/dogrulama icin)."
                ),
            },
        },
        "required": ["target"],
    },
}

# OpenAI'nin {"type":"function","function":{...}} sarmalayicisi isteyen
# istemciler icin hazir export. Proje ici registry TOOL_SCHEMA'yi kullanir.
OPENAI_TOOL = {"type": "function", "function": TOOL_SCHEMA}

MAX_IMAGE_SIDE = 2560
JPEG_QUALITY = 85
MIN_CONFIDENCE = 0.15
MIN_BOX_SPAN = 1.0  # normalize birim (0-1000 icinde); bundan kucuk kutular reddedilir

_BBOX_KEYS = ("bbox_2d", "box_2d", "bbox", "bounding_box", "box", "bbox2d",
              "coordinates", "rect", "region")
_LIST_KEYS = ("results", "elements", "targets", "detections", "candidates", "items")

_IS_WINDOWS = os.name == "nt"


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


# --- Windows: DPI farkindaligi ve ekran geometrisi ---------------------------

_DPI_STATE: dict = {"initialized": False, "aware": False, "scale": 1.0}

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79
SM_CXSCREEN = 0
SM_CYSCREEN = 1
LOGPIXELSX = 88


def _enable_dpi_awareness() -> None:
    """Sureci DPI-farkindali yapar (Per-Monitor V2 -> shcore -> legacy).

    DPI-farkindaligi, ekran goruntusunun gercek (fiziksel) piksel boyutunda
    alinmasini ve fare koordinatlarinin dogru uzayda yorumlanmasini saglar.
    Basarisiz olursa sessizce devam edilir; koordinat eslemesi yine de
    normalize kutudan fare uzayina yapildigi icin kayma olmaz.
    """
    if _DPI_STATE["initialized"]:
        return
    if not _IS_WINDOWS:
        _DPI_STATE.update({"initialized": True, "aware": False, "scale": 1.0})
        return
    ok = False
    try:
        user32 = ctypes.windll.user32
        set_ctx = getattr(user32, "SetProcessDpiAwarenessContext", None)
        if set_ctx is not None:
            # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
            if set_ctx(ctypes.c_void_p(-4)):
                ok = True
    except Exception:  # noqa: BLE001
        pass
    if not ok:
        try:
            shcore = ctypes.windll.shcore
            if shcore.SetProcessDpiAwareness(2) == 0:  # PROCESS_PER_MONITOR_DPI_AWARE
                ok = True
        except Exception:  # noqa: BLE001
            pass
    if not ok:
        try:
            if ctypes.windll.user32.SetProcessDPIAware():
                ok = True
        except Exception:  # noqa: BLE001
            pass
    _DPI_STATE.update({"initialized": True, "aware": bool(ok),
                       "scale": _detect_dpi_scale()})


def _detect_dpi_scale() -> float:
    """Sistem DPI olcegini doner (96 DPI = 1.0; %150 = 1.5)."""
    if not _IS_WINDOWS:
        return 1.0
    try:
        user32 = ctypes.windll.user32
        get_dpi = getattr(user32, "GetDpiForSystem", None)
        if get_dpi is not None:
            dpi = int(get_dpi())
            if dpi > 0:
                return round(dpi / 96.0, 3)
    except Exception:  # noqa: BLE001
        pass
    try:
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        hdc = user32.GetDC(0)
        try:
            dpi = int(gdi32.GetDeviceCaps(hdc, LOGPIXELSX))
        finally:
            user32.ReleaseDC(0, hdc)
        if dpi > 0:
            return round(dpi / 96.0, 3)
    except Exception:  # noqa: BLE001
        pass
    return 1.0


def _virtual_screen() -> tuple[int, int, int, int]:
    """Fare koordinat uzayindaki sanal ekran: (left, top, width, height)."""
    if not _IS_WINDOWS:
        return 0, 0, 1920, 1080
    try:
        user32 = ctypes.windll.user32
        left = int(user32.GetSystemMetrics(SM_XVIRTUALSCREEN))
        top = int(user32.GetSystemMetrics(SM_YVIRTUALSCREEN))
        width = int(user32.GetSystemMetrics(SM_CXVIRTUALSCREEN))
        height = int(user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))
        if width <= 0 or height <= 0:
            left = top = 0
            width = max(1, int(user32.GetSystemMetrics(SM_CXSCREEN)))
            height = max(1, int(user32.GetSystemMetrics(SM_CYSCREEN)))
        return left, top, width, height
    except Exception:  # noqa: BLE001
        return 0, 0, 1920, 1080


def _cursor_pos() -> tuple[int, int]:
    if not _IS_WINDOWS:
        return 0, 0
    try:
        point = _POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(point))
        return int(point.x), int(point.y)
    except Exception:  # noqa: BLE001
        return 0, 0


# --- Ekran yakalama + goruntu optimizasyonu ----------------------------------

def _capture() -> tuple[bytes, dict]:
    """Tum monitorleri tek karede yakalar (mss). (png_bytes, monitor_dict)."""
    import mss
    import mss.tools

    with mss.mss() as sct:
        monitor = dict(sct.monitors[0])  # 0 = tum monitorlerin birlesimi
        shot = sct.grab(monitor)
        png = mss.tools.to_png(shot.rgb, shot.size)
    return png, monitor


def _prepare_image(png: bytes) -> tuple[bytes, tuple[int, int], str]:
    """Bellek icinde JPEG'e cevirir (agir 4K goruntude hiz/kota kazanci)."""
    from PIL import Image

    image = Image.open(io.BytesIO(png)).convert("RGB")
    width, height = image.size
    if max(width, height) > MAX_IMAGE_SIDE:
        ratio = MAX_IMAGE_SIDE / float(max(width, height))
        image = image.resize((max(1, int(width * ratio)), max(1, int(height * ratio))),
                             Image.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    return buffer.getvalue(), image.size, "image/jpeg"


# --- Gemini multimodal cagrisi (mevcut failover ile) -------------------------

def _build_prompt(target: str) -> str:
    return (
        "You are a precise visual grounding engine for a Windows desktop "
        "automation assistant. Look at the screenshot and locate the UI "
        "element described below.\n\n"
        f"TARGET: {target}\n\n"
        "Rules:\n"
        "1. bbox_2d must be [ymin, xmin, ymax, xmax] normalized to integers "
        "0-1000 (0 = top/left edge, 1000 = bottom/right edge).\n"
        "2. The box must tightly cover the clickable element (icon, button, "
        "video, color area, image, or text).\n"
        "3. If several candidates exist, choose the single most likely one.\n"
        "4. If the element is not visible, return found=false. Do NOT guess.\n"
        "5. Return ONLY one minified JSON object. No markdown, no explanation.\n\n"
        'Found: {"found": true, "label": "short name", '
        '"bbox_2d": [ymin, xmin, ymax, xmax], "confidence": 0.0}\n'
        'Not found: {"found": false, "reason": "short reason"}'
    )


def _response_text(resp) -> str:
    text = getattr(resp, "text", None)
    if text:
        return str(text)
    try:
        parts = resp.candidates[0].content.parts or []
        return "".join(getattr(part, "text", "") or "" for part in parts)
    except Exception:  # noqa: BLE001
        return ""


def _ask_gemini(encoded: bytes, mime_type: str, target: str) -> tuple[str, dict]:
    """Goruntuyu Gemini'ye gonderir; (metin, key_bilgisi) doner.

    Import'lar bilerek fonksiyon icinde: tools <-> core dongusel import olmasin.
    """
    from google.genai import types

    from core.gemini_brain import generate_with_failover, get_active_key_info

    prompt = _build_prompt(target)

    def _call(client, _index):
        return client.models.generate_content(
            model=settings.gemini_model,
            contents=[types.Content(
                role="user",
                parts=[
                    types.Part.from_text(text=prompt),
                    types.Part.from_bytes(data=encoded, mime_type=mime_type),
                ],
            )],
            config=types.GenerateContentConfig(temperature=0.0),
        )

    response = generate_with_failover(_call)
    return _response_text(response), get_active_key_info()


# --- JSON ayristirma (markdown/metin/trailing comma toleransli) --------------

_FENCE_RE = re.compile(r"```(?:json|JSON)?\s*(.*?)```", re.DOTALL)


def _strip_trailing_commas(text: str) -> str:
    return re.sub(r",\s*([}\]])", r"\1", text)


def _balanced_json(text: str, start: int) -> str | None:
    """start'taki { veya [ ile baslayan dengeli JSON parcasini cikarir."""
    stack: list[str] = []
    in_string = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char in "{[":
            stack.append(char)
        elif char in "}]":
            if not stack:
                return None
            opening = stack.pop()
            if (opening == "{" and char != "}") or (opening == "[" and char != "]"):
                return None
            if not stack:
                return text[start:index + 1]
    return None


def _extract_json(text: str):
    """Metnin icinden ilk gecerli JSON nesnesini/dizisini ayiklar."""
    if not text:
        return None
    chunks: list[str] = []
    for match in _FENCE_RE.finditer(text):
        chunks.append(match.group(1))
    chunks.append(text)
    for chunk in chunks:
        cleaned = chunk.lstrip("\ufeff").strip()
        for index, char in enumerate(cleaned):
            if char not in "{[":
                continue
            candidate = _balanced_json(cleaned, index)
            if not candidate:
                continue
            for attempt in (candidate, _strip_trailing_commas(candidate)):
                try:
                    return json.loads(attempt)
                except (ValueError, TypeError):
                    continue
    return None


# --- Bounding box normalizasyonu ---------------------------------------------

def _as_float(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _confidence_of(payload: dict) -> float | None:
    for key in ("confidence", "score", "probability"):
        if key in payload:
            value = _as_float(payload[key])
            if value is None:
                continue
            if value > 1.0:
                value = value / 100.0 if value <= 100.0 else 1.0
            return max(0.0, min(1.0, value))
    return None


def _select_payload(payload):
    """Liste/ic ice yanitlardan tek bir aday sozlugu secer (en yuksek guven)."""
    if isinstance(payload, dict):
        for key in _LIST_KEYS:
            value = payload.get(key)
            if isinstance(value, list) and value:
                items = [item for item in value if isinstance(item, dict)]
                if items:
                    return _select_payload(items)
        return payload
    if isinstance(payload, list):
        items = [item for item in payload if isinstance(item, dict)]
        if not items:
            return None
        return max(items, key=lambda item: _confidence_of(item) or 0.0)
    return None


def _bbox_values(value, image_w: int, image_h: int) -> tuple[float, float, float, float] | None:
    """[ymin,xmin,ymax,xmax] veya sozluk varyantlarini normalize 0-1000'e indirger."""
    numbers: list[float] = []
    if isinstance(value, dict):
        lowered = {str(key).lower(): val for key, val in value.items()}

        def pick(*names):
            for name in names:
                if name in lowered:
                    return lowered[name]
            return None

        def has_all(*names) -> bool:
            return all(name in lowered for name in names)

        if has_all("ymin", "xmin", "ymax", "xmax"):
            numbers = [pick("ymin"), pick("xmin"), pick("ymax"), pick("xmax")]
        elif has_all("y1", "x1", "y2", "x2"):
            numbers = [pick("y1"), pick("x1"), pick("y2"), pick("x2")]
        elif has_all("top", "left", "bottom", "right"):
            numbers = [pick("top"), pick("left"), pick("bottom"), pick("right")]
        else:
            return None
    elif isinstance(value, (list, tuple)) and len(value) >= 4:
        numbers = list(value[:4])
    else:
        return None

    floats: list[float] = []
    for number in numbers:
        parsed = _as_float(number)
        if parsed is None:
            return None
        floats.append(parsed)

    if max(abs(number) for number in floats) <= 1.0:
        floats = [number * 1000.0 for number in floats]
    elif max(abs(number) for number in floats) > 1000.5:
        # Model piksel koordinati dondurmus olabilir; goruntuye gore normalize et.
        floats = [
            floats[0] / max(image_h, 1) * 1000.0,
            floats[1] / max(image_w, 1) * 1000.0,
            floats[2] / max(image_h, 1) * 1000.0,
            floats[3] / max(image_w, 1) * 1000.0,
        ]

    ymin, xmin, ymax, xmax = floats
    if ymax < ymin:
        ymin, ymax = ymax, ymin
    if xmax < xmin:
        xmin, xmax = xmax, xmin
    ymin = max(0.0, min(1000.0, ymin))
    xmin = max(0.0, min(1000.0, xmin))
    ymax = max(0.0, min(1000.0, ymax))
    xmax = max(0.0, min(1000.0, xmax))
    if (xmax - xmin) < MIN_BOX_SPAN or (ymax - ymin) < MIN_BOX_SPAN:
        return None
    return ymin, xmin, ymax, xmax


def _element_from_payload(payload) -> dict | None:
    payload = _select_payload(payload)
    if not isinstance(payload, dict):
        return None
    for key in _BBOX_KEYS:
        if key in payload:
            return payload
    return None


# --- Koordinat esleme ---------------------------------------------------------

def _map_to_mouse(bbox, monitor: dict, virtual: tuple[int, int, int, int]) -> dict:
    """Normalize kutuyu fare koordinat uzayina ve goruntu pikseline esler."""
    ymin, xmin, ymax, xmax = bbox
    left, top, width, height = virtual
    center_x = ((xmin + xmax) / 2.0) / 1000.0
    center_y = ((ymin + ymax) / 2.0) / 1000.0

    mouse_x = int(round(left + center_x * width))
    mouse_y = int(round(top + center_y * height))
    mouse_x = max(left, min(left + width - 1, mouse_x))
    mouse_y = max(top, min(top + height - 1, mouse_y))

    image_x = int(round(monitor.get("left", 0) + center_x * monitor.get("width", 1)))
    image_y = int(round(monitor.get("top", 0) + center_y * monitor.get("height", 1)))
    return {"x": mouse_x, "y": mouse_y,
            "image_x": image_x, "image_y": image_y}


# --- Insan benzeri fare hareketi ve tiklama ----------------------------------

_MOUSEEVENTF_LEFTDOWN = 0x0002
_MOUSEEVENTF_LEFTUP = 0x0004
_MOUSEEVENTF_RIGHTDOWN = 0x0008
_MOUSEEVENTF_RIGHTUP = 0x0010
_MOUSEEVENTF_MIDDLEDOWN = 0x0020
_MOUSEEVENTF_MIDDLEUP = 0x0040

_BUTTON_FLAGS = {
    "left": (_MOUSEEVENTF_LEFTDOWN, _MOUSEEVENTF_LEFTUP),
    "right": (_MOUSEEVENTF_RIGHTDOWN, _MOUSEEVENTF_RIGHTUP),
    "middle": (_MOUSEEVENTF_MIDDLEDOWN, _MOUSEEVENTF_MIDDLEUP),
}


def _smoothstep(t: float) -> float:
    """Ivmeli/yavaslayan insan benzeri zamanlama egrisi (0-1)."""
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)


def _human_move(target_x: int, target_y: int) -> None:
    """Fareyi hafif kavisli, ivmeli bir yolla hedefe goturur (isinlanma yok)."""
    if not _IS_WINDOWS:
        return
    user32 = ctypes.windll.user32
    start_x, start_y = _cursor_pos()
    distance = math.hypot(target_x - start_x, target_y - start_y)
    if distance < 1:
        return

    duration = max(0.16, min(0.65, 0.12 + distance / 2200.0))
    steps = max(10, min(70, int(distance / 12.0)))

    # Hafif kavis icin dik yonde kontrol noktasi (botluga benzemeyen yol).
    mid_x = (start_x + target_x) / 2.0
    mid_y = (start_y + target_y) / 2.0
    normal_x = -(target_y - start_y)
    normal_y = target_x - start_x
    normal_len = math.hypot(normal_x, normal_y) or 1.0
    curve = min(40.0, distance * 0.08) * (1.0 if random.random() < 0.5 else -1.0)
    control_x = mid_x + normal_x / normal_len * curve
    control_y = mid_y + normal_y / normal_len * curve

    for step in range(1, steps + 1):
        t = _smoothstep(step / float(steps))
        inv = 1.0 - t
        pos_x = inv * inv * start_x + 2.0 * inv * t * control_x + t * t * target_x
        pos_y = inv * inv * start_y + 2.0 * inv * t * control_y + t * t * target_y
        try:
            user32.SetCursorPos(int(round(pos_x)), int(round(pos_y)))
        except Exception:  # noqa: BLE001
            return
        time.sleep(duration / steps)

    try:
        user32.SetCursorPos(int(target_x), int(target_y))
    except Exception:  # noqa: BLE001
        pass
    time.sleep(0.04)


def _click(button: str = "left", double: bool = False) -> None:
    """Win32 mouse_event ile tiklar (DPI/monitor virtualizasyonundan bagimsiz)."""
    if not _IS_WINDOWS:
        raise RuntimeError("Fare kontrolu yalnizca Windows'ta desteklenir.")
    down, up = _BUTTON_FLAGS.get(button, _BUTTON_FLAGS["left"])
    user32 = ctypes.windll.user32
    clicks = 2 if double else 1
    for index in range(clicks):
        user32.mouse_event(down, 0, 0, 0, 0)
        time.sleep(random.uniform(0.035, 0.065))
        user32.mouse_event(up, 0, 0, 0, 0)
        if index + 1 < clicks:
            time.sleep(random.uniform(0.08, 0.14))


# --- Hata ayiklama goruntusu ------------------------------------------------

def _save_debug(png: bytes, bbox, monitor: dict) -> dict:
    paths: dict = {"raw": None, "annotated": None}
    try:
        from PIL import Image, ImageDraw

        out_dir = settings.data_dir / "screenshots"
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
        image = Image.open(io.BytesIO(png)).convert("RGB")
        raw_path = out_dir / f"vision_{stamp}.png"
        image.save(raw_path)
        paths["raw"] = str(raw_path)
        if bbox is not None:
            ymin, xmin, ymax, xmax = bbox
            width, height = image.size
            draw = ImageDraw.Draw(image)
            draw.rectangle(
                [int(xmin / 1000.0 * width), int(ymin / 1000.0 * height),
                 int(xmax / 1000.0 * width), int(ymax / 1000.0 * height)],
                outline=(0, 255, 0), width=max(2, width // 400),
            )
            annotated = out_dir / f"vision_{stamp}_box.png"
            image.save(annotated)
            paths["annotated"] = str(annotated)
    except Exception:  # noqa: BLE001
        pass
    return paths


# --- Ana tool fonksiyonu ------------------------------------------------------

def vision_click(target: str, double_click: bool = False, dry_run: bool = False,
                 button: str = "left", save_debug: bool = False) -> dict:
    """Hedefi Gemini ile bulur, DPI-kalibreli koordinata tiklar.

    Donus: her zaman dict. Basarida tiklanan koordinat + kutu + DPI bilgisi;
    hatada `success: False`, `stage` ve okunabilir `error` alani.
    """
    target = (target or "").strip()
    if not target:
        return {"success": False, "found": False, "stage": "input",
                "error": "Tiklanacak hedef tarifi bos olmamali."}
    if not _IS_WINDOWS:
        return {"success": False, "found": False, "stage": "platform",
                "error": "vision_click yalnizca Windows'ta calisir."}

    _enable_dpi_awareness()
    virtual = _virtual_screen()
    scale = _DPI_STATE.get("scale", 1.0)
    aware = _DPI_STATE.get("aware", False)

    # 1) Ekran goruntusu
    try:
        png, monitor = _capture()
    except ImportError:
        return {"success": False, "found": False, "stage": "capture",
                "error": "mss paketi kurulu degil ('pip install mss')."}
    except Exception as exc:  # noqa: BLE001
        log.exception("Ekran yakalanamadi: %s", exc)
        return {"success": False, "found": False, "stage": "capture",
                "error": f"Ekran goruntusu alinamadi: {exc}"}

    try:
        encoded, image_size, mime_type = _prepare_image(png)
    except Exception as exc:  # noqa: BLE001
        log.exception("Goruntu islenemedi: %s", exc)
        return {"success": False, "found": False, "stage": "encode",
                "error": f"Goruntu islenemedi: {exc}"}

    # 2) Gemini multimodal grounding
    try:
        raw_text, key_info = _ask_gemini(encoded, mime_type, target)
    except Exception as exc:  # noqa: BLE001
        log.exception("Gemini gorsel cagrisi basarisiz: %s", exc)
        try:
            from core.gemini_brain import _friendly_error

            message = _friendly_error(exc)
        except Exception:  # noqa: BLE001
            message = f"Gorsel analiz hatasi: {exc}"
        return {"success": False, "found": False, "stage": "api",
                "error": message, "model": settings.gemini_model}

    # 3) JSON ayristirma
    payload = _extract_json(raw_text)
    element = _element_from_payload(payload)
    debug_paths: dict = {}

    if element is None:
        if isinstance(payload, dict) and payload.get("found") is False:
            reason = str(payload.get("reason") or "Hedef ekranda gorunmuyor.")
            if save_debug:
                debug_paths = _save_debug(png, None, monitor)
            return {"success": False, "found": False, "stage": "grounding",
                    "error": f"'{target}' bulunamadi: {reason}",
                    "model": settings.gemini_model,
                    "key_index": key_info.get("active_index", 0) + 1,
                    **({"debug": debug_paths} if debug_paths else {})}
        log.warning("Gorsel yanit ayristirilamadi: %.400s", raw_text)
        if save_debug:
            debug_paths = _save_debug(png, None, monitor)
        return {"success": False, "found": False, "stage": "parse",
                "error": "Gemini yanitindan gecerli koordinat ayiklanamadi.",
                "raw": str(raw_text)[:400], "model": settings.gemini_model,
                **({"debug": debug_paths} if debug_paths else {})}

    bbox = _bbox_values(element.get(next(key for key in _BBOX_KEYS if key in element)),
                        image_size[0], image_size[1])
    if bbox is None:
        return {"success": False, "found": False, "stage": "bbox",
                "error": "Model gecersiz/sifir alanli bir kutu dondurdu.",
                "raw": json.dumps(element, ensure_ascii=False)[:400],
                "model": settings.gemini_model}

    confidence = _confidence_of(element)
    label = str(element.get("label") or element.get("name") or "")[:80]

    if save_debug:
        debug_paths = _save_debug(png, bbox, monitor)

    if confidence is not None and confidence < MIN_CONFIDENCE:
        return {"success": False, "found": True, "stage": "low_confidence",
                "error": (f"Guven dusuk ({confidence:.2f}); yanlis yere tiklamamak "
                          "icin islem yapilmadi. Hedefi daha net tarif edin."),
                "label": label, "confidence": confidence,
                "bbox_2d": [round(value, 2) for value in bbox],
                "model": settings.gemini_model,
                **({"debug": debug_paths} if debug_paths else {})}

    coords = _map_to_mouse(bbox, monitor, virtual)
    result = {
        "success": True,
        "found": True,
        "target": target,
        "label": label,
        "confidence": confidence,
        "bbox_2d": [round(value, 2) for value in bbox],
        "click": {
            "x": coords["x"], "y": coords["y"], "button": button,
            "double": bool(double_click), "performed": not dry_run,
        },
        "image": {
            "size": [image_size[0], image_size[1]],
            "monitor": {key: monitor.get(key) for key in ("left", "top", "width", "height")},
            "pixel_center": [coords["image_x"], coords["image_y"]],
        },
        "display": {
            "dpi_scale": scale, "dpi_aware": aware,
            "virtual_screen": {"left": virtual[0], "top": virtual[1],
                               "width": virtual[2], "height": virtual[3]},
        },
        "model": settings.gemini_model,
        "key_index": key_info.get("active_index", 0) + 1,
    }
    if debug_paths:
        result["debug"] = debug_paths

    if dry_run:
        result["message"] = (
            f"'{label or target}' bulundu ({coords['x']},{coords['y']}); "
            "dry_run oldugu icin tiklama yapilmadi."
        )
        return result

    # 4) Insan benzeri hareket + tiklama
    try:
        _human_move(coords["x"], coords["y"])
        _click(button, bool(double_click))
    except Exception as exc:  # noqa: BLE001
        log.exception("Fare islemi basarisiz: %s", exc)
        result.update({"success": False, "stage": "click",
                       "error": f"Fare islemi basarisiz: {exc}"})
        return result

    result["message"] = (
        f"'{label or target}' konumuna tiklandi ({coords['x']},{coords['y']}) "
        f"[DPI x{scale}]."
    )
    log.info("vision_click: %r -> %s,%s (label=%r conf=%s dpi=%s)",
             target, coords["x"], coords["y"], label, confidence, scale)
    return result
