"""file_hygiene — dosya hijyeni: buyuk dosya, yinelenen, temp temizligi, disk.

Arac: dosya_hijyeni(islem=...)
  buyuk      -> klasordeki en buyuk dosyalar (varsayilan kullanici klasorleri)
  yinelenen  -> ayni boyut + ayni SHA-256 icerikli dosya gruplari
  temp       -> temp klasorundeki eski dosyalari temizler (ONAY ister)
  disk       -> tum disklerin dolu/bos ozeti

buyuk/yinelenen/disk SALT OKUR. temp, dry_run=True ile once plan gosterir.
"""
from __future__ import annotations

import hashlib
import logging
import os
import time
from pathlib import Path

import psutil

log = logging.getLogger("jarvis.file_hygiene")

_MAX_FILES = 150_000
_TIME_BUDGET = 25.0
_MAX_HASH_BYTES = 200 * 1024 * 1024
_MAX_HASH_FILES = 2000

DOSYA_HIJYENI_SCHEMA = {
    "name": "dosya_hijyeni",
    "description": (
        "Dosya hijyeni ve disk analizi. islem: "
        "buyuk (en buyuk dosyalar; min_mb ile esik), "
        "yinelenen (ayni icerikli dosya gruplari), "
        "temp (eski temp dosyalarini temizle; onay/dry_run), "
        "disk (tum disklerin doluluk ozeti). "
        "Ornekler: 'buyuk dosyalari bul', 'yinelenen dosyalari bul', "
        "'temp klasorunu temizle', 'disk analizi'."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "islem": {
                "type": "string",
                "enum": ["buyuk", "yinelenen", "temp", "disk"],
                "description": "Yapilacak islem.",
            },
            "klasor": {
                "type": "string",
                "description": "Taranacak/temizlenecek klasor (bos ise varsayilan).",
            },
            "min_mb": {
                "type": "number",
                "description": "buyuk icin minimum dosya boyutu MB (varsayilan 100).",
            },
            "limit": {
                "type": "integer",
                "description": "buyuk/yinelenen icin en fazla sonuc (varsayilan 20).",
            },
            "gun": {
                "type": "integer",
                "description": "temp icin kac gunden eski dosyalar (varsayilan 7).",
            },
            "dry_run": {
                "type": "boolean",
                "description": "temp icin yalnizca plan goster.",
            },
        },
        "required": ["islem"],
    },
}


def _default_dirs() -> list[Path]:
    try:
        from tools.find_file import default_search_dirs

        return [Path(path) for path in default_search_dirs()]
    except Exception:  # noqa: BLE001
        home = Path.home()
        return [home / name for name in ("Downloads", "Desktop", "Documents",
                                         "Pictures") if (home / name).is_dir()]


def _resolve_dirs(klasor: str) -> list[Path]:
    text = (klasor or "").strip().strip('"').strip("'")
    if text:
        path = Path(os.path.expandvars(os.path.expanduser(text)))
        return [path] if path.is_dir() else []
    return [path for path in _default_dirs() if path.is_dir()]


def _walk_files(bases: list[Path], budget: float = _TIME_BUDGET):
    started = time.monotonic()
    seen = 0
    for base in bases:
        for root, _dirs, files in os.walk(base, onerror=lambda _e: None):
            if time.monotonic() - started > budget or seen > _MAX_FILES:
                return
            root_path = Path(root)
            for name in files:
                seen += 1
                if seen > _MAX_FILES:
                    return
                yield root_path / name


def _buyuk(klasor: str, min_mb: float, limit: int) -> dict:
    bases = _resolve_dirs(klasor)
    if not bases:
        return {"success": False, "error": "Taranacak gecerli klasor yok."}
    try:
        minimum = max(0.0, float(min_mb if min_mb is not None else 100)) * 1024 * 1024
    except (TypeError, ValueError):
        minimum = 100 * 1024 * 1024
    try:
        limit = max(1, min(int(limit or 20), 100))
    except (TypeError, ValueError):
        limit = 20
    found = []
    for path in _walk_files(bases):
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if size >= minimum:
            found.append({"path": str(path), "size_mb": round(size / 1024 / 1024, 2)})
    found.sort(key=lambda item: item["size_mb"], reverse=True)
    found = found[:limit]
    total = sum(item["size_mb"] for item in found)
    return {"success": True, "count": len(found), "files": found,
            "total_mb": round(total, 2),
            "message": (f"{len(found)} buyuk dosya bulundu "
                        f"(toplam {total:.1f} MB)." if found
                        else f"{minimum / 1024 / 1024:.1f} MB ustunde dosya yok.")}


def _hash_file(path: Path) -> str | None:
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError:
        return None
    return digest.hexdigest()


def _yinelenen(klasor: str, limit: int) -> dict:
    bases = _resolve_dirs(klasor)
    if not bases:
        return {"success": False, "error": "Taranacak gecerli klasor yok."}
    try:
        limit = max(1, min(int(limit or 20), 100))
    except (TypeError, ValueError):
        limit = 20
    by_size: dict[int, list[Path]] = {}
    for path in _walk_files(bases):
        try:
            stat = path.stat()
        except OSError:
            continue
        if stat.st_size < 1024 or stat.st_size > _MAX_HASH_BYTES:
            continue
        by_size.setdefault(stat.st_size, []).append(path)

    groups: dict[tuple[int, str], list[Path]] = {}
    hashed = 0
    for size, paths in by_size.items():
        if len(paths) < 2:
            continue
        for path in paths:
            if hashed >= _MAX_HASH_FILES:
                break
            hashed += 1
            digest = _hash_file(path)
            if digest:
                groups.setdefault((size, digest), []).append(path)
        if hashed >= _MAX_HASH_FILES:
            break

    duplicates = []
    wasted = 0
    for (size, _digest), paths in groups.items():
        if len(paths) < 2:
            continue
        duplicates.append({
            "size_mb": round(size / 1024 / 1024, 2),
            "count": len(paths),
            "paths": [str(p) for p in paths[:20]],
        })
        wasted += size * (len(paths) - 1)
    duplicates.sort(key=lambda item: item["size_mb"] * item["count"], reverse=True)
    duplicates = duplicates[:limit]
    return {"success": True, "groups": duplicates, "count": len(duplicates),
            "wasted_mb": round(wasted / 1024 / 1024, 2),
            "message": (f"{len(duplicates)} yinelenen grup bulundu; yaklasik "
                        f"{wasted / 1024 / 1024:.1f} MB kazanilabilir."
                        if duplicates else "Yinelenen dosya bulunamadi.")}


def _temp_plan(base: Path, gun: int) -> tuple[list[Path], int]:
    cutoff = time.time() - max(0, int(gun)) * 86400
    files: list[Path] = []
    total = 0
    for root, _dirs, names in os.walk(base, onerror=lambda _e: None):
        root_path = Path(root)
        for name in names:
            path = root_path / name
            try:
                stat = path.stat()
            except OSError:
                continue
            if stat.st_mtime <= cutoff:
                files.append(path)
                total += stat.st_size
    return files, total


def _temp(klasor: str, gun: int, dry_run: bool, _confirmed: bool) -> dict:
    text = (klasor or "").strip().strip('"').strip("'")
    if text:
        base = Path(os.path.expandvars(os.path.expanduser(text)))
    else:
        import tempfile

        base = Path(tempfile.gettempdir())
    if not base.is_dir():
        return {"success": False, "error": f"Klasor bulunamadi: {base}"}
    try:
        days = max(0, int(gun if gun is not None else 7))
    except (TypeError, ValueError):
        days = 7
    files, total_bytes = _temp_plan(base, days)
    total_mb = round(total_bytes / 1024 / 1024, 2)
    if not files:
        return {"success": True, "deleted": 0, "freed_mb": 0.0,
                "message": "Temizlenecek eski temp dosyasi yok."}

    if dry_run:
        return {"success": True, "dry_run": True, "planned": len(files),
                "total_mb": total_mb,
                "sample": [str(p) for p in files[:20]],
                "message": f"Plan: {len(files)} dosya ({total_mb} MB) silinecek."}

    if not _confirmed:
        return {
            "requires_confirmation": True,
            "confirmation_text": (
                f"{len(files)} eski temp dosyasi ({total_mb} MB) silinecek:\n"
                f"{base}\nOnayliyor musun?"
            ),
            "tool_name": "dosya_hijyeni",
            "tool_args": {"islem": "temp", "klasor": str(base), "gun": days,
                          "dry_run": False},
            "planned": len(files),
            "total_mb": total_mb,
        }

    deleted = 0
    freed = 0
    errors = 0
    for path in files:
        try:
            size = path.stat().st_size
            path.unlink()
            deleted += 1
            freed += size
        except OSError:
            errors += 1
    return {"success": True, "deleted": deleted, "errors": errors,
            "freed_mb": round(freed / 1024 / 1024, 2),
            "message": f"{deleted} dosya silindi ({freed / 1024 / 1024:.1f} MB "
                       f"kazanildi)." + (f" {errors} dosya silinemedi." if errors else "")}


def _disk() -> dict:
    drives = []
    for partition in psutil.disk_partitions(all=False):
        try:
            usage = psutil.disk_usage(partition.mountpoint)
        except (PermissionError, OSError):
            continue
        drives.append({
            "device": partition.device,
            "mountpoint": partition.mountpoint,
            "fstype": partition.fstype,
            "total_gb": round(usage.total / 1024 ** 3, 1),
            "used_gb": round(usage.used / 1024 ** 3, 1),
            "free_gb": round(usage.free / 1024 ** 3, 1),
            "percent": usage.percent,
        })
    if not drives:
        return {"success": False, "error": "Disk bilgisi alinamadi."}
    summary = " | ".join(
        f"{d['device']} %{d['percent']} dolu ({d['free_gb']} GB bos)"
        for d in drives)
    return {"success": True, "drives": drives, "summary": summary,
            "message": summary}


def dosya_hijyeni(islem: str = "", klasor: str = "", min_mb: float = 100,
                  limit: int = 20, gun: int = 7, dry_run: bool = False,
                  _confirmed: bool = False) -> dict:
    action = (islem or "").strip().lower()
    if not action:
        return {"success": False,
                "error": "islem gerekli: buyuk, yinelenen, temp, disk"}
    if action in ("buyuk", "buyuk_dosya", "large"):
        return _buyuk(klasor, min_mb, limit)
    if action in ("yinelenen", "duplicate", "kopya"):
        return _yinelenen(klasor, limit)
    if action in ("temp", "temizle", "clean"):
        return _temp(klasor, gun, dry_run, _confirmed)
    if action in ("disk", "disk_analizi"):
        return _disk()
    return {"success": False,
            "error": f"Bilinmeyen islem: {islem}. Gecerli: buyuk, yinelenen, "
                     "temp, disk"}
