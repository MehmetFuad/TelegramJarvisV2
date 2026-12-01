"""screen_vision — OCR ile ekran okuma + koordinat bazli akilli tiklama.

Mimari:
- read_screen(): ekran goruntusu alir (mss) -> OCR motoru ile tum metinleri
  ve kutularini doner. Motor onceligi: EasyOCR (kuruluysa, en dogru) ->
  pytesseract (Tesseract kuruluysa) -> hata mesaji (kurulum yonergesiyle).
- find_text_coordinates(target): hedef metne fuzzy eslesen kutunun merkez
  (x, y) koordinatini doner.
- click_text(target): bul + pyautogui ile tikla. Tiklama sonrasi dogrulama
  icin yeni goruntu alinmaz (hizli akis); gerekiyorsa cagiran tekrar okur.

Kurulum (ik isnan birini sec):
  pip install easyocr            # agir (torch) ama en dogru, kurulum gerekmez
  pip install pytesseract Pillow opencv-python
  # + Tesseract indir: https://github.com/UB-Mannheim/tesseract/wiki
  #   (PATH'e eklemesen de olur: JARVIS, Program Files'taki v4+ binary'yi
  #   otomatik bulur; PATH'teki eski v3'u ezer. Turkce dil dosyasi yoksa
  #   ilk kullanimda otomatik indirilir.)

Bu modulun hicbir fonksiyonu yonetici izni istemez.
"""
from __future__ import annotations

import difflib
import io
import logging
import os
import shutil
import subprocess
import tempfile
import time
from datetime import datetime
from pathlib import Path

from config import settings

log = logging.getLogger("jarvis.vision")

TUR_URL = "https://github.com/tesseract-ocr/tessdata_fast/raw/main/tur.traineddata"

_KNOWN_TESS_PATHS = (
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
)

_TESS_STATE: dict = {"ready": False, "binary": "", "version": "", "lang": "eng"}


def _version_of(binary: str) -> tuple[int, str]:
    """Binary'nin major surumunu doner; calismazsa (-1, '')."""
    try:
        proc = subprocess.run([binary, "--version"], capture_output=True, text=True,
                              errors="replace", timeout=10)
        first = (proc.stdout or "").strip().splitlines()
        if not first:
            return -1, ""
        import re

        match = re.search(r"(\d+)\.(\d+)", first[0])
        if not match:
            return -1, first[0][:40]
        return int(match.group(1)), first[0][:60]
    except Exception:  # noqa: BLE001
        return -1, ""


def _candidate_binaries() -> list[str]:
    """PATH + bilinen yollar + TESSDATA_PREFIX komsusundaki tesseract.exe'ler."""
    found: list[str] = []
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        candidate = Path(directory.strip().strip('"')) / "tesseract.exe"
        if candidate.is_file():
            found.append(str(candidate))
    for known in _KNOWN_TESS_PATHS:
        if Path(known).is_file() and known not in found:
            found.append(known)
    prefix = os.environ.get("TESSDATA_PREFIX", "").strip().strip('"')
    if prefix:
        candidate = str(Path(prefix) / "tesseract.exe")
        if Path(candidate).is_file() and candidate not in found:
            found.append(candidate)
    return found


def _ensure_tessdata(lang_dir: Path, src_tessdata: Path) -> str:
    """data/tessdata'yi hazirla: eng/osd kopyala, tur yoksa indir.

    Donus: kullanilacak dil kodu ("tur+eng" veya "eng").
    """
    lang_dir.mkdir(parents=True, exist_ok=True)
    for name in ("eng.traineddata", "osd.traineddata"):
        target = lang_dir / name
        if not target.is_file() or target.stat().st_size == 0:
            src = src_tessdata / name
            try:
                if src.is_file():
                    shutil.copyfile(src, target)
            except OSError:
                pass
    tur = lang_dir / "tur.traineddata"
    if not tur.is_file() or tur.stat().st_size < 100_000:
        try:
            import requests

            resp = requests.get(TUR_URL, timeout=60)
            resp.raise_for_status()
            if len(resp.content) > 100_000:
                tur.write_bytes(resp.content)
                log.info("tur.traineddata indirildi (%d bayt).", len(resp.content))
        except Exception as exc:  # noqa: BLE001
            log.warning("tur indirilemedi, eng ile devam: %s", exc)
    # CLI 'tsv' ciktisi icin configs klasoru gerekir (izole tessdata'ya kopyala).
    source_configs = src_tessdata / "configs"
    target_configs = lang_dir / "configs"
    if source_configs.is_dir() and not target_configs.is_dir():
        try:
            shutil.copytree(source_configs, target_configs)
        except OSError as exc:
            log.warning("tessdata/configs kopyalanamadi: %s", exc)
    if tur.is_file() and tur.stat().st_size > 100_000:
        return "tur+eng"
    return "eng"


def _ensure_tesseract() -> dict:
    """En iyi Tesseract binary'yi sec + izole tessdata hazirla (sonucu cache'ler).

    pytesseract ZORUNLU DEGILDIR: kurulu/broken ise (orn. pandas/numpy cakismasi)
    dogrudan Tesseract CLI kullanilir. Donus: {"binary","version","lang"}.
    Tesseract v4+ yoksa RuntimeError yukseltir.
    """
    if _TESS_STATE.get("ready"):
        return _TESS_STATE
    pytesseract = None
    try:
        import pytesseract  # noqa: F401
    except Exception:  # noqa: BLE001 — pandas/numpy dahil her turlu import hatasi
        pytesseract = None

    best, best_major, best_ver = "", -1, ""
    for candidate in _candidate_binaries():
        major, ver = _version_of(candidate)
        if major > best_major:
            best, best_major, best_ver = candidate, major, ver
    if best_major < 4:
        raise RuntimeError(
            "Kullanilabilir Tesseract (v4+) bulunamadi. "
            "Kur: https://github.com/UB-Mannheim/tesseract/wiki "
            "(PATH'e eklemene gerek yok, JARVIS otomatik bulur)."
        )
    # Izole tessdata: sistemin kirli TESSDATA_PREFIX'inden etkilenme.
    lang_dir = settings.data_dir / "tessdata"
    src_tessdata = Path(best).parent / "tessdata"
    lang = _ensure_tessdata(lang_dir, src_tessdata)

    if pytesseract is not None:
        try:
            pytesseract.pytesseract.tesseract_cmd = best
        except Exception:  # noqa: BLE001
            pass
    os.environ["TESSDATA_PREFIX"] = str(lang_dir) + os.sep
    _TESS_STATE.update({"ready": True, "binary": best, "version": best_ver, "lang": lang})
    log.info("Tesseract hazir: %s | %s | dil=%s", best, best_ver, lang)
    return _TESS_STATE


def _preprocess(png: bytes):
    """OCR oncesi iyilestirme: gri ton + 2x buyutme (kucuk ekran yazilari icin).

    Donus: (goruntu, olcek). Koordinatlari gercek ekrana cevirmek icin
    olcege bolmek gerekir.
    """
    from PIL import Image

    img = Image.open(io.BytesIO(png)).convert("L")
    width, height = img.size
    if max(width, height) < 3000:
        img = img.resize((width * 2, height * 2), Image.LANCZOS)
        return img, 2.0
    return img, 1.0

READ_SCREEN_SCHEMA = {
    "name": "read_screen",
    "description": (
        "Ekrandaki tum yazilari OCR ile okur ve metin + koordinat listesi doner. "
        "Bir dugmeyi/metni bulup tiklamadan once kesif icin kullan. "
        "Donus: {texts: [{text, x, y, confidence}]}."
    ),
    "parameters": {
        "type": "object",
        "properties": {},
    },
}

CLICK_TEXT_SCHEMA = {
    "name": "click_text",
    "description": (
        "Ekranda gorunen bir yaziyi/dugmeyi OCR ile bulup fareyle tiklar. "
        "Ornek: click_text(target='Gonder') veya click_text(target='Annem'). "
        "Ismi ESLESEN hedefe tiklar; yakin eslesme yoksa tiklama yapmaz, "
        "alternatifleri listeler. OCR calismiyorsa hata doner; o durumda "
        "kullanicidan bolge isteyip click_at ile tikla."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "target": {
                "type": "string",
                "description": "Ekranda aranacak yazi (kismi yazim yeterli, orn. 'Gonder').",
            },
            "double_click": {
                "type": "boolean",
                "description": "True ise cift tiklar (varsayilan false).",
            },
        },
        "required": ["target"],
    },
}

CLICK_AT_SCHEMA = {
    "name": "click_at",    "description": (
        "Ekranin verilen (x, y) koordinatina fareyle tiklar. OCR calismadiginda "
        "veya kullanici bolge tarif ettiginde kullan. Ornek: kullanici 'sag ustte' "
        "dediyse once take_screenshot ile goruntuyu alip konumu tahmin et, "
        "sonra click_at(x=..., y=...) ile tikla. Koordinatlar birincil monitor "
        "pikseli cinsindendir."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "x": {
                "type": "integer",
                "description": "Yatay piksel koordinati (soldan).",
            },
            "y": {
                "type": "integer",
                "description": "Dikey piksel koordinati (ustten).",
            },
            "double_click": {
                "type": "boolean",
                "description": "True ise cift tiklar (varsayilan false).",
            },
        },
        "required": ["x", "y"],
    },
}

SCREEN_ANALYZE_SCHEMA = {
    "name": "ekran_analizi",
    "description": (
        "Ekrani GEMINI MULTIMODAL ile analiz eder; fareye DOKUNMAZ. Kullanici "
        "'ekranda ne var', 'bu hata ne diyor', 'grafigi yorumla' dediginde "
        "kullan. Istenirse belirli bir soruya odaklanir ve detayli Turkce "
        "aciklama doner."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "soru": {
                "type": "string",
                "description": "Ekranla ilgili ozel soru (opsiyonel).",
            },
        },
    },
}

SCREEN_VERIFY_SCHEMA = {
    "name": "ekran_dogrula",
    "description": (
        "Bir GUI isleminin hedefe ulasip ulasmadigini ekran goruntusuyle "
        "dogrular. Ajan modunda her tiklama/yazma/yenileme sonrasinda kullan: "
        "hedef='Uygulama acildi mi' gibi. JSON benzeri sonuc doner: "
        "dogrulandi, aciklama, sonraki_adim."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "hedef": {
                "type": "string",
                "description": "Ekranda dogrulanacak hedef/durum.",
            },
        },
        "required": ["hedef"],
    },
}

_EASYOCR_READER = None
FUZZY_THRESHOLD = 0.55


# --- Ekran goruntusu -------------------------------------------------------

def _screenshot_bytes() -> bytes | None:
    """Birincil monitorun PNG baytlarini doner (mss)."""
    try:
        import mss
    except ImportError:
        return None
    try:
        with mss.mss() as sct:
            shot = sct.grab(sct.monitors[1])
            import mss.tools

            return mss.tools.to_png(shot.rgb, shot.size)
    except Exception:  # noqa: BLE001
        return None


def _screenshot_path() -> Path:
    out_dir = settings.data_dir / "screenshots"
    out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir / f"vision_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"


# --- OCR motorlari ----------------------------------------------------------

def _ocr_easyocr(png: bytes) -> list[dict]:
    """EasyOCR: [(bbox, text, conf)] -> standart liste. Agir ama kurulum gerektirmez."""
    global _EASYOCR_READER
    import numpy as np
    from PIL import Image

    try:
        import easyocr
    except ImportError as exc:
        raise RuntimeError("EasyOCR kurulu degil.") from exc
    if _EASYOCR_READER is None:
        _EASYOCR_READER = easyocr.Reader(["tr", "en"], gpu=False, verbose=False)
    img = Image.open(io.BytesIO(png)).convert("RGB")
    arr = np.array(img)
    raw = _EASYOCR_READER.readtext(arr)
    out = []
    for bbox, text, conf in raw:
        text = (text or "").strip()
        if not text:
            continue
        xs = [p[0] for p in bbox]
        ys = [p[1] for p in bbox]
        out.append({
            "text": text,
            "x": int((min(xs) + max(xs)) / 2),
            "y": int((min(ys) + max(ys)) / 2),
            "confidence": round(float(conf), 3),
        })
    return out


def _ocr_tesseract(png: bytes) -> list[dict]:
    """Tesseract ile kelime kutulari (pytesseract varsa onu, yoksa CLI kullanir).

    pytesseract, pandas/numpy cakismasi gibi nedenlerle import edilemiyorsa
    dogrudan `tesseract.exe ... tsv` cagrilir. Her iki yol ayni formati doner.
    """
    try:
        import pytesseract
    except Exception:  # noqa: BLE001 — pandas/numpy dahil
        return _ocr_tesseract_cli(png)
    state = _ensure_tesseract()  # binary + dil burada netlesir
    img, scale = _preprocess(png)
    data = None
    last_err: BaseException | None = None
    for lang in (state["lang"], "eng"):
        try:
            data = pytesseract.image_to_data(img, lang=lang, output_type=pytesseract.Output.DICT)
            break
        except BaseException as exc:  # noqa: BLE001 — SystemExit dahil
            last_err = exc
            continue
    if data is None:
        log.warning("pytesseract basarisiz (%s); Tesseract CLI'ya geciliyor.", last_err)
        return _ocr_tesseract_cli(png)
    out = []
    n = len(data.get("text", []))
    for i in range(n):
        try:
            conf = float(data["conf"][i])
        except (ValueError, TypeError):
            conf = -1.0
        text = (data["text"][i] or "").strip()
        if not text or conf < 30:
            continue
        try:
            # Buyutulmus goruntudeki koordinati gercek ekrana indir.
            x = int((data["left"][i] + data["width"][i] // 2) / scale)
            y = int((data["top"][i] + data["height"][i] // 2) / scale)
        except (ValueError, TypeError, KeyError):
            continue
        out.append({"text": text, "x": x, "y": y, "confidence": round(conf / 100.0, 3)})
    # Tesseract kelime kelime doner; yakin kelimeleri satir olarak birlestir.
    # Birlestirme toleransi da olcege gore ayarlanir.
    return _merge_words(out, y_tol=int(12 * scale) if scale > 1 else 12)


def _parse_tesseract_tsv(tsv: str, scale: float) -> list[dict]:
    """Tesseract CLI'nin TSV ciktisini standart kelime listesine cevirir."""
    words: list[dict] = []
    for line in (tsv or "").splitlines():
        parts = line.split("\t")
        if len(parts) < 12 or parts[0].strip() != "5":
            continue
        text = parts[11].strip()
        if not text:
            continue
        try:
            left = int(parts[6])
            top = int(parts[7])
            width = int(parts[8])
            height = int(parts[9])
            conf = float(parts[10])
        except (ValueError, TypeError):
            continue
        if conf < 30:
            continue
        x = int((left + width // 2) / scale)
        y = int((top + height // 2) / scale)
        words.append({"text": text, "x": x, "y": y,
                      "confidence": round(conf / 100.0, 3)})
    return _merge_words(words, y_tol=int(12 * scale) if scale > 1 else 12)


def _ocr_tesseract_cli(png: bytes) -> list[dict]:
    """pytesseract olmadan Tesseract binary'sini dogrudan (TSV) calistirir."""
    state = _ensure_tesseract()
    img, scale = _preprocess(png)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as handle:
            temp_path = handle.name
        img.save(temp_path, format="PNG")
        last_error = ""
        for lang in (state["lang"], "eng"):
            command = [state["binary"], temp_path, "stdout", "-l", lang,
                       "--psm", "3", "tsv"]
            kwargs: dict = {
                "capture_output": True, "text": True, "encoding": "utf-8",
                "errors": "replace", "timeout": 90,
            }
            if os.name == "nt":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.run(command, **kwargs)
            if proc.returncode == 0 and (proc.stdout or "").strip():
                return _parse_tesseract_tsv(proc.stdout, scale)
            last_error = (proc.stderr or "").strip()[:300] or f"cikis kodu {proc.returncode}"
        raise RuntimeError(f"Tesseract CLI hatasi: {last_error}")
    except FileNotFoundError as exc:
        raise RuntimeError(f"Tesseract calistirilamadi: {exc}") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Tesseract OCR zaman asimina ugradi.") from exc
    finally:
        if temp_path:
            try:
                os.unlink(temp_path)
            except OSError:
                pass


def _merge_words(words: list[dict], y_tol: int = 12) -> list[dict]:
    """Ayni satirdaki kelimeleri tek satir metnine birlestir (tiklama icin daha iyi)."""
    if not words:
        return words
    rows: list[list[dict]] = []
    for w in sorted(words, key=lambda d: (d["y"], d["x"])):
        placed = False
        for row in rows:
            if abs(row[0]["y"] - w["y"]) <= y_tol:
                row.append(w)
                placed = True
                break
        if not placed:
            rows.append([w])
    merged = []
    for row in rows:
        row.sort(key=lambda d: d["x"])
        merged.append({
            "text": " ".join(d["text"] for d in row),
            "x": sum(d["x"] for d in row) // len(row),
            "y": sum(d["y"] for d in row) // len(row),
            "confidence": round(sum(d["confidence"] for d in row) / len(row), 3),
        })
    return merged


def _run_ocr(png: bytes) -> tuple[list[dict], str]:
    """Mevcut ilk motorla OCR yapar; (sonuclar, motor_adi) doner.

    Tum motor hatalari RuntimeError'a cevrilir (SystemExit dahil) ki
    bot process'i hicbir sartta olmesin.
    """
    try:
        import easyocr  # noqa: F401
        return _ocr_easyocr(png), "easyocr"
    except ImportError:
        pass
    except BaseException as exc:  # noqa: BLE001
        raise RuntimeError(f"EasyOCR hatasi: {exc}") from exc
    # pytesseract kurulu olmasa da Tesseract binary'si varsa CLI ile calisir.
    try:
        _ensure_tesseract()
    except RuntimeError:
        pass
    else:
        try:
            return _ocr_tesseract(png), "tesseract"
        except BaseException as exc:  # noqa: BLE001 — SystemExit dahil
            raise RuntimeError(f"Tesseract hatasi: {exc}") from exc
    raise RuntimeError(
        "OCR motoru bulunamadi. Kurun: 'pip install pytesseract Pillow' "
        "+ Tesseract (https://github.com/UB-Mannheim/tesseract/wiki) "
        "veya 'pip install easyocr'."
    )


# --- Fuzzy eslesme ------------------------------------------------------------

def _score(query: str, candidate: str) -> float:
    q = query.lower().strip()
    c = candidate.lower().strip()
    if not q or not c:
        return 0.0
    if q == c:
        return 1.0
    if q in c:
        return 0.9
    try:
        from rapidfuzz import fuzz

        return max(
            difflib.SequenceMatcher(None, q, c).ratio(),
            fuzz.token_set_ratio(q, c) / 100.0,
            fuzz.partial_ratio(q, c) / 100.0,
        )
    except ImportError:
        return difflib.SequenceMatcher(None, q, c).ratio()


def find_text_coordinates(target: str, items: list[dict] | None = None) -> dict:
    """Hedef metnin ekran koordinatini bulur (tiklamaz).

    Donus: {"found": True, "x","y","matched_text","score"} veya
           {"found": False, "alternatives": [...]}.
    """
    target = (target or "").strip()
    if not target:
        return {"found": False, "error": "Aranacak metin bos olmamali."}
    if items is None:
        png = _screenshot_bytes()
        if png is None:
            return {"success": False, "found": False,
                    "error": "mss paketi kurulu degil ('pip install mss')."}
        try:
            items, _engine = _run_ocr(png)
        except BaseException as exc:  # noqa: BLE001 — SystemExit dahil, bot yasamali
            return {"success": False, "found": False, "error": str(exc)}
    scored = [(d, _score(target, d.get("text", ""))) for d in items]
    scored = [(d, s) for (d, s) in scored if s >= FUZZY_THRESHOLD]
    scored.sort(key=lambda item: item[1], reverse=True)
    if not scored:
        alts = sorted([d.get("text", "") for d in (items or []) if d.get("text")])[:10]
        return {"found": True if False else False, "alternatives": alts,
                "message": f"'{target}' ekranda bulunamadi."}
    best, score = scored[0]
    return {"found": True, "x": int(best["x"]), "y": int(best["y"]),
            "matched_text": best.get("text", ""), "score": round(float(score), 3)}


# --- Tool fonksiyonlari ---------------------------------------------------------

def read_screen() -> dict:
    """Ekrani OCR ile okur; metin + koordinat listesi doner."""
    png = _screenshot_bytes()
    if png is None:
        return {"success": False, "error": "mss paketi kurulu degil ('pip install mss')."}
    path = _screenshot_path()
    try:
        path.write_bytes(png)
    except OSError:
        pass
    try:
        items, engine = _run_ocr(png)
    except BaseException as exc:  # noqa: BLE001 — SystemExit dahil
        return {"success": False, "error": str(exc)}
    return {"success": True, "engine": engine, "count": len(items),
            "texts": items, "screenshot": str(path)}


def click_text(target: str, double_click: bool = False) -> dict:
    """Hedef metni bulup tiklar. Eslesme yoksa tiklama YAPMAZ."""
    target = (target or "").strip()
    if not target:
        return {"success": False, "error": "Tiklanacak metin bos olmamali."}
    png = _screenshot_bytes()
    if png is None:
        return {"success": False, "error": "mss paketi kurulu degil ('pip install mss')."}
    try:
        import pyautogui
    except ImportError:
        return {"success": False, "error": "pyautogui paketi kurulu degil ('pip install pyautogui')."}
    try:
        items, engine = _run_ocr(png)
    except BaseException as exc:  # noqa: BLE001 — SystemExit dahil
        return {"success": False, "error": str(exc)}
    found = find_text_coordinates(target, items)
    if not found.get("found"):
        return {"success": False, "error": f"'{target}' ekranda bulunamadi.",
                "alternatives": found.get("alternatives", [])[:10]}
    x, y = int(found["x"]), int(found["y"])
    try:
        pyautogui.moveTo(x, y, duration=0.25)
        time.sleep(0.1)
        if double_click:
            pyautogui.doubleClick(x, y)
        else:
            pyautogui.click(x, y)
        return {"success": True, "x": x, "y": y,
                "matched_text": found.get("matched_text", ""),
                "score": found.get("score", 0.0), "engine": engine,
                "message": f"'{found.get('matched_text', target)}' konumuna tiklandi ({x},{y})."}
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"Tiklama basarisiz: {exc}"}


def click_at(x: int, y: int, double_click: bool = False) -> dict:
    """Verilen koordinata tiklar (OCR gerekmez). Ekran disina tiklama yapmaz."""
    try:
        x, y = int(x), int(y)
    except (TypeError, ValueError):
        return {"success": False, "error": "Koordinatlar sayi olmali."}
    try:
        import pyautogui
    except ImportError:
        return {"success": False, "error": "pyautogui paketi kurulu degil ('pip install pyautogui')."}
    try:
        width, height = pyautogui.size()
        if not (0 <= x < width and 0 <= y < height):
            return {"success": False,
                    "error": f"Koordinat ekran disinda ({x},{y}; ekran {width}x{height})."}
        pyautogui.moveTo(x, y, duration=0.25)
        time.sleep(0.1)
        if double_click:
            pyautogui.doubleClick(x, y)
        else:
            pyautogui.click(x, y)
        return {"success": True, "x": x, "y": y,
                "message": f"({x},{y}) konumuna tiklandi."}
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"Tiklama basarisiz: {exc}"}


def ekran_analizi(soru: str = "") -> dict:
    """Ekrani Gemini multimodal ile yorumlar (tiklama yapmaz)."""
    soru = (soru or "").strip()
    png = _screenshot_bytes()
    if png is None:
        return {"success": False,
                "error": "mss paketi kurulu degil ('pip install mss')."}
    try:
        from tools.vision_click import _prepare_image

        encoded, image_size, mime_type = _prepare_image(png)
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"Goruntu hazirlanamadi: {exc}"}
    try:
        from google.genai import types

        from core.gemini_brain import generate_with_failover

        prompt = (
            "Sen JARVIS adli Turkce konusan bir masaustu asistanisin. Asagidaki "
            "ekran goruntusunu incele ve kullaniciya detayli, net Turkce bir "
            "analiz sun. Gorunen uygulamalar, pencereler, hata mesajlari, "
            "grafikler, tablolar ve onemli ayrintilari acikla. Ekranda kisisel/"
            "gizli bilgi varsa tekrarlamak yerine 'hassas bilgi gorunuyor' de. "
            "Tahmin etme; sadece gordugunu yaz.\n"
            f"Kullanici sorusu: {soru or 'Su an ekranda ne var, detayli anlat.'}"
        )

        def call(client, _index):
            return client.models.generate_content(
                model=settings.gemini_model,
                contents=[types.Content(
                    role="user",
                    parts=[
                        types.Part.from_text(text=prompt),
                        types.Part.from_bytes(data=encoded, mime_type=mime_type),
                    ],
                )],
                config=types.GenerateContentConfig(temperature=0.2),
            )

        response = generate_with_failover(call)
        text = (getattr(response, "text", None) or "").strip()
        if not text:
            return {"success": False, "error": "Gemini bos analiz dondurdu."}
        return {"success": True, "analysis": text,
                "image_size": list(image_size), "model": settings.gemini_model}
    except Exception as exc:  # noqa: BLE001
        try:
            from core.gemini_brain import _friendly_error

            message = _friendly_error(exc)
        except Exception:  # noqa: BLE001
            message = f"Ekran analizi hatasi: {exc}"
        return {"success": False, "error": message}


def ekran_dogrula(hedef: str) -> dict:
    """Bir GUI hedefinin ekranda gerceklesip gerceklesmedigini dogrular."""
    hedef = (hedef or "").strip()
    if not hedef:
        return {"success": False, "error": "Dogrulanacak hedef bos olmamali."}
    png = _screenshot_bytes()
    if png is None:
        return {"success": False, "error": "mss paketi kurulu degil."}
    try:
        from tools.vision_click import _extract_json, _prepare_image

        encoded, _size, mime_type = _prepare_image(png)
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"Goruntu hazirlanamadi: {exc}"}
    try:
        from google.genai import types

        from core.gemini_brain import generate_with_failover

        prompt = (
            "You are a GUI verification engine. Look at the screenshot and decide "
            f"whether this goal has been achieved: {hedef}\n"
            "Return ONLY JSON: "
            '{"dogrulandi": true|false, "confidence": 0.0, "aciklama": "...", '
            '"sonraki_adim": "..."} '
            "Write aciklama/sonraki_adim in the user's language. No markdown."
        )

        def call(client, _index):
            return client.models.generate_content(
                model=settings.gemini_model,
                contents=[types.Content(
                    role="user",
                    parts=[types.Part.from_text(text=prompt),
                           types.Part.from_bytes(data=encoded, mime_type=mime_type)],
                )],
                config=types.GenerateContentConfig(temperature=0.0),
            )

        response = generate_with_failover(call)
        text = (getattr(response, "text", None) or "").strip()
        payload = _extract_json(text)
        if not isinstance(payload, dict):
            return {"success": False, "error": "Dogrulama yaniti ayristirilamadi.",
                    "raw": text[:300]}
        verified = bool(payload.get("dogrulandi", payload.get("verified", False)))
        try:
            confidence = float(payload.get("confidence", 0))
        except (TypeError, ValueError):
            confidence = 0.0
        return {
            "success": True,
            "dogrulandi": verified,
            "confidence": max(0.0, min(1.0, confidence)),
            "aciklama": str(payload.get("aciklama") or payload.get("explanation") or ""),
            "sonraki_adim": str(payload.get("sonraki_adim") or payload.get("next_step") or ""),
            "summary": ("Hedefe ulasildi." if verified else "Hedefe henuz ulasilmadi."),
        }
    except Exception as exc:  # noqa: BLE001
        try:
            from core.gemini_brain import _friendly_error

            message = _friendly_error(exc)
        except Exception:  # noqa: BLE001
            message = f"Dogrulama hatasi: {exc}"
        return {"success": False, "error": message}
