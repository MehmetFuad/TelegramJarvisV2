"""routines — kullanici tanimli rutinler (calisma/oyun/gece modlari).

Kullanici kendi rutinini tanimlar; hazir sabit mod YOKTUR. Ornek:
  rutin(islem="ekle", ad="ise basla", aciklama="Sabah duzeni",
        adimlar=[
          {"tool": "open_application", "args": {"name": "chrome"}},
          {"tool": "open_application", "args": {"name": "spotify"}},
          {"tool": "set_volume", "args": {"level": 45}},
          {"tool": "pencere_yonet", "args": {"islem": "yasla",
                                             "baslik": "chrome", "konum": "sol"}}
        ])
Sonra "rutin(islem='calistir', ad='ise basla')" veya dogrudan "işe başla"
yazildiginda (fast-path) tum adimlar sirayla calisir.

Kurallar:
  - Adimlar yalnizca kayitli tool adlari ve JSON args kullanir.
  - Onay/secim gerektiren adimlar rutine konmaz (calistirilirsa durur).
  - Rutin isimleri benzersizdir; ayni adla ekleme gunceller.
"""
from __future__ import annotations

import json
import logging

from core.db import execute, query

log = logging.getLogger("jarvis.routines")

RUTIN_SCHEMA = {
    "name": "rutin",
    "description": (
        "Kullanici tanimli rutinleri yonetir. islem: ekle / listele / sil / "
        "calistir. 'ekle' icin ad, aciklama ve adimlar ver. adimlar; her biri "
        "'tool' (kayitli arac adi) ve 'args' (JSON) iceren nesnelerdir. Ornek: "
        "[{\"tool\":\"open_application\",\"args\":{\"name\":\"chrome\"}}, "
        "{\"tool\":\"set_volume\",\"args\":{\"level\":40}}]. "
        "'calistir' adimlari sirayla uygular. Ornek komutlar: 'ise basla adinda "
        "rutin olustur', 'rutinlerimi listele', 'oyun modunu calistir'."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "islem": {
                "type": "string",
                "enum": ["ekle", "listele", "sil", "calistir"],
                "description": "Yapilacak rutin islemi.",
            },
            "ad": {"type": "string", "description": "Rutin adi (benzersiz)."},
            "aciklama": {"type": "string", "description": "Kisa aciklama (opsiyonel)."},
            "adimlar": {
                "type": "array",
                "items": {"type": "object"},
                "description": (
                    "Rutin adimlari: [{'tool': <arac_adi>, 'args': {...}}, ...]. "
                    "JSON metni de kabul edilir."
                ),
            },
        },
        "required": ["islem"],
    },
}


def _parse_steps(raw) -> list[dict] | None:
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        try:
            raw = json.loads(text)
        except ValueError:
            return None
    if raw is None:
        return []
    if not isinstance(raw, list):
        return None
    steps: list[dict] = []
    for item in raw:
        if not isinstance(item, dict):
            return None
        tool = str(item.get("tool") or item.get("name") or "").strip()
        args = item.get("args") or {}
        if not tool or not isinstance(args, dict):
            return None
        # Model bazen 'islem' alanini unutuyor; tarayici icin guvenli tamamla.
        if tool == "tarayici" and not args.get("islem"):
            if str(args.get("url") or "").strip():
                args["islem"] = "ac"
            elif str(args.get("site") or "").strip() or str(args.get("sorgu") or "").strip():
                args["islem"] = "ara"
        steps.append({"tool": tool, "args": args})
    return steps


def _row_to_routine(row: dict) -> dict:
    try:
        steps = json.loads(row.get("steps") or "[]")
    except (TypeError, ValueError):
        steps = []
    return {
        "id": row.get("id"),
        "name": row.get("name"),
        "description": row.get("description", ""),
        "steps": steps if isinstance(steps, list) else [],
        "updated_at": row.get("updated_at", ""),
    }


def get_routine(name: str) -> dict | None:
    name = (name or "").strip()
    if not name:
        return None
    rows = query(
        "SELECT id, name, description, steps, updated_at FROM routines "
        "WHERE lower(name)=lower(?) LIMIT 1", (name,))
    return _row_to_routine(rows[0]) if rows else None


def list_routines() -> list[dict]:
    rows = query("SELECT id, name, description, steps, updated_at FROM routines "
                 "ORDER BY lower(name)")
    return [_row_to_routine(row) for row in rows]


def rutin(islem: str = "", ad: str = "", aciklama: str = "", adimlar=None) -> dict:
    action = (islem or "").strip().lower()
    name = (ad or "").strip()
    if not action:
        return {"success": False,
                "error": "islem gerekli: ekle, listele, sil, calistir"}

    if action in ("listele", "liste", "list"):
        routines = list_routines()
        summary = [{"name": r["name"], "description": r["description"],
                    "steps": len(r["steps"])} for r in routines]
        return {"success": True, "count": len(summary), "routines": summary,
                "message": (f"{len(summary)} rutin var." if summary
                            else "Kayitli rutin yok.")}

    if action in ("sil", "delete"):
        if not name:
            return {"success": False, "error": "Silinecek rutin adi gerekli."}
        removed = execute("DELETE FROM routines WHERE lower(name)=lower(?)", (name,))
        if removed <= 0:
            return {"success": False, "error": f"'{name}' adli rutin bulunamadi."}
        return {"success": True, "message": f"'{name}' rutini silindi."}

    if action in ("ekle", "kaydet", "add", "guncelle"):
        if not name:
            return {"success": False, "error": "Rutin adi gerekli."}
        steps = _parse_steps(adimlar)
        if steps is None:
            return {"success": False,
                    "error": ("adimlar gecersiz. Her adim "
                              "{'tool': '...', 'args': {...}} biciminde olmali.")}
        if not steps:
            return {"success": False, "error": "Rutinde en az bir adim olmali."}
        from tools import get_tool

        unknown = [step["tool"] for step in steps if get_tool(step["tool"]) is None]
        if unknown:
            return {"success": False,
                    "error": f"Bilinmeyen tool(lar): {', '.join(sorted(set(unknown)))}"}
        execute(
            "INSERT INTO routines(name, description, steps) VALUES(?,?,?) "
            "ON CONFLICT(name) DO UPDATE SET description=excluded.description, "
            "steps=excluded.steps, updated_at=datetime('now')",
            (name, (aciklama or "").strip(), json.dumps(steps, ensure_ascii=False)),
        )
        return {"success": True, "name": name, "steps": len(steps),
                "message": f"'{name}' rutini kaydedildi ({len(steps)} adim)."}

    if action in ("calistir", "run", "uygula"):
        if not name:
            return {"success": False, "error": "Calistirilacak rutin adi gerekli."}
        routine = get_routine(name)
        if not routine:
            return {"success": False, "error": f"'{name}' adli rutin bulunamadi."}
        from tools import execute_tool

        results = []
        for index, step in enumerate(routine["steps"], start=1):
            tool = step.get("tool")
            args = step.get("args") or {}
            result = execute_tool(tool, args)
            if not isinstance(result, dict):
                result = {"result": result}
            results.append({"step": index, "tool": tool, "result": result})
            if result.get("requires_confirmation") or result.get("ambiguous"):
                return {
                    "success": False,
                    "routine": routine["name"],
                    "executed": index - 1,
                    "results": results,
                    "error": (f"'{tool}' adimi onay/secim istiyor; rutin "
                              "guvenlik icin durduruldu."),
                }
            if result.get("error") or result.get("success") is False:
                return {
                    "success": False,
                    "routine": routine["name"],
                    "executed": index,
                    "results": results,
                    "error": (f"'{tool}' adimi basarisiz: "
                              f"{result.get('error') or 'bilinmeyen hata'}"),
                }
        log.info("Rutin calistirildi: %s (%d adim)", routine["name"], len(results))
        return {"success": True, "routine": routine["name"],
                "executed": len(results), "results": results,
                "message": f"'{routine['name']}' rutini tamamlandi "
                           f"({len(results)} adim)."}

    return {"success": False,
            "error": f"Bilinmeyen islem: {islem}. Gecerli: ekle, listele, sil, calistir"}
