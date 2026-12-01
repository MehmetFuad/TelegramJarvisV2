"""knowledge_base — yerel notlar + dosya indeksi (SQLite FTS5).

Tool'lar:
  not_ekle(baslik, icerik, etiket)
  bilgi_ara(sorgu, limit)
  not_sil(id)
  dosyalari_indeksle(klasorler)

FTS5 yoksa otomatik LIKE aramasina duser. Agir embedding modeli kullanilmaz;
RAM hedefi korunur. PDF analizi icin Telegram'a PDF gondermek daha iyidir.
"""
from __future__ import annotations

import logging
import os
import re
from pathlib import Path

from config import settings
from core.db import execute, fts_available, insert, query

log = logging.getLogger("jarvis.knowledge")

NOT_EKLE_SCHEMA = {
    "name": "not_ekle",
    "description": (
        "Yerel bilgi tabanina kalici not ekler. 'not al', 'bunu kaydet', "
        "'hatirla' gibi isteklerde kullan. Baslik + icerik + opsiyonel etiket."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "baslik": {"type": "string", "description": "Not basligi."},
            "icerik": {"type": "string", "description": "Not icerigi."},
            "etiket": {"type": "string", "description": "Virgulle ayrilmis etiketler (opsiyonel)."},
        },
        "required": ["baslik", "icerik"],
    },
}

BILGI_ARA_SCHEMA = {
    "name": "bilgi_ara",
    "description": (
        "Yerel notlarda ve indekslenmis dosyalarda tam metin aramasi yapar. "
        "'notlarimda ara', 'gecen ayki rapor nerede', 'X hakkinda ne kaydetmistim' "
        "gibi isteklerde kullan."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "sorgu": {"type": "string", "description": "Aranacak kelime/cumle."},
            "limit": {"type": "integer", "description": "En fazla sonuc (1-10)."},
        },
        "required": ["sorgu"],
    },
}

NOT_SIL_SCHEMA = {
    "name": "not_sil",
    "description": "Bilgi tabanindan bir notu id ile siler.",
    "parameters": {
        "type": "object",
        "properties": {"id": {"type": "integer", "description": "Not id'si."}},
        "required": ["id"],
    },
}

DOSYA_INDEKS_SCHEMA = {
    "name": "dosyalari_indeksle",
    "description": (
        "Masaustu, Belgeler ve Indirilenler klasorlerindeki metin/Word dosyalarini "
        "yerel bilgi tabanina indeksler. Boylece dosya iceriginde arama yapilabilir."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "klasorler": {
                "type": "string",
                "description": "Virgulle ayrilmis klasor yollari (bos ise varsayilanlar).",
            },
        },
    },
}

_TEXT_EXTENSIONS = {".txt", ".md", ".markdown", ".py", ".json", ".csv",
                    ".log", ".ini", ".yaml", ".yml", ".html", ".xml",
                    ".pdf", ".docx", ".xlsx", ".xlsm", ".pptx", ".pptm"}
_OFFICE_EXTENSIONS = {".pdf", ".docx", ".xlsx", ".xlsm", ".pptx", ".pptm"}
_MAX_FILE_BYTES = 512 * 1024
_MAX_OFFICE_BYTES = 50 * 1024 * 1024
_MAX_CONTENT_CHARS = 30000
_MAX_FILES = 800


def _fts_query(text: str) -> str:
    tokens = re.findall(r"[0-9A-Za-zĞÜŞİÖÇğüşiöç_]+", text or "")
    return " OR ".join(f'"{token}"*' for token in tokens[:8])


def not_ekle(baslik: str, icerik: str, etiket: str = "") -> dict:
    baslik = (baslik or "").strip()
    icerik = (icerik or "").strip()
    if not baslik or not icerik:
        return {"success": False, "error": "Baslik ve icerik bos olmamali."}
    note_id = insert(
        "INSERT INTO notes(title, content, tags) VALUES(?,?,?)",
        (baslik, icerik[:100000], (etiket or "").strip()),
    )
    if note_id < 0:
        return {"success": False, "error": "Not kaydedilemedi."}
    return {"success": True, "id": note_id,
            "message": f"Not kaydedildi: {baslik}"}


def not_sil(id: int) -> dict:
    try:
        note_id = int(id)
    except (TypeError, ValueError):
        return {"success": False, "error": "Gecersiz not id."}
    removed = execute("DELETE FROM notes WHERE id=?", (note_id,))
    if removed <= 0:
        return {"success": False, "error": "Not bulunamadi."}
    return {"success": True, "message": f"{note_id} numarali not silindi."}


def _search_notes(sorgu: str, limit: int) -> list[dict]:
    if fts_available():
        fts = _fts_query(sorgu)
        if fts:
            rows = query(
                "SELECT n.id, n.title, n.tags, "
                "snippet(notes_fts, 1, '[', ']', ' ... ', 16) AS snippet "
                "FROM notes_fts JOIN notes n ON n.id = notes_fts.rowid "
                "WHERE notes_fts MATCH ? ORDER BY bm25(notes_fts) LIMIT ?",
                (fts, limit),
            )
            if rows:
                for row in rows:
                    row["source"] = "note"
                return rows
    needle = f"%{sorgu}%"
    rows = query(
        "SELECT id, title, tags, substr(content,1,220) AS snippet FROM notes "
        "WHERE title LIKE ? OR content LIKE ? OR tags LIKE ? "
        "ORDER BY updated_at DESC LIMIT ?",
        (needle, needle, needle, limit),
    )
    for row in rows:
        row["source"] = "note"
    return rows


def _search_files(sorgu: str, limit: int) -> list[dict]:
    if fts_available():
        fts = _fts_query(sorgu)
        if fts:
            rows = query(
                "SELECT f.id, f.name AS title, f.path, f.ext, "
                "snippet(files_fts, 2, '[', ']', ' ... ', 16) AS snippet "
                "FROM files_fts JOIN files_index f ON f.id = files_fts.rowid "
                "WHERE files_fts MATCH ? ORDER BY bm25(files_fts) LIMIT ?",
                (fts, limit),
            )
            if rows:
                for row in rows:
                    row["source"] = "file"
                return rows
    needle = f"%{sorgu}%"
    rows = query(
        "SELECT id, name AS title, path, ext, substr(content,1,220) AS snippet "
        "FROM files_index WHERE name LIKE ? OR path LIKE ? OR content LIKE ? "
        "ORDER BY mtime DESC LIMIT ?",
        (needle, needle, needle, limit),
    )
    for row in rows:
        row["source"] = "file"
    return rows


def bilgi_ara(sorgu: str, limit: int = 6) -> dict:
    sorgu = (sorgu or "").strip()
    if not sorgu:
        rows = query("SELECT id, title, tags, substr(content,1,160) AS snippet "
                     "FROM notes ORDER BY updated_at DESC LIMIT 10")
        for row in rows:
            row["source"] = "note"
        return {"success": True, "count": len(rows), "results": rows,
                "message": "Son notlar listelendi."}
    try:
        limit = max(1, min(int(limit or 6), 10))
    except (TypeError, ValueError):
        limit = 6
    results = _search_notes(sorgu, limit) + _search_files(sorgu, limit)
    results = results[:limit]
    return {"success": True, "count": len(results), "results": results,
            "message": (f"{len(results)} sonuc bulundu." if results
                        else "Bilgi tabaninda eslesme bulunamadi.")}


def _read_docx(path: Path, max_chars: int) -> str:
    from docx import Document

    document = Document(str(path))
    parts = [p.text for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n".join(parts)[:max_chars]


def _read_pdf(path: Path, max_chars: int) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    parts: list[str] = []
    total = 0
    for page in reader.pages[:200]:
        try:
            text = page.extract_text() or ""
        except Exception:  # noqa: BLE001
            text = ""
        if text.strip():
            parts.append(text)
            total += len(text)
        if total >= max_chars:
            break
    return "\n".join(parts)[:max_chars]


def _read_xlsx(path: Path, max_chars: int) -> str:
    from openpyxl import load_workbook

    workbook = load_workbook(filename=str(path), read_only=True, data_only=True)
    parts: list[str] = []
    total = 0
    try:
        for sheet in workbook.worksheets:
            parts.append(f"[Sayfa: {sheet.title}]")
            for row_index, row in enumerate(sheet.iter_rows(values_only=True)):
                if row_index >= 3000:
                    break
                cells = [str(cell).strip() for cell in row
                         if cell is not None and str(cell).strip()]
                if cells:
                    line = " | ".join(cells)
                    parts.append(line)
                    total += len(line)
                if total >= max_chars:
                    break
            if total >= max_chars:
                break
    finally:
        try:
            workbook.close()
        except Exception:  # noqa: BLE001
            pass
    return "\n".join(parts)[:max_chars]


def _read_pptx(path: Path, max_chars: int) -> str:
    from pptx import Presentation

    presentation = Presentation(str(path))
    parts: list[str] = []
    total = 0
    for slide in presentation.slides:
        for shape in slide.shapes:
            if not getattr(shape, "has_text_frame", False):
                continue
            text = (shape.text_frame.text or "").strip()
            if text:
                parts.append(text)
                total += len(text)
        if total >= max_chars:
            break
    return "\n".join(parts)[:max_chars]


def _read_text_file(path: Path, max_chars: int = _MAX_CONTENT_CHARS) -> str | None:
    suffix = path.suffix.lower()
    try:
        size = path.stat().st_size
    except OSError:
        return None
    limit = _MAX_OFFICE_BYTES if suffix in _OFFICE_EXTENSIONS else _MAX_FILE_BYTES
    if size <= 0 or size > limit:
        return None
    try:
        if suffix == ".docx":
            return _read_docx(path, max_chars) or None
        if suffix == ".pdf":
            return _read_pdf(path, max_chars) or None
        if suffix in (".xlsx", ".xlsm"):
            return _read_xlsx(path, max_chars) or None
        if suffix in (".pptx", ".pptm"):
            return _read_pptx(path, max_chars) or None
    except Exception as exc:  # noqa: BLE001
        log.debug("Belge okunamadi (%s): %s", path, exc)
        return None
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:max_chars]
    except OSError:
        return None


def _default_dirs() -> list[Path]:
    home = Path.home()
    names = ["Desktop", "Masaüstü", "Documents", "Belgeler",
             "Downloads", "İndirilenler"]
    dirs = []
    for name in names:
        candidate = home / name
        if candidate.is_dir() and candidate not in dirs:
            dirs.append(candidate)
    return dirs


def dosyalari_indeksle(klasorler: str = "") -> dict:
    if (klasorler or "").strip():
        dirs = [Path(part.strip().strip('"')) for part in klasorler.split(",")
                if part.strip()]
        dirs = [path for path in dirs if path.is_dir()]
    else:
        dirs = _default_dirs()
    if not dirs:
        return {"success": False, "error": "Indekslenecek gecerli klasor yok."}
    data_root = settings.data_dir.resolve()
    indexed = skipped = errors = 0
    for base in dirs:
        for root, _dirs, files in os.walk(base, onerror=lambda _e: None):
            root_path = Path(root)
            try:
                if data_root in root_path.resolve().parents or root_path.resolve() == data_root:
                    continue
            except OSError:
                pass
            for name in files:
                if indexed >= _MAX_FILES:
                    break
                path = root_path / name
                if path.suffix.lower() not in _TEXT_EXTENSIONS:
                    skipped += 1
                    continue
                text = _read_text_file(path)
                if not text:
                    skipped += 1
                    continue
                try:
                    stat = path.stat()
                    execute(
                        "INSERT INTO files_index(path, name, ext, size, mtime, content) "
                        "VALUES(?,?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET "
                        "name=excluded.name, ext=excluded.ext, size=excluded.size, "
                        "mtime=excluded.mtime, content=excluded.content, "
                        "indexed_at=datetime('now')",
                        (str(path), name, path.suffix.lower(), stat.st_size,
                         stat.st_mtime, text),
                    )
                    indexed += 1
                except Exception as exc:  # noqa: BLE001
                    errors += 1
                    log.debug("Dosya indekslenemedi (%s): %s", path, exc)
            if indexed >= _MAX_FILES:
                break
    return {"success": True, "indexed": indexed, "skipped": skipped, "errors": errors,
            "message": f"{indexed} dosya indekslendi ({skipped} atlandi)."}


BELGE_OZETLE_SCHEMA = {
    "name": "belge_ozetle",
    "description": (
        "Bir dosyayi (PDF, Word, Excel, PowerPoint veya metin) okuyup Gemini ile "
        "ozetler/analiz eder. Ornek: 'bu PDF'i ozetle: C:\\...\\rapor.pdf', "
        "'bu Word belgesindeki ana noktalar neler', 'Excel'deki tabloyu yorumla'. "
        "Taranmis (metinsiz) PDF'lerde hata verir; o durumda PDF'i Telegram'a "
        "gondermek daha iyidir."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "dosya": {"type": "string", "description": "Ozetlenecek dosyanin tam yolu."},
            "soru": {"type": "string", "description": "Belgeyle ilgili ozel soru (opsiyonel)."},
        },
        "required": ["dosya"],
    },
}


def belge_ozetle(dosya: str, soru: str = "") -> dict:
    import os

    raw = (dosya or "").strip().strip('"').strip("'")
    if not raw:
        return {"success": False, "error": "Dosya yolu gerekli."}
    path = Path(os.path.expandvars(os.path.expanduser(raw)))
    if not path.is_file():
        return {"success": False, "error": f"Dosya bulunamadi: {path}"}
    if path.suffix.lower() not in _TEXT_EXTENSIONS:
        return {"success": False,
                "error": (f"Desteklenmeyen dosya turu: {path.suffix or '?'}. "
                          "PDF, Word, Excel, PowerPoint veya metin gonder.")}
    text = _read_text_file(path, max_chars=120000)
    if not text or not text.strip():
        return {"success": False,
                "error": ("Dosyadan metin cikarilamadi (taranmis/gorsel PDF "
                          "olabilir). PDF'i Telegram'a gondererek analiz ettir.")}
    prompt = (soru or "").strip() or (
        "Bu belgeyi ayrintili ozetle; onemli noktalari ve varsa sayisal "
        "verileri maddeler halinde ver.")
    try:
        from core.gemini_brain import analyze_text_document

        summary = analyze_text_document(text, prompt)
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"Ozetleme hatasi: {exc}"}
    if not summary:
        return {"success": False, "error": "Gemini bos ozet dondurdu."}
    return {"success": True, "file": str(path), "chars": len(text),
            "summary": summary,
            "message": f"{path.name} ozetlendi ({len(text)} karakter okundu)."}
