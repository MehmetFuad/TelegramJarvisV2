"""plugin_loader — `plugins/` klasorunden yerel Python becerileri yukler.

Plugin sozlesmesi (plugins/ornek_plugin.py):
    TOOL_SCHEMAS = [
        {
            "name": "benzersiz_tool_adi",
            "description": "Ne yapar?",
            "parameters": { ... JSON Schema ... },
            "function": cagrilabilir_fonksiyon,   # dict dondurmeli
        },
    ]

Alternatif olarak `def register() -> list[dict]` tanimlanabilir.
Guvenlik: plugin'ler tam kullanici yetkisiyle calisir; yalnizca guvendiginiz
dosyalari `plugins/` icine koyun. Hatali plugin servisi cokertmez; loglanir.
"""
from __future__ import annotations

import importlib.util
import logging
import re
import sys
from pathlib import Path

from config import BASE_DIR

log = logging.getLogger("jarvis.plugins")

PLUGIN_DIR = BASE_DIR / "plugins"
_NAME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]{1,60}$")
PLUGIN_INFO: list[dict] = []


def _validate(entry: dict, plugin_name: str, known: set[str]) -> dict | None:
    if not isinstance(entry, dict):
        return None
    name = str(entry.get("name") or "").strip()
    description = str(entry.get("description") or "").strip()
    parameters = entry.get("parameters")
    function = entry.get("function")
    if not _NAME_RE.match(name) or not description or not isinstance(parameters, dict):
        log.warning("Plugin %s: gecersiz tool tanimi (%s).", plugin_name, name or "?")
        return None
    if name in known:
        log.warning("Plugin %s: '%s' zaten kayitli, atlandi.", plugin_name, name)
        return None
    if not callable(function):
        log.warning("Plugin %s: '%s' fonksiyonu cagrilabilir degil.", plugin_name, name)
        return None
    parameters.setdefault("type", "object")
    parameters.setdefault("properties", {})
    return {"name": name, "description": description,
            "parameters": parameters, "function": function,
            "_plugin": plugin_name}


def load_plugins(known_names: set[str]) -> list[dict]:
    """plugins/*.py dosyalarini yukler; registry'ye eklenecek girdileri doner."""
    if not PLUGIN_DIR.is_dir():
        return []
    loaded: list[dict] = []
    known = set(known_names)
    for path in sorted(PLUGIN_DIR.glob("*.py")):
        if path.name.startswith("_"):
            continue
        module_name = f"jarvis_plugin_{path.stem}"
        try:
            spec = importlib.util.spec_from_file_location(module_name, path)
            if spec is None or spec.loader is None:
                continue
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            spec.loader.exec_module(module)
        except Exception as exc:  # noqa: BLE001
            log.warning("Plugin yuklenemedi (%s): %s", path.name, exc)
            continue
        entries = getattr(module, "TOOL_SCHEMAS", None)
        if entries is None and hasattr(module, "register"):
            try:
                entries = module.register()
            except Exception as exc:  # noqa: BLE001
                log.warning("Plugin register hatasi (%s): %s", path.name, exc)
                continue
        if not isinstance(entries, list):
            log.warning("Plugin %s: TOOL_SCHEMAS listesi yok.", path.name)
            continue
        accepted = 0
        for entry in entries:
            valid = _validate(entry, path.name, known)
            if valid is None:
                continue
            known.add(valid["name"])
            loaded.append(valid)
            accepted += 1
        if accepted:
            PLUGIN_INFO.append({"file": path.name, "tools": accepted})
            log.info("Plugin yuklendi: %s (%d tool)", path.name, accepted)
    return loaded
