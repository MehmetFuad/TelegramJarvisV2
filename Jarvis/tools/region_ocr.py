"""region_ocr — ekranin belirli bir bolgesini oku/analiz et.

Arac: bolge_oku(bolge=..., baslik=..., x/y/genislik/yukseklik=..., mod=..., soru=...)
  bolge: sol_ust, sag_ust, sol_alt, sag_alt, ust, alt, sol, sag, orta, tam
  baslik: bir pencere basligi (verilirse o pencerenin alani kullanilir)
  mod: "oku" (OCR ile metin) veya "analiz" (Gemini multimodal yorum, tiklamaz)

Tam ekran yerine sadece gerekli alani isler: daha hizli, daha az kirlilik,
daha az ekran goruntusu kotasi. Tesseract yoksa "oku" anlasilir hata verir;
"analiz" Tesseract'a ihtiyac duymaz.
"""
from __future__ import annotations

import logging
from datetime import datetime

from config import settings

log = logging.getLogger("jarvis.region")

BOLGE_OKU_SCHEMA = {
    "name": "bolge_oku",
    "description": (
        "Ekranin belirli bir bolgesini okur veya analiz eder. bolge: sol_ust, "
        "sag_ust, sol_alt, sag_alt, ust, alt, sol, sag, orta, tam. baslik "
        "verilirse o pencerenin alani kullanilir. mod='oku' OCR ile metin, "
        "mod='analiz' Gemini ile yorum (fareye dokunmaz). Ornekler: 'ekranin "
        "sag ustundeki yaziyi oku', 'su pencereyi analiz et'."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "bolge": {
                "type": "string",
                "enum": ["sol_ust", "sag_ust", "sol_alt", "sag_alt", "ust",
                         "alt", "sol", "sag", "orta", "tam"],
                "description": "Ekran bolgesi (varsayilan tam).",
            },
            "baslik": {
                "type": "string",
                "description": "Pencere basligi/parcasi (verilirse bolge yerine bu pencere).",
            },
            "x": {"type": "integer", "description": "Bolge sol kenari (piksel)."},
            "y": {"type": "integer", "description": "Bolge ust kenari (piksel)."},
            "genislik": {"type": "integer", "description": "Bolge genisligi (piksel)."},
            "yukseklik": {"type": "integer", "description": "Bolge yuksekligi (piksel)."},
            "mod": {
                "type": "string",
                "enum": ["oku", "analiz"],
                "description": "oku=OCR metin, analiz=Gemini yorum (varsayilan oku).",
            },
            "soru": {"type": "string", "description": "analiz icin ozel soru (opsiyonel)."},
        },
    },
}


def _quarter(left, top, width, height, horizontal, vertical):
    half_w, half_h = width // 2, height // 2
    x = left + (half_w if horizontal == "sag" else 0)
    y = top + (half_h if vertical == "alt" else 0)
    w = width - half_w if horizontal == "sag" else half_w
    h = height - half_h if vertical == "alt" else half_h
    return x, y, w, h


def _screen_region(bolge: str, x, y, genislik, yukseklik) -> dict | None:
    if all(value is not None for value in (x, y, genislik, yukseklik)):
        return {"left": int(x), "top": int(y),
                "width": max(1, int(genislik)), "height": max(1, int(yukseklik))}
    try:
        import mss

        with mss.mss() as sct:
            monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
    except Exception as exc:  # noqa: BLE001
        log.warning("Monitor alinamadi: %s", exc)
        return None
    left, top = int(monitor.get("left", 0)), int(monitor.get("top", 0))
    width, height = int(monitor.get("width", 1920)), int(monitor.get("height", 1080))
    key = (bolge or "tam").strip().lower()
    if key == "tam":
        return {"left": left, "top": top, "width": width, "height": height}
    if key == "sol":
        return {"left": left, "top": top, "width": width // 2, "height": height}
    if key == "sag":
        return {"left": left + width // 2, "top": top,
                "width": width - width // 2, "height": height}
    if key == "ust":
        return {"left": left, "top": top, "width": width, "height": height // 2}
    if key == "alt":
        return {"left": left, "top": top + height // 2,
                "width": width, "height": height - height // 2}
    if key == "orta":
        return {"left": left + width // 4, "top": top + height // 4,
                "width": max(1, width // 2), "height": max(1, height // 2)}
    if key == "sol_ust":
        qx, qy, qw, qh = _quarter(left, top, width, height, "sol", "ust")
        return {"left": qx, "top": qy, "width": qw, "height": qh}
    if key == "sag_ust":
        qx, qy, qw, qh = _quarter(left, top, width, height, "sag", "ust")
        return {"left": qx, "top": qy, "width": qw, "height": qh}
    if key == "sol_alt":
        qx, qy, qw, qh = _quarter(left, top, width, height, "sol", "alt")
        return {"left": qx, "top": qy, "width": qw, "height": qh}
    if key == "sag_alt":
        qx, qy, qw, qh = _quarter(left, top, width, height, "sag", "alt")
        return {"left": qx, "top": qy, "width": qw, "height": qh}
    return {"left": left, "top": top, "width": width, "height": height}


def _capture(rect: dict) -> bytes:
    import mss
    import mss.tools

    with mss.mss() as sct:
        shot = sct.grab(rect)
        return mss.tools.to_png(shot.rgb, shot.size)


def _analyze(png: bytes, soru: str) -> str:
    from google.genai import types

    from core.gemini_brain import generate_with_failover

    from tools.vision_click import _prepare_image

    encoded, _size, mime_type = _prepare_image(png)
    prompt = (
        "Sen JARVIS adli Turkce konusan bir masaustu asistanisin. Asagidaki "
        "ekran bolgesini incele ve kullaniciya net Turkce bir analiz sun. "
        "Gorunen pencereler, yazilar, hata mesajlari, grafikler ve onemli "
        "ayrintilari acikla. Tahmin etme; sadece gordugunu yaz. Kisisel/gizli "
        "bilgi varsa tekrarlamak yerine 'hassas bilgi gorunuyor' de.\n"
        f"Kullanici sorusu: {soru or 'Bu bolgede ne var, detayli anlat.'}"
    )

    def call(client, _index):
        return client.models.generate_content(
            model=settings.gemini_model,
            contents=[types.Content(role="user", parts=[
                types.Part.from_text(text=prompt),
                types.Part.from_bytes(data=encoded, mime_type=mime_type),
            ])],
            config=types.GenerateContentConfig(temperature=0.2),
        )

    response = generate_with_failover(call)
    return (getattr(response, "text", None) or "").strip()


def bolge_oku(bolge: str = "tam", baslik: str = "", x=None, y=None,
              genislik=None, yukseklik=None, mod: str = "oku",
              soru: str = "") -> dict:
    mode = (mod or "oku").strip().lower()

    if (baslik or "").strip():
        try:
            from tools.window_manager import _enum_windows, _find_matches

            matches, all_windows = _find_matches(baslik)
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "error": f"Pencere aranamadi: {exc}"}
        if not matches:
            return {"success": False, "not_found": True,
                    "error": f"'{baslik}' basligiyla pencere bulunamadi.",
                    "available_windows": [w["title"] for w in all_windows[:10]]}
        if len(matches) > 1:
            return {
                "ambiguous": True,
                "prompt_text": f"'{baslik}' icin birden fazla pencere var, hangisi?",
                "options": [{"id": str(i), "label": w["title"],
                             "hwnd": w["hwnd"]}
                            for i, w in enumerate(matches[:8], start=1)],
                "tool_name": "bolge_oku",
                "base_args": {"mod": mode, "soru": soru},
                "choice_param": "baslik",
            }
        rect_info = matches[0]["rect"]
        rect = {"left": rect_info["left"], "top": rect_info["top"],
                "width": max(1, rect_info["width"]),
                "height": max(1, rect_info["height"])}
    else:
        rect = _screen_region(bolge, x, y, genislik, yukseklik)
        if rect is None:
            return {"success": False, "error": "Ekran bolgesi belirlenemedi."}

    try:
        png = _capture(rect)
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"Ekran bolgesi yakalanamadi: {exc}"}

    screenshot = None
    try:
        out_dir = settings.data_dir / "screenshots"
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"bolge_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        path.write_bytes(png)
        screenshot = str(path)
    except OSError:
        pass

    if mode == "analiz":
        try:
            analysis = _analyze(png, soru)
        except Exception as exc:  # noqa: BLE001
            try:
                from core.gemini_brain import _friendly_error

                message = _friendly_error(exc)
            except Exception:  # noqa: BLE001
                message = f"Analiz hatasi: {exc}"
            return {"success": False, "error": message, "region": rect}
        if not analysis:
            return {"success": False, "error": "Gemini bos analiz dondurdu.",
                    "region": rect}
        return {"success": True, "mode": "analiz", "region": rect,
                "analysis": analysis, "screenshot": screenshot,
                "message": "Ekran bolgesi analiz edildi."}

    try:
        from tools.screen_vision import _run_ocr

        items, engine = _run_ocr(png)
    except BaseException as exc:  # noqa: BLE001
        return {"success": False, "error": str(exc), "region": rect,
                "screenshot": screenshot}

    for item in items:
        item["x"] = int(item.get("x", 0)) + int(rect["left"])
        item["y"] = int(item.get("y", 0)) + int(rect["top"])
    text = "\n".join(item.get("text", "") for item in items[:200])
    return {"success": True, "mode": "oku", "engine": engine,
            "region": rect, "count": len(items), "texts": items[:200],
            "text": text[:6000], "screenshot": screenshot,
            "message": f"Bolgede {len(items)} metin ogesi okundu."}
