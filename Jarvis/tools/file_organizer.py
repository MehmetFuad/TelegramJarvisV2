"""file_organizer — akilli dosya duzenleyici + PDF/gorsel donusturucu.

Uc tool (ayni modul):
  klasor_duzenle(klasor, dry_run)   -> dosyalari turlerine gore alt klasorlere tasir
  pdf_birlestir(dosyalar, klasor, cikti) -> birden fazla PDF'i tek dosyada birlestirir
  resim_donustur(klasor, hedef, ...) -> PNG/JPG/WEBP donusturme + sikistirma

Guvenlik:
  - Orijinal dosyalar SILINMEZ (klasor_duzenle yalnizca tasir; donusturme yeni
    dosya uretir, kaynagi korur).
  - Yalnizca verilen klasorun UST seviyesindeki dosyalar islenir; alt klasorlere
    kendiliginden girilmez (istenmeyen toplu islemleri onler).
  - Cakismalarda dosya adina " (1)", " (2)" eklenir; uzerine yazilmaz.
  - dry_run=True ile once plan gosterilebilir.
"""
from __future__ import annotations

import io
import logging
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

from config import settings

log = logging.getLogger("jarvis.file_organizer")

_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tiff",
               ".tif", ".heic", ".ico", ".jfif"}

_CATEGORIES: dict[str, set[str]] = {
    "Resimler": _IMAGE_EXTS | {".svg", ".raw"},
    "Belgeler": {".pdf", ".doc", ".docx", ".txt", ".rtf", ".odt", ".xls",
                 ".xlsx", ".csv", ".ppt", ".pptx", ".md", ".epub", ".odp"},
    "Arsivler": {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".iso",
                 ".cab", ".tgz"},
    "Kurulumlar": {".exe", ".msi", ".msix", ".appx", ".bat", ".cmd", ".apk",
                   ".jar", ".ps1"},
    "Ses": {".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a", ".wma", ".opus"},
    "Video": {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".webm", ".flv", ".m4v",
              ".mpg", ".mpeg", ".3gp"},
    "Kod": {".py", ".js", ".ts", ".tsx", ".jsx", ".html", ".htm", ".css",
            ".json", ".xml", ".yml", ".yaml", ".sh", ".java", ".c", ".cpp",
            ".h", ".cs", ".go", ".rs", ".php", ".sql", ".rb"},
}
_OTHER = "Diger"
_SKIP_NAMES = {"desktop.ini", "thumbs.db", ".ds_store"}

KLASOR_DUZENLE_SCHEMA = {
    "name": "klasor_duzenle",
    "description": (
        "Bir klasorun (varsayilan: Indirilenler) ust seviyesindeki dosyalari "
        "turlerine gore alt klasorlere tasir: Resimler, Belgeler, Arsivler, "
        "Kurulumlar, Ses, Video, Kod, Diger. Dosya SILMEZ; yalnizca tasir. "
        "Ornek: 'Indirilenler klasorunu duzenle'. Once denemek icin dry_run=True."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "klasor": {
                "type": "string",
                "description": "Duzenlenecek klasor yolu (bos ise Indirilenler).",
            },
            "dry_run": {
                "type": "boolean",
                "description": "True ise yalnizca plan gosterilir, dosya tasinmaz.",
            },
        },
    },
}

PDF_BIRLESTIR_SCHEMA = {
    "name": "pdf_birlestir",
    "description": (
        "Birden fazla PDF dosyasini tek bir PDF'te birlestirir. 'dosyalar' ile "
        "acik yollar ver veya 'klasor' verip o klasordeki tum PDF'leri birlestir. "
        "Orijinal dosyalar korunur; yeni bir birlesik PDF olusturulur ve gonderilir."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "dosyalar": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Birlestirilecek PDF dosya yollari (sirali).",
            },
            "klasor": {
                "type": "string",
                "description": "Tum PDF'leri birlestirmek icin klasor (dosyalar bossa).",
            },
            "cikti": {
                "type": "string",
                "description": "Cikti dosya yolu/adi (opsiyonel).",
            },
        },
    },
}

RESIM_DONUSTUR_SCHEMA = {
    "name": "resim_donustur",
    "description": (
        "Bir klasordeki resimleri baska bir formata cevirir (jpg/png/webp) ve "
        "istege bagli sikistirir. Ornek: 'Indirilenler klasorundeki PNG'leri "
        "sikistirip JPG yap'. Orijinaller korunur; sonuclar 'donusturulen_<format>' "
        "alt klasorune yazilir. max_kb ile hedef dosya boyutu, max_genislik ile "
        "azami piksel genisligi verilebilir."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "klasor": {
                "type": "string",
                "description": "Resimlerin bulundugu klasor (bos ise Indirilenler).",
            },
            "hedef": {
                "type": "string",
                "enum": ["jpg", "jpeg", "png", "webp"],
                "description": "Hedef format (varsayilan jpg).",
            },
            "kalite": {
                "type": "integer",
                "description": "JPEG/WEBP kalitesi 1-100 (varsayilan 85).",
            },
            "max_kb": {
                "type": "integer",
                "description": "Hedef azami dosya boyutu KB (0 = sinirsiz).",
            },
            "max_genislik": {
                "type": "integer",
                "description": "Azami piksel genisligi (0 = sinirsiz).",
            },
            "dry_run": {
                "type": "boolean",
                "description": "True ise yalnizca plan gosterilir.",
            },
        },
    },
}


def _default_dir() -> Path:
    home = Path.home()
    for name in ("Downloads", "İndirilenler", "Indirilenler", "Desktop", "Masaüstü"):
        candidate = home / name
        if candidate.is_dir():
            return candidate
    return home


def _resolve_dir(raw: str) -> Path:
    text = (raw or "").strip().strip('"').strip("'")
    if not text:
        return _default_dir()
    return Path(os.path.expandvars(os.path.expanduser(text)))


def _unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    for index in range(1, 1000):
        candidate = path.with_name(f"{stem} ({index}){suffix}")
        if not candidate.exists():
            return candidate
    return path.with_name(f"{stem} ({datetime.now().strftime('%H%M%S')}){suffix}")


def _category_for(suffix: str) -> str:
    suffix = suffix.lower()
    for category, extensions in _CATEGORIES.items():
        if suffix in extensions:
            return category
    return _OTHER


def klasor_duzenle(klasor: str = "", dry_run: bool = False) -> dict:
    base = _resolve_dir(klasor)
    if not base.is_dir():
        return {"success": False, "error": f"Klasor bulunamadi: {base}"}

    plan: list[tuple[Path, Path, str]] = []
    try:
        entries = sorted(base.iterdir(), key=lambda p: p.name.lower())
    except OSError as exc:
        return {"success": False, "error": f"Klasor okunamadi: {exc}"}

    for path in entries:
        if not path.is_file():
            continue
        if path.name.startswith(".") or path.name.lower() in _SKIP_NAMES:
            continue
        category = _category_for(path.suffix)
        plan.append((path, base / category / path.name, category))

    if not plan:
        return {"success": True, "moved": 0, "dry_run": bool(dry_run),
                "message": "Tasinacak dosya bulunamadi; klasor zaten duzenli."}

    counts: dict[str, int] = {}
    for _src, _dst, category in plan:
        counts[category] = counts.get(category, 0) + 1

    if dry_run:
        return {
            "success": True,
            "dry_run": True,
            "planned": len(plan),
            "counts": counts,
            "sample": [{"from": str(src), "to": str(dst)}
                       for src, dst, _ in plan[:20]],
            "message": (f"Plan hazir: {len(plan)} dosya tasinacak. "
                        + ", ".join(f"{k}: {v}" for k, v in sorted(counts.items()))),
        }

    moved = 0
    errors: list[str] = []
    for src, dst, _category in plan:
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            target = _unique_path(dst)
            shutil.move(str(src), str(target))
            moved += 1
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{src.name}: {exc}")
            log.warning("Dosya tasinamadi (%s): %s", src, exc)

    summary = ", ".join(f"{k}: {v}" for k, v in sorted(counts.items()))
    message = f"{moved} dosya duzenlendi ({summary})."
    if errors:
        message += f" {len(errors)} dosya tasinamadi."
    result = {
        "success": True,
        "moved": moved,
        "counts": counts,
        "folder": str(base),
        "message": message,
    }
    if errors:
        result["errors"] = errors[:10]
    log.info("klasor_duzenle: %d dosya tasindi (%s)", moved, base)
    return result


def _normalize_pdf_list(dosyalar, klasor: str) -> list[Path]:
    items: list[str] = []
    if isinstance(dosyalar, str):
        items = [part.strip() for part in re.split(r"[,\n;]+", dosyalar) if part.strip()]
    elif isinstance(dosyalar, (list, tuple)):
        items = [str(part).strip() for part in dosyalar if str(part).strip()]

    base = _resolve_dir(klasor) if (klasor or "").strip() else None
    if not items:
        if base and base.is_dir():
            items = [str(p) for p in sorted(base.iterdir(), key=lambda p: p.name.lower())
                     if p.is_file() and p.suffix.lower() == ".pdf"]
        if not items:
            return []

    paths: list[Path] = []
    for item in items:
        raw = item.strip().strip('"').strip("'")
        path = Path(os.path.expandvars(os.path.expanduser(raw)))
        if not path.is_absolute():
            candidate = (base / raw) if base else path
            if candidate.is_file():
                path = candidate
            elif path.is_file():
                pass
        paths.append(path)
    return paths


def pdf_birlestir(dosyalar=None, klasor: str = "", cikti: str = "") -> dict:
    paths = _normalize_pdf_list(dosyalar, klasor)
    if not paths:
        return {"success": False,
                "error": ("Birlestirilecek PDF bulunamadi. 'dosyalar' listesi "
                          "veya PDF iceren bir 'klasor' ver.")}

    invalid = [str(p) for p in paths if not p.is_file() or p.suffix.lower() != ".pdf"]
    if invalid:
        return {"success": False,
                "error": "Gecersiz PDF yolu: " + ", ".join(invalid[:5])}
    if len(paths) < 2:
        return {"success": False, "error": "Birlestirmek icin en az 2 PDF gerekli."}

    try:
        from pypdf import PdfReader, PdfWriter
    except ImportError:
        return {"success": False,
                "error": "pypdf paketi kurulu degil ('pip install pypdf')."}

    writer = PdfWriter()
    total_pages = 0
    used: list[str] = []
    try:
        for path in paths:
            reader = PdfReader(str(path))
            if getattr(reader, "is_encrypted", False):
                try:
                    reader.decrypt("")
                except Exception:  # noqa: BLE001
                    return {"success": False,
                            "error": f"Sifreli PDF desteklenmiyor: {path.name}"}
            for page in reader.pages:
                writer.add_page(page)
                total_pages += 1
            used.append(path.name)
    except Exception as exc:  # noqa: BLE001
        log.exception("PDF birlestirme hatasi: %s", exc)
        return {"success": False, "error": f"PDF okunamadi: {exc}"}

    if total_pages == 0:
        return {"success": False, "error": "PDF'lerde sayfa bulunamadi."}

    if (cikti or "").strip():
        out_path = Path(os.path.expandvars(os.path.expanduser(
            cikti.strip().strip('"').strip("'"))))
        if not out_path.is_absolute() and not out_path.parent.exists():
            out_path = paths[0].parent / out_path.name
    else:
        out_dir = settings.data_dir / "documents"
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = out_dir / f"birlestirilmis_{stamp}.pdf"
    if out_path.suffix.lower() != ".pdf":
        out_path = out_path.with_suffix(".pdf")
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    out_path = _unique_path(out_path)

    try:
        with open(out_path, "wb") as handle:
            writer.write(handle)
    except Exception as exc:  # noqa: BLE001
        log.exception("PDF yazilamadi: %s", exc)
        return {"success": False, "error": f"Birlesik PDF yazilamadi: {exc}"}

    log.info("pdf_birlestir: %d PDF -> %s (%d sayfa)", len(paths), out_path, total_pages)
    return {
        "success": True,
        "file_to_send": str(out_path),
        "output": str(out_path),
        "pages": total_pages,
        "sources": used,
        "message": (f"{len(paths)} PDF birlestirildi: {out_path.name} "
                    f"({total_pages} sayfa)."),
    }


def _target_format(hedef: str) -> tuple[str, str, str]:
    value = (hedef or "jpg").strip().lower().lstrip(".")
    if value in ("jpg", "jpeg"):
        return "jpg", "JPEG", ".jpg"
    if value == "png":
        return "png", "PNG", ".png"
    if value == "webp":
        return "webp", "WEBP", ".webp"
    return "jpg", "JPEG", ".jpg"


def _flatten_alpha(image):
    from PIL import Image

    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        background = Image.new("RGB", image.size, (255, 255, 255))
        rgba = image.convert("RGBA")
        background.paste(rgba, mask=rgba.split()[-1])
        return background
    return image.convert("RGB")


def _resize_to_width(image, max_width: int):
    if max_width and max_width > 0 and image.width > max_width:
        ratio = max_width / float(image.width)
        new_size = (max_width, max(1, int(image.height * ratio)))
        from PIL import Image

        return image.resize(new_size, Image.LANCZOS)
    return image


def _save_image(image, path: Path, fmt: str, quality: int, max_kb: int) -> int:
    """Gorseli kaydeder; max_kb verildiyse kalite/boyut dusurerek sinirlar."""
    quality = max(30, min(100, int(quality or 85)))
    limit = max(0, int(max_kb or 0)) * 1024
    attempt_img = image
    last = b""
    for _resize_round in range(5):
        quality_now = quality
        while True:
            buffer = io.BytesIO()
            if fmt == "JPEG":
                attempt_img.save(buffer, format=fmt, quality=quality_now, optimize=True)
            elif fmt == "WEBP":
                attempt_img.save(buffer, format=fmt, quality=quality_now)
            else:
                attempt_img.save(buffer, format=fmt, optimize=True)
            last = buffer.getvalue()
            if not limit or len(last) <= limit or quality_now <= 30:
                break
            quality_now -= 5
        if not limit or len(last) <= limit:
            break
        # Hala buyuk: boyutu kucult ve tekrar dene.
        new_w = max(64, int(attempt_img.width * 0.82))
        new_h = max(64, int(attempt_img.height * 0.82))
        from PIL import Image

        attempt_img = attempt_img.resize((new_w, new_h), Image.LANCZOS)
    path.write_bytes(last)
    return len(last)


def resim_donustur(klasor: str = "", hedef: str = "jpg", kalite: int = 85,
                   max_kb: int = 0, max_genislik: int = 0,
                   dry_run: bool = False) -> dict:
    try:
        from PIL import Image, ImageOps
    except ImportError:
        return {"success": False,
                "error": "Pillow paketi kurulu degil ('pip install Pillow')."}

    base = _resolve_dir(klasor)
    if not base.is_dir():
        return {"success": False, "error": f"Klasor bulunamadi: {base}"}

    label, fmt, suffix = _target_format(hedef)
    out_dir = base / f"donusturulen_{label}"
    try:
        quality = max(1, min(100, int(kalite or 85)))
    except (TypeError, ValueError):
        quality = 85
    try:
        max_kb = max(0, int(max_kb or 0))
        max_genislik = max(0, int(max_genislik or 0))
    except (TypeError, ValueError):
        max_kb = max_genislik = 0

    sources = [p for p in sorted(base.iterdir(), key=lambda p: p.name.lower())
               if p.is_file() and p.suffix.lower() in _IMAGE_EXTS]
    # Ayni formattaki dosyalar, sikistirma istenmiyorsa atlanir.
    compress = bool(max_kb or max_genislik)
    todo = [p for p in sources if p.suffix.lower() != suffix or compress]
    skipped = len(sources) - len(todo)

    if not todo:
        return {"success": True, "converted": 0, "skipped": skipped,
                "message": "Donusturulecek uygun resim bulunamadi."}

    if dry_run:
        return {
            "success": True,
            "dry_run": True,
            "planned": len(todo),
            "skipped": skipped,
            "output_dir": str(out_dir),
            "sample": [p.name for p in todo[:20]],
            "message": (f"Plan hazir: {len(todo)} resim {label.upper()} formatina "
                        f"cevrilecek -> {out_dir.name}"),
        }

    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return {"success": False, "error": f"Cikti klasoru olusturulamadi: {exc}"}

    converted: list[str] = []
    errors: list[str] = []
    total_bytes = 0
    for source in todo:
        try:
            with Image.open(source) as image:
                image = ImageOps.exif_transpose(image)
                work = image.convert("RGBA") if fmt in ("PNG", "WEBP") else _flatten_alpha(image)
                work = _resize_to_width(work, max_genislik)
                target = _unique_path(out_dir / f"{source.stem}{suffix}")
                size = _save_image(work, target, fmt, quality, max_kb)
                total_bytes += size
                converted.append(str(target))
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{source.name}: {exc}")
            log.warning("Resim donusturulemedi (%s): %s", source, exc)

    message = (f"{len(converted)} resim {label.upper()} formatina cevrildi "
               f"({total_bytes / 1024 / 1024:.1f} MB) -> {out_dir.name}")
    if errors:
        message += f"; {len(errors)} hata."
    result = {
        "success": True,
        "converted": len(converted),
        "skipped": skipped,
        "output_dir": str(out_dir),
        "files": converted[:20],
        "message": message,
    }
    if len(converted) == 1:
        result["file_to_send"] = converted[0]
    if errors:
        result["errors"] = errors[:10]
    log.info("resim_donustur: %d resim -> %s", len(converted), out_dir)
    return result
