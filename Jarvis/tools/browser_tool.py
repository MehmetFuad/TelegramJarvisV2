"""browser_tool — Playwright ile DOM tabanli gercek tarayici kontrolu.

Arac: tarayici(islem=...)
  ac          -> URL ac
  ara         -> site/sorgu ile arama (youtube/google/bing/ddg/yandex);
                 ilk_sonuc=True ise YouTube'da ilk videoyu acar
  tikla       -> secici / metin / (x,y) ile tikla
  yaz         -> secici / etiket / placeholder alanina yaz; enter=True ile gonder
  oku         -> sayfa metnini doner (ozetlenmek uzere)
  baslik      -> baslik + URL
  sekmeler / yeni_sekme / sekme_sec / sekme_kapat
  geri / ileri / yenile / ekran / kapat

OCR + fare (vision_click) yerine DOM uzerinden calisir; web_fetch ile birlikte
kullanildiginda web isleri cok daha guvenilir olur.
"""
from __future__ import annotations

import logging

log = logging.getLogger("jarvis.browser_tool")

TARAYICI_SCHEMA = {
    "name": "tarayici",
    "description": (
        "Gercek tarayiciyi (Playwright + Chrome) DOM uzerinden kontrol eder. "
        "islem: ac (url), ara (site+sorgu; ilk_sonuc=True YouTube ilk video), "
        "tikla (secici veya metin veya x/y), yaz (secici/etiket/placeholder + "
        "metin; enter), oku (sayfa metni), baslik, sekmeler, yeni_sekme, "
        "sekme_sec, sekme_kapat, geri, ileri, yenile, ekran, kapat. "
        "Ornekler: 'youtube'da lofi ara ve ilk videoyu ac', 'bu formu doldur', "
        "'acik sekmeleri listele'. Web sayfasi okumak icin web_fetch daha hizlidir."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "islem": {
                "type": "string",
                "enum": ["ac", "ara", "tikla", "yaz", "oku", "baslik",
                         "sekmeler", "yeni_sekme", "sekme_sec", "sekme_kapat",
                         "geri", "ileri", "yenile", "ekran", "kapat"],
                "description": "Yapilacak tarayici islemi.",
            },
            "url": {"type": "string", "description": "ac/yeni_sekme icin URL."},
            "site": {
                "type": "string",
                "description": "ara icin site/URL (youtube, google, bing, duckduckgo veya https://...).",
            },
            "sorgu": {"type": "string", "description": "ara icin arama metni."},
            "ilk_sonuc": {
                "type": "boolean",
                "description": "ara sonrasi ilk sonucu/videoyu ac (YouTube destekli).",
            },
            "secici": {
                "type": "string",
                "description": "CSS secici (orn. 'input[name=q]', 'button#submit').",
            },
            "metin": {
                "type": "string",
                "description": "tikla icin gorunen metin veya yaz icin metin.",
            },
            "etiket": {"type": "string", "description": "yaz icin form etiketi (label)."},
            "placeholder": {
                "type": "string",
                "description": "yaz icin placeholder metni.",
            },
            "x": {"type": "integer", "description": "tikla icin yatay piksel."},
            "y": {"type": "integer", "description": "tikla icin dikey piksel."},
            "enter": {"type": "boolean", "description": "yaz sonrasi Enter'a bas."},
            "index": {"type": "integer", "description": "sekme_sec/sekme_kapat icin index."},
            "max_chars": {"type": "integer", "description": "oku icin en fazla karakter."},
        },
        "required": ["islem"],
    },
}


def tarayici(islem: str = "", url: str = "", site: str = "", sorgu: str = "",
             ilk_sonuc: bool = False, secici: str = "", metin: str = "",
             etiket: str = "", placeholder: str = "", x=None, y=None,
             enter: bool = False, index=None, max_chars=None) -> dict:
    action = (islem or "").strip().lower()
    # Rutin/adim yazarken 'islem' unutulursa argumanlardan guvenli tahmin yap.
    if not action:
        if (url or "").strip():
            action = "ac"
        elif (site or "").strip() or (sorgu or "").strip():
            action = "ara"
        elif index is not None:
            action = "sekme_sec"
        elif x is not None and y is not None:
            action = "tikla"
    if not action:
        return {"success": False,
                "error": ("islem belirtilmedi. Ornek: islem='ac' + url, "
                          "veya islem='ara' + site/sorgu.")}
    params = {
        "url": url, "site": site, "sorgu": sorgu, "ilk_sonuc": bool(ilk_sonuc),
        "secici": secici, "metin": metin, "etiket": etiket,
        "placeholder": placeholder, "x": x, "y": y, "enter": bool(enter),
        "index": index, "max_chars": max_chars,
    }
    try:
        from core import browser_session

        return browser_session.run_action(action, params)
    except ImportError:
        return {"success": False,
                "error": ("Playwright kurulu degil. 'pip install playwright' "
                          "calistir; Chrome yoksa 'playwright install chromium'.")}
    except Exception as exc:  # noqa: BLE001
        log.warning("Tarayici islemi basarisiz (%s): %s", islem, exc)
        return {"success": False, "error": f"Tarayici hatasi: {exc}"}
