"""process_killer — gelismis surec yonetimi (psutil).

Tek tool: surec_yonet(islem=...)
  liste        -> kaynak tuketen surecleri listeler (RAM/CPU), ada gore filtreler
  kapat        -> eslesen surecleri nazikce kapatir (once terminate, gerekirse kill)
  zorla_kapat  -> eslesen surecleri aninda oldurur (kill)
  donmus       -> yanit vermeyen (hung) pencerelerin sureclerini kapatir

Guvenlik:
  - Kapatma islemleri ONAY ister (requires_confirmation).
  - Kritik sistem surecleri ve botun kendi surec agaci korunur; asla oldurulmez.
  - 'ad' bos ise kapatma yapilmaz (yanlislikla her seyi kapatmayi onler).
"""
from __future__ import annotations

import logging
import os
import re

log = logging.getLogger("jarvis.process_killer")

_PROTECTED_NAMES = {
    "system", "registry", "smss.exe", "csrss.exe", "wininit.exe",
    "winlogon.exe", "services.exe", "lsass.exe", "svchost.exe",
    "fontdrvhost.exe", "dwm.exe", "explorer.exe", "spoolsv.exe",
    "audiodg.exe", "msmpeng.exe", "securityhealthservice.exe",
    "taskhostw.exe", "sihost.exe", "ctfmon.exe", "runtimebroker.exe",
}

SUREC_YONET_SCHEMA = {
    "name": "surec_yonet",
    "description": (
        "Acik surecleri yonetir. islem: "
        "liste (RAM/CPU'ya gore surecleri listeler; ad ile filtre), "
        "kapat (eslesen surecleri kapatir; 'chrome' gibi kismi ad yeterli), "
        "zorla_kapat (yanit vermeyen/dommus surecleri aninda oldurur), "
        "donmus (yanit vermeyen pencerelerin sureclerini bulur/kapatir). "
        "Kapatma islemleri once onay ister. Ornek: 'arka plandaki tum Chrome "
        "sureclerini kapat', 'donmus oyunu zorla kapat'. 'ad' bos ise kapatma "
        "yapilmaz."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "islem": {
                "type": "string",
                "enum": ["liste", "kapat", "zorla_kapat", "donmus"],
                "description": "Yapilacak islem.",
            },
            "ad": {
                "type": "string",
                "description": "Surec adi/parcasi (orn. 'chrome', 'notepad').",
            },
            "limit": {
                "type": "integer",
                "description": "Liste/kapatma icin en fazla surec (varsayilan 15/50).",
            },
            "siralama": {
                "type": "string",
                "enum": ["ram", "cpu", "ad"],
                "description": "liste siralama olcutu (varsayilan ram).",
            },
        },
        "required": ["islem"],
    },
}


def _protected_pids() -> set[int]:
    """Bot surec agacini (kendisi + ust atalari) korur."""
    pids: set[int] = set()
    try:
        import psutil

        pid = os.getpid()
        for _ in range(8):
            if not pid or pid in pids:
                break
            pids.add(pid)
            try:
                pid = psutil.Process(pid).ppid()
            except Exception:  # noqa: BLE001
                break
    except Exception:  # noqa: BLE001
        pids.add(os.getpid())
    return pids


def _is_protected(proc, protected: set[int]) -> bool:
    try:
        if proc.pid in protected:
            return True
        name = (proc.name() or "").lower()
        return name in _PROTECTED_NAMES
    except Exception:  # noqa: BLE001
        return True


def _name_matches(name: str, needle: str) -> bool:
    """Guvenli isim eslesmesi: tam ad, uzantisiz tam ad, on-ek veya tam kelime.

    Duz alt-dizgi eslesmesi yanlislikla baska surecleri olduruyordu
    (ornegin 'ping' -> 'EOSOverlayRenderer-Win64-Shipping'). Bu yuzden
    yalnizca anlamli eslesmeler kabul edilir.
    """
    if not needle:
        return True
    lower = (name or "").casefold()
    stem = lower.rsplit(".", 1)[0] if "." in lower else lower
    if lower == needle or stem == needle:
        return True
    if stem.startswith(needle):
        return True
    tokens = re.findall(r"[a-z0-9]+", stem)
    return needle in tokens


def _iter_matches(ad: str):
    import psutil

    needle = (ad or "").strip().casefold()
    results = []
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            name = proc.info.get("name") or ""
        except Exception:  # noqa: BLE001
            continue
        if not _name_matches(name, needle):
            continue
        results.append(proc)
    return results


def _describe(proc) -> dict | None:
    try:
        with proc.oneshot():
            name = proc.name()
            pid = proc.pid
            status = proc.status()
            try:
                rss = proc.memory_info().rss
            except Exception:  # noqa: BLE001
                rss = 0
        return {
            "pid": pid,
            "name": name,
            "ram_mb": round(rss / 1024 / 1024, 1),
            "status": status,
        }
    except Exception:  # noqa: BLE001
        return None


def _list_processes(ad: str, limit: int, siralama: str) -> dict:
    import psutil

    try:
        limit = max(1, min(int(limit or 15), 60))
    except (TypeError, ValueError):
        limit = 15
    protected = _protected_pids()
    order = (siralama or "ram").strip().lower()
    rows: list[dict] = []

    procs = _iter_matches(ad)
    if order == "cpu":
        for proc in procs:
            try:
                proc.cpu_percent(None)
            except Exception:  # noqa: BLE001
                continue
        import time

        time.sleep(0.2)

    for proc in procs:
        info = _describe(proc)
        if not info:
            continue
        if order == "cpu":
            try:
                info["cpu_percent"] = round(proc.cpu_percent(None), 1)
            except Exception:  # noqa: BLE001
                info["cpu_percent"] = 0.0
        info["protected"] = _is_protected(proc, protected)
        rows.append(info)

    if order == "cpu":
        rows.sort(key=lambda r: r.get("cpu_percent", 0.0), reverse=True)
    elif order == "ad":
        rows.sort(key=lambda r: str(r.get("name", "")).casefold())
    else:
        rows.sort(key=lambda r: r.get("ram_mb", 0.0), reverse=True)

    rows = rows[:limit]
    total = len(procs)
    return {
        "success": True,
        "count": len(rows),
        "total_matches": total,
        "processes": rows,
        "message": f"{total} eslesen surec bulundu (ilk {len(rows)} listelendi).",
    }


def _confirmation(islem: str, ad: str, limit: int, siralama: str,
                  targets: list[dict], kind: str) -> dict:
    names = ", ".join(f"{t['name']} (PID {t['pid']})" for t in targets[:8])
    more = "" if len(targets) <= 8 else f" ... +{len(targets) - 8} surec daha"
    return {
        "requires_confirmation": True,
        "confirmation_text": (
            f"{len(targets)} {kind} kapatilacak:\n{names}{more}\n"
            "Bu islemi onayliyor musun?"
        ),
        "tool_name": "surec_yonet",
        "tool_args": {"islem": islem, "ad": ad, "limit": limit,
                      "siralama": siralama},
        "targets": targets[:20],
        "reason": f"{len(targets)} surec kapatilacak.",
    }


def _kill_processes(targets: list, force: bool) -> tuple[list[dict], list[dict]]:
    import psutil

    killed: list[dict] = []
    failed: list[dict] = []
    for proc in targets:
        info = _describe(proc) or {"pid": getattr(proc, "pid", 0), "name": "?"}
        try:
            if force:
                proc.kill()
            else:
                proc.terminate()
            killed.append(info)
        except psutil.NoSuchProcess:
            continue
        except Exception as exc:  # noqa: BLE001
            failed.append({**info, "error": str(exc)})
    if not force and targets:
        try:
            _gone, alive = psutil.wait_procs(targets, timeout=3)
        except Exception:  # noqa: BLE001
            alive = []
        for proc in alive:
            info = _describe(proc) or {"pid": getattr(proc, "pid", 0), "name": "?"}
            try:
                proc.kill()
                if info not in killed:
                    killed.append(info)
            except Exception as exc:  # noqa: BLE001
                failed.append({**info, "error": str(exc)})
    return killed, failed


def surec_yonet(islem: str = "", ad: str = "", limit: int = 0,
                siralama: str = "ram", _confirmed: bool = False) -> dict:
    action = (islem or "").strip().lower()
    if not action:
        return {"success": False,
                "error": "islem gerekli: liste, kapat, zorla_kapat, donmus"}

    if action in ("liste", "listele", "list"):
        return _list_processes(ad, limit or 15, siralama)

    if action in ("kapat", "zorla_kapat", "donmus"):
        import psutil  # noqa: F401  (kurulum kontrolu)

        force = action == "zorla_kapat"
        protected = _protected_pids()

        if action == "donmus":
            from tools.window_manager import hung_windows

            hung = hung_windows()
            pids: dict[int, dict] = {}
            for item in hung:
                pids.setdefault(item["pid"], {"pid": item["pid"],
                                              "name": item.get("process") or "?",
                                              "title": item.get("title", "")})
            target_infos = list(pids.values())
            if not target_infos:
                return {"success": True, "killed": 0,
                        "message": "Yanit vermeyen (donmus) pencere bulunamadi."}
            if not _confirmed:
                return _confirmation(action, ad, 0, siralama, target_infos,
                                     "yanit vermeyen surec")
            processes = []
            for pid in pids:
                if pid in protected:
                    continue
                try:
                    processes.append(psutil.Process(pid))
                except Exception:  # noqa: BLE001
                    continue
            killed, failed = _kill_processes(processes, True)
            log.warning("Donmus surecler kapatildi: %s", killed)
            return {
                "success": True,
                "killed": len(killed),
                "killed_processes": killed[:20],
                "failed": failed[:10],
                "message": f"{len(killed)} donmus surec kapatildi.",
            }

        if not (ad or "").strip():
            return {"success": False,
                    "error": ("Kapatmak icin surec adi ver (orn. ad='chrome'). "
                              "Guvenlik icin bos adla kapatma yapilmaz.")}

        matches = _iter_matches(ad)
        target_infos = []
        processes = []
        skipped_protected = []
        for proc in matches:
            info = _describe(proc)
            if not info:
                continue
            if _is_protected(proc, protected):
                skipped_protected.append(info)
                continue
            target_infos.append(info)
            processes.append(proc)

        if not processes:
            return {"success": False,
                    "error": f"'{ad}' ile eslesen kapatilabilir surec bulunamadi.",
                    "protected": skipped_protected[:10]}

        try:
            limit_n = max(1, min(int(limit or 50), 60))
        except (TypeError, ValueError):
            limit_n = 50
        target_infos = target_infos[:limit_n]
        processes = processes[:limit_n]

        if not _confirmed:
            return _confirmation(action, ad, limit, siralama, target_infos,
                                 "surec")

        killed, failed = _kill_processes(processes, force)
        log.warning("Surecler kapatildi (%s): %s", action, killed)
        message = f"{len(killed)} surec kapatildi."
        if failed:
            message += f" {len(failed)} surec kapatilamadi."
        return {
            "success": True,
            "killed": len(killed),
            "killed_processes": killed[:20],
            "failed": failed[:10],
            "protected": skipped_protected[:10],
            "message": message,
        }

    return {"success": False,
            "error": f"Bilinmeyen islem: {islem}. Gecerli: liste, kapat, "
                     "zorla_kapat, donmus"}
