"""phone_tool — 'beni ara' istegini Gemini uzerinden guvenilir hale getirir.

Kullanicinin farkli cumle kaliplariyla ('beni arar misin', 'telefonla ara')
telefon aramasi istemesi durumunda Gemini bu tool'u cagirir; tek kullanimlik
arama linki uretilir. Boylece modelin 'arama mumkun degil' demesi engellenir.
"""
from __future__ import annotations

from config import settings

BENI_ARA_SCHEMA = {
    "name": "beni_ara",
    "description": (
        "Kullaniciyi telefonla arar: tek kullanimlik JARVIS arama linki uretir. "
        "'Beni ara', 'beni arar misin', 'telefonla ara', 'arama linki gonder' "
        "gibi isteklerde KULLAN. Telefon aramasi MUMKUNDUR; asla 'mumkun degil' "
        "deme. Sonucu kullaniciya linkle birlikte aktar."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "sebep": {
                "type": "string",
                "description": "Arama sebebi (opsiyonel; borsa uyarisi, hatirlatma vb.).",
            },
        },
    },
}


def beni_ara(sebep: str = "") -> dict:
    """Tek kullanimlik arama linki olusturur (Telegram'a ayrica gondermez)."""
    from core.phone_call import build_call_message, create_call, public_base_url

    reason = (sebep or "").strip() or (
        "Beni aradiniz efendim, size nasil yardimci olabilirim?"
    )
    info = create_call(reason)
    message = build_call_message(info["reason"], info["url"], info["ttl"])
    tunnel_ready = bool((settings.public_base_url or "").strip())
    if not tunnel_ready:
        message += ("\nNot: Telefonun erisebilmesi icin Cloudflare Tunnel'in "
                    "hazir olmasi gerekir (run.py otomatik baslatir).")
    return {
        "success": True,
        "url": info["url"],
        "ttl": info["ttl"],
        "tunnel_ready": tunnel_ready,
        "message": message,
        "public_base": public_base_url(),
    }
