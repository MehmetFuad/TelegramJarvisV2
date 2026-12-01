"""winget_tool — Windows Paket Yoneticisi (winget) entegrasyonu.

Arac: winget_yonet(islem=...)
  liste       -> kurulu uygulamalari listeler (paket ile filtrelenebilir)
  guncelleme  -> guncellemesi olan paketleri listeler
  kur         -> paket kurar (ONAY ister)
  yukselt     -> paketi (veya hepsi=True ile tumunu) gunceller (ONAY ister)

winget yoksa veya yonetici izni gerekirse anlasilir hata doner. Kurulum
cikti penceresi acilmaz (CREATE_NO_WINDOW).
"""
from __future__ import annotations

import logging
import os
import re
import subprocess

log = logging.getLogger("jarvis.winget")

WINGET_YONET_SCHEMA = {
    "name": "winget_yonet",
    "description": (
        "winget ile uygulama yonetimi. islem: "
        "liste (kurulu uygulamalar; paket ile filtre), "
        "guncelleme (guncelleme bekleyenler), "
        "kur (paket kur; onay ister), yukselt (paket veya hepsi=True; onay ister). "
        "Ornekler: 'kurulu uygulamalari listele', 'guncelleme var mi', "
        "'spotify kur', '7zip'i guncelle'."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "islem": {
                "type": "string",
                "enum": ["liste", "guncelleme", "kur", "yukselt"],
                "description": "Yapilacak winget islemi.",
            },
            "paket": {
                "type": "string",
                "description": "Paket adi veya kimligi (orn. spotify, Spotify.Spotify).",
            },
            "hepsi": {
                "type": "boolean",
                "description": "yukselt icin tum guncellemeleri uygula.",
            },
        },
        "required": ["islem"],
    },
}

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_ID_RE = re.compile(r"^[A-Za-z0-9._-]+\.[A-Za-z0-9._-]+$")


def _winget(args: list[str], timeout: float = 300.0) -> tuple[int, str]:
    if os.name != "nt":
        return -1, "winget yalnizca Windows'ta kullanilabilir."
    kwargs: dict = {"capture_output": True, "text": True, "encoding": "utf-8",
                    "errors": "replace", "timeout": timeout}
    kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(["winget"] + args, **kwargs)
    except FileNotFoundError:
        return -1, "winget bulunamadi (Microsoft Store / App Installer kurulu mu?)."
    except subprocess.TimeoutExpired:
        return -1, f"winget {timeout:.0f} saniyede bitmedi (zaman asimi)."
    except Exception as exc:  # noqa: BLE001
        return -1, f"winget calistirilamadi: {exc}"
    output = _ANSI_RE.sub("", (proc.stdout or "") + (proc.stderr or "")).strip()
    return proc.returncode, output


def _trim(text: str, limit: int = 6000) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit] + "\n... [kirpildi]"


def _parse_search(output: str) -> list[dict]:
    candidates: list[dict] = []
    started = False
    for line in (output or "").splitlines():
        stripped = line.strip()
        if stripped.startswith("---"):
            started = True
            continue
        if not started or not stripped:
            continue
        parts = [part.strip() for part in re.split(r"\s{2,}", stripped) if part.strip()]
        if len(parts) < 2:
            continue
        name, package_id = parts[0], parts[1]
        if not _ID_RE.match(package_id):
            continue
        candidates.append({
            "name": name,
            "id": package_id,
            "version": parts[2] if len(parts) > 2 else "",
            "source": parts[-1] if len(parts) > 3 else "",
        })
    return candidates


def _resolve(paket: str) -> tuple[str, list[dict], str]:
    """(paket_id, adaylar, hata) doner. ID verilmisse dogrudan kullanilir."""
    paket = (paket or "").strip()
    if not paket:
        return "", [], "Paket adi/kimligi gerekli."
    if " " not in paket and _ID_RE.match(paket):
        return paket, [], ""
    code, output = _winget(["search", paket, "--accept-source-agreements"], timeout=90)
    candidates = _parse_search(output)
    if code != 0 and not candidates:
        return "", [], f"Paket aranamadi: {_trim(output, 300)}"
    if not candidates:
        return "", [], f"'{paket}' icin paket bulunamadi."
    return candidates[0]["id"], candidates, ""


def _confirmation(islem: str, target: str, action_text: str) -> dict:
    if islem == "yukselt" and target == "*":
        tool_args = {"islem": "yukselt", "hepsi": True}
    else:
        tool_args = {"islem": islem, "paket": target}
    return {
        "requires_confirmation": True,
        "confirmation_text": f"{action_text}\nHedef: {target}\nOnayliyor musun?",
        "tool_name": "winget_yonet",
        "tool_args": tool_args,
        "target": target,
    }


def winget_yonet(islem: str = "", paket: str = "", hepsi: bool = False,
                 _confirmed: bool = False) -> dict:
    action = (islem or "").strip().lower()
    if not action:
        return {"success": False,
                "error": "islem gerekli: liste, guncelleme, kur, yukselt"}

    if action in ("liste", "listele", "list"):
        args = ["list", "--accept-source-agreements"]
        if (paket or "").strip():
            args.insert(1, paket.strip())
        code, output = _winget(args, timeout=120)
        if code != 0 and not output:
            return {"success": False, "error": "Kurulu uygulamalar alinamadi."}
        rows = [line for line in output.splitlines() if line.strip()]
        return {"success": True, "count": len(rows),
                "output": _trim(output),
                "message": "Kurulu uygulama listesi alindi."}

    if action in ("guncelleme", "guncellemeler", "upgrade_list"):
        code, output = _winget(["upgrade", "--include-unknown",
                                "--accept-source-agreements"], timeout=150)
        lower = output.lower()
        none_left = ("no installed package found" in lower
                     or "no applicable upgrade" in lower
                     or "bulunamadi" in lower)
        return {"success": True, "has_updates": not none_left,
                "output": _trim(output),
                "message": ("Guncelleme yok." if none_left else
                            "Guncelleme listesi alindi (yukaridaki cikti).")}

    if action in ("kur", "yukle", "install"):
        target = (paket or "").strip()
        if not target:
            return {"success": False, "error": "Kurulacak paket gerekli."}
        if not _confirmed:
            resolved, candidates, error = _resolve(target)
            if error:
                return {"success": False, "error": error}
            extra = ""
            if candidates:
                extra = "\nAdaylar: " + ", ".join(
                    f"{c['name']} ({c['id']})" for c in candidates[:3])
            return _confirmation("kur", resolved,
                                 f"'{target}' kurulacak (winget).{extra}")
        code, output = _winget(
            ["install", "--id", target, "--silent", "--accept-package-agreements",
             "--accept-source-agreements"], timeout=600)
        success = code == 0
        log.info("winget install %s -> rc=%s", target, code)
        return {"success": success, "returncode": code, "output": _trim(output),
                "message": (f"'{target}' kuruldu." if success
                            else f"Kurulum tamamlanamadi (kod {code}).")}

    if action in ("yukselt", "guncelle", "upgrade"):
        if hepsi:
            target = "*"
            if not _confirmed:
                return _confirmation("yukselt", target,
                                     "TUM guncellenebilir uygulamalar yukseltilecek.")
            code, output = _winget(
                ["upgrade", "--all", "--silent", "--accept-package-agreements",
                 "--accept-source-agreements"], timeout=900)
            return {"success": code == 0, "returncode": code,
                    "output": _trim(output),
                    "message": ("Tum guncellemeler uygulandi." if code == 0
                                else f"Guncelleme tamamlanamadi (kod {code}).")}
        target = (paket or "").strip()
        if not target:
            return {"success": False, "error": "Yukseltilecek paket gerekli."}
        if not _confirmed:
            resolved, _candidates, error = _resolve(target)
            if error:
                return {"success": False, "error": error}
            return _confirmation("yukselt", resolved,
                                 f"'{target}' guncellenecek (winget).")
        code, output = _winget(
            ["upgrade", "--id", target, "--silent", "--accept-package-agreements",
             "--accept-source-agreements"], timeout=600)
        return {"success": code == 0, "returncode": code, "output": _trim(output),
                "message": (f"'{target}' guncellendi." if code == 0
                            else f"Guncelleme tamamlanamadi (kod {code}).")}

    return {"success": False,
            "error": f"Bilinmeyen islem: {islem}. Gecerli: liste, guncelleme, "
                     "kur, yukselt"}
