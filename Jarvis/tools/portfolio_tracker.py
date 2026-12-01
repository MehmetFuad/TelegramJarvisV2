"""portfolio_tracker — hafif BIST/global hisse takibi (Tool #20 modulu).

yfinance/pandas GIBI AGIR PAKETLER KULLANILMAZ. Yahoo Finance'in ucretsiz
`chart` JSON uc noktasi `requests` ile cagrilir; bu hem RAM'i dusuk tutar hem
de pandas/numpy catismalarindan etkilenmez.

Tablolar: `portfolio(symbol, quantity, cost)` (core/db.py).
Tool'lar: hisse_ekle, hisse_cikar, portfoy_durumu.
"""
from __future__ import annotations

import logging
import time
from urllib.parse import quote

import requests

from core.db import execute, query

log = logging.getLogger("jarvis.portfolio")

YAHOO_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "application/json",
}
_TIMEOUT = 9
_CACHE_TTL = 45
_CACHE: dict[str, tuple[float, dict | None]] = {}
_RESOLVED: dict[str, str] = {}

HISSE_EKLE_SCHEMA = {
    "name": "hisse_ekle",
    "description": (
        "Portfoye hisse ekler. BIST icin sembol yeterlidir (THYAO -> THYAO.IS "
        "otomatik denenir); global icin AAPL, MSFT gibi yazilir. Maliyet "
        "verilmezse anlik fiyat maliyet kabul edilir."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "sembol": {"type": "string", "description": "Hisse sembolu (orn. THYAO, AAPL)."},
            "adet": {"type": "number", "description": "Lot/adet (varsayilan 1)."},
            "maliyet": {"type": "number", "description": "Birim maliyet (opsiyonel)."},
        },
        "required": ["sembol"],
    },
}

HISSE_CIKAR_SCHEMA = {
    "name": "hisse_cikar",
    "description": "Portfoyden hisse cikarir.",
    "parameters": {
        "type": "object",
        "properties": {
            "sembol": {"type": "string", "description": "Cikarilacak sembol."},
        },
        "required": ["sembol"],
    },
}

PORTFOY_SCHEMA = {
    "name": "portfoy_durumu",
    "description": (
        "Kayitli hisselerin anlik fiyatini, gunluk degisim yuzdesini ve "
        "maliyete gore kar/zarar durumunu ozetler."
    ),
    "parameters": {"type": "object", "properties": {}},
}


def _normalize(symbol: str) -> str:
    return (symbol or "").strip().upper().replace(" ", "")


def _candidates(symbol: str) -> list[str]:
    symbol = _normalize(symbol)
    if not symbol:
        return []
    if symbol in _RESOLVED:
        return [_RESOLVED[symbol]]
    if "." in symbol:
        return [symbol]
    # BIST sembolleri genelde 4-5 harf; once global, sonra .IS dene.
    if symbol.isalpha() and 3 <= len(symbol) <= 6:
        return [symbol, f"{symbol}.IS"]
    return [symbol]


def _parse_chart(data: dict) -> dict | None:
    try:
        result = (data.get("chart") or {}).get("result") or []
        if not result:
            return None
        meta = result[0].get("meta") or {}
        price = meta.get("regularMarketPrice")
        prev = meta.get("chartPreviousClose") or meta.get("previousClose")
        if price is None:
            closes = ((result[0].get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
            closes = [value for value in closes if value is not None]
            price = closes[-1] if closes else None
        if price is None:
            return None
        price = float(price)
        prev = float(prev) if prev not in (None, 0) else price
        change_pct = ((price - prev) / prev * 100.0) if prev else 0.0
        return {
            "price": round(price, 4),
            "prev_close": round(prev, 4),
            "change_pct": round(change_pct, 2),
            "currency": meta.get("currency") or "",
            "symbol": meta.get("symbol") or "",
        }
    except (TypeError, ValueError, IndexError):
        return None


def _fetch_one(symbol: str) -> tuple[str, dict] | tuple[None, None]:
    now = time.time()
    cached = _CACHE.get(symbol)
    if cached and now - cached[0] < _CACHE_TTL:
        data = cached[1]
        if data:
            return data["resolved"], data["quote"]
        return None, None
    for candidate in _candidates(symbol):
        try:
            resp = requests.get(
                YAHOO_URL.format(symbol=quote(candidate, safe="")),
                headers=HEADERS, timeout=_TIMEOUT,
            )
            if resp.status_code != 200:
                continue
            quote_data = _parse_chart(resp.json())
            if quote_data:
                _RESOLVED[symbol] = candidate
                _CACHE[symbol] = (now, {"resolved": candidate, "quote": quote_data})
                return candidate, quote_data
        except Exception as exc:  # noqa: BLE001
            log.debug("Fiyat alinamadi (%s): %s", candidate, exc)
    _CACHE[symbol] = (now, None)
    return None, None


def resolve_symbol(symbol: str) -> str | None:
    resolved, quote_data = _fetch_one(symbol)
    return resolved if quote_data else None


def get_quotes(symbols: list[str]) -> dict[str, dict | None]:
    out: dict[str, dict | None] = {}
    for symbol in symbols:
        key = _normalize(symbol)
        if not key:
            continue
        resolved, quote_data = _fetch_one(key)
        if quote_data:
            quote_data = dict(quote_data)
            quote_data["resolved_symbol"] = resolved
        out[key] = quote_data
    return out


def list_holdings() -> list[dict]:
    return query("SELECT symbol, quantity, cost, added_at FROM portfolio ORDER BY symbol")


def symbols() -> list[str]:
    return [row["symbol"] for row in list_holdings()]


def hisse_ekle(sembol: str, adet: float = 1, maliyet: float | None = None) -> dict:
    symbol = _normalize(sembol)
    if not symbol:
        return {"success": False, "error": "Sembol bos olmamali."}
    try:
        quantity = float(adet or 1)
    except (TypeError, ValueError):
        return {"success": False, "error": "Adet sayi olmali."}
    if quantity <= 0:
        return {"success": False, "error": "Adet pozitif olmali."}
    unit_cost = None
    if maliyet not in (None, ""):
        try:
            unit_cost = float(maliyet)
        except (TypeError, ValueError):
            return {"success": False, "error": "Maliyet sayi olmali."}
    resolved, quote_data = _fetch_one(symbol)
    if unit_cost is None:
        unit_cost = float(quote_data["price"]) if quote_data else 0.0
    execute(
        "INSERT INTO portfolio(symbol, quantity, cost) VALUES(?,?,?) "
        "ON CONFLICT(symbol) DO UPDATE SET quantity=excluded.quantity, cost=excluded.cost",
        (symbol, quantity, unit_cost),
    )
    return {"success": True, "symbol": symbol,
            "resolved_symbol": resolved or symbol,
            "quantity": quantity, "cost": round(unit_cost, 4),
            "price": quote_data["price"] if quote_data else None,
            "message": f"{symbol} portfoye eklendi ({quantity} adet, maliyet {unit_cost:.4f})."}


def hisse_cikar(sembol: str) -> dict:
    symbol = _normalize(sembol)
    if not symbol:
        return {"success": False, "error": "Sembol bos olmamali."}
    removed = execute("DELETE FROM portfolio WHERE symbol=?", (symbol,))
    if removed <= 0:
        return {"success": False, "error": f"{symbol} portfoyde yok."}
    return {"success": True, "symbol": symbol,
            "message": f"{symbol} portfoyden cikarildi."}


def portfoy_durumu() -> dict:
    holdings = list_holdings()
    if not holdings:
        return {"success": True, "empty": True, "holdings": [], "totals": {},
                "summary": "Portfoyde kayitli hisse yok efendim."}
    quotes = get_quotes([row["symbol"] for row in holdings])
    rows: list[dict] = []
    total_value = total_cost = 0.0
    for holding in holdings:
        symbol = holding["symbol"]
        quantity = float(holding["quantity"] or 0)
        cost = float(holding["cost"] or 0)
        quote_data = quotes.get(symbol)
        price = float(quote_data["price"]) if quote_data else None
        change_pct = float(quote_data["change_pct"]) if quote_data else None
        value = price * quantity if price is not None else 0.0
        cost_total = cost * quantity
        profit = value - cost_total if price is not None else None
        profit_pct = (profit / cost_total * 100.0) if profit is not None and cost_total else None
        total_value += value
        total_cost += cost_total
        rows.append({
            "symbol": symbol, "quantity": quantity, "cost": cost,
            "price": price, "change_pct": change_pct,
            "value": round(value, 2),
            "profit": round(profit, 2) if profit is not None else None,
            "profit_pct": round(profit_pct, 2) if profit_pct is not None else None,
        })
    total_profit = total_value - total_cost
    total_profit_pct = (total_profit / total_cost * 100.0) if total_cost else 0.0
    lines = [f"{row['symbol']}: {row['price']} ({row['change_pct']:+.2f}%)"
             if row["price"] is not None else f"{row['symbol']}: fiyat alinamadi"
             for row in rows]
    summary = ("Portfoy: " + " | ".join(lines) +
               f" | Toplam deger {total_value:.2f}, kar/zarar {total_profit:+.2f} "
               f"({total_profit_pct:+.2f}%)")
    return {
        "success": True, "empty": False, "holdings": rows,
        "totals": {"value": round(total_value, 2), "cost": round(total_cost, 2),
                   "profit": round(total_profit, 2),
                   "profit_pct": round(total_profit_pct, 2)},
        "summary": summary,
    }
