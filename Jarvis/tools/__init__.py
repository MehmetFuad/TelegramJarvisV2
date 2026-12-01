"""Tool registry — JARVIS'in tum yeteneklerinin tek kayit noktasi.

Yeni tool eklemek icin:
  1. tools/ altina <ad>.py dosyasi yaz (TOOL_SCHEMA + fonksiyon icermeli).
  2. Asagidaki _REGISTRY listesine bir satir ekle.
Bu kadar — Gemini sEmasi otomatik uretilir, calistirma otomatik baglanir.

Her registry girdisi:
    {"name": ..., "description": ..., "parameters": {...JSON schema...},
     "function": <cagrilabilir>}
"""
from __future__ import annotations

import logging

log = logging.getLogger("jarvis.tools")

from tools.browser_automation import BROWSER_SEARCH_SCHEMA, WHATSAPP_SEND_SCHEMA
from tools.browser_automation import browser_search, whatsapp_send
from tools.clipboard_tool import (PANO_GECMISI_SCHEMA, PANO_GECMISINI_AC_SCHEMA,
                                  PANO_OKU_SCHEMA, PANO_YAZ_SCHEMA)
from tools.clipboard_tool import (pano_gecmisi, pano_gecmisini_ac, pano_oku,
                                  pano_yaz)
from tools.create_document import TOOL_SCHEMA as CREATE_DOC_SCHEMA
from tools.create_document import create_document
from tools.find_file import TOOL_SCHEMA as FIND_FILE_SCHEMA
from tools.find_file import find_file
from tools.knowledge_base import (BELGE_OZETLE_SCHEMA, BILGI_ARA_SCHEMA,
                                  DOSYA_INDEKS_SCHEMA, NOT_EKLE_SCHEMA,
                                  NOT_SIL_SCHEMA)
from tools.knowledge_base import (belge_ozetle, bilgi_ara, dosyalari_indeksle,
                                  not_ekle, not_sil)
from tools.media_control import MEDIA_CONTROL_SCHEMA, SET_VOLUME_SCHEMA
from tools.media_control import media_control, set_volume
from tools.memory_music import (AKILLI_MUZIK_SCHEMA, HAFIZA_GETIR_SCHEMA,
                                HAFIZA_KAYDET_SCHEMA)
from tools.memory_music import akilli_muzik_cal, hafizadan_getir, hafizaya_kaydet
from tools.open_application import LEARN_APP_SCHEMA
from tools.open_application import TOOL_SCHEMA as OPEN_APP_SCHEMA
from tools.open_application import learn_application, open_application
from tools.phone_tool import BENI_ARA_SCHEMA, beni_ara
from tools.reminders import (BRIFING_AYARLA_SCHEMA, HATIRLATICI_EKLE_SCHEMA,
                             HATIRLATICI_LISTELE_SCHEMA, HATIRLATICI_SIL_SCHEMA)
from tools.reminders import (brifing_ayarla, hatirlatici_ekle,
                             hatirlatici_listele, hatirlatici_sil)
from tools.run_command import TOOL_SCHEMA as RUN_COMMAND_SCHEMA
from tools.run_command import run_command
from tools.screen_vision import (CLICK_AT_SCHEMA, CLICK_TEXT_SCHEMA,
                                 READ_SCREEN_SCHEMA, SCREEN_ANALYZE_SCHEMA,
                                 SCREEN_VERIFY_SCHEMA)
from tools.screen_vision import (click_at, click_text, ekran_analizi,
                                 ekran_dogrula, read_screen)
from tools.shortcut_scanner import TOOL_SCHEMA as SCAN_SCHEMA
from tools.shortcut_scanner import refresh_shortcuts
from tools.portfolio_tracker import (HISSE_CIKAR_SCHEMA, HISSE_EKLE_SCHEMA,
                                     PORTFOY_SCHEMA)
from tools.portfolio_tracker import hisse_cikar, hisse_ekle, portfoy_durumu
from tools.system_health import SISTEM_SAGLIGI_SCHEMA, sistem_sagligi
from tools.system_control import SISTEM_KONTROL_SCHEMA, sistem_kontrolu
from tools.take_screenshot import TOOL_SCHEMA as SCREENSHOT_SCHEMA
from tools.take_screenshot import take_screenshot
from tools.vision_click import OPENAI_TOOL as VISION_CLICK_OPENAI_TOOL
from tools.vision_click import TOOL_SCHEMA as VISION_CLICK_SCHEMA
from tools.vision_click import vision_click
from tools.web_search import TOOL_SCHEMA as WEB_SEARCH_SCHEMA
from tools.web_search import web_search
from tools.weather_tool import HAVA_DURUMU_SCHEMA, hava_durumu
from tools.youtube import GET_LATEST_VIDEO_SCHEMA, REGISTER_CHANNEL_SCHEMA
from tools.youtube import get_latest_video, register_channel
from tools.file_organizer import (KLASOR_DUZENLE_SCHEMA, PDF_BIRLESTIR_SCHEMA,
                                  RESIM_DONUSTUR_SCHEMA, klasor_duzenle,
                                  pdf_birlestir, resim_donustur)
from tools.network_tools import AG_ARACI_SCHEMA, ag_araci
from tools.process_killer import SUREC_YONET_SCHEMA, surec_yonet
from tools.web_fetch import WEB_FETCH_SCHEMA, web_fetch
from tools.window_manager import PENCERE_YONET_SCHEMA, pencere_yonet
from tools.keyboard_tool import KLAVYE_FARE_SCHEMA, klavye_fare
from tools.routines import RUTIN_SCHEMA, rutin
from tools.daily_info import (BIRIM_CEVIR_SCHEMA, HABERLER_SCHEMA, KUR_SCHEMA,
                              birim_cevir, haberler, kur)
from tools.timer_tool import ZAMANLAYICI_SCHEMA, zamanlayici
from tools.winget_tool import WINGET_YONET_SCHEMA, winget_yonet
from tools.region_ocr import BOLGE_OKU_SCHEMA, bolge_oku
from tools.clipboard_transform import PANO_DONUSTUR_SCHEMA, pano_donustur
from tools.file_hygiene import DOSYA_HIJYENI_SCHEMA, dosya_hijyeni
from tools.browser_tool import TARAYICI_SCHEMA, tarayici
from tools.uia_tool import ARAYUZ_SCHEMA, arayuz
from tools.triggers_tool import TETIKLEYICI_SCHEMA, tetikleyici
from tools.video_tool import VIDEO_OZETLE_SCHEMA, video_ozetle

_REGISTRY: list[dict] = [
    {
        "name": FIND_FILE_SCHEMA["name"],
        "description": FIND_FILE_SCHEMA["description"],
        "parameters": FIND_FILE_SCHEMA["parameters"],
        "function": find_file,
    },
    {
        "name": RUN_COMMAND_SCHEMA["name"],
        "description": RUN_COMMAND_SCHEMA["description"],
        "parameters": RUN_COMMAND_SCHEMA["parameters"],
        "function": run_command,
    },
    {
        "name": OPEN_APP_SCHEMA["name"],
        "description": OPEN_APP_SCHEMA["description"],
        "parameters": OPEN_APP_SCHEMA["parameters"],
        "function": open_application,
    },
    {
        "name": SCREENSHOT_SCHEMA["name"],
        "description": SCREENSHOT_SCHEMA["description"],
        "parameters": SCREENSHOT_SCHEMA["parameters"],
        "function": take_screenshot,
    },
    {
        "name": CREATE_DOC_SCHEMA["name"],
        "description": CREATE_DOC_SCHEMA["description"],
        "parameters": CREATE_DOC_SCHEMA["parameters"],
        "function": create_document,
    },
    {
        "name": GET_LATEST_VIDEO_SCHEMA["name"],
        "description": GET_LATEST_VIDEO_SCHEMA["description"],
        "parameters": GET_LATEST_VIDEO_SCHEMA["parameters"],
        "function": get_latest_video,
    },
    {
        "name": REGISTER_CHANNEL_SCHEMA["name"],
        "description": REGISTER_CHANNEL_SCHEMA["description"],
        "parameters": REGISTER_CHANNEL_SCHEMA["parameters"],
        "function": register_channel,
    },
    {
        "name": WEB_SEARCH_SCHEMA["name"],
        "description": WEB_SEARCH_SCHEMA["description"],
        "parameters": WEB_SEARCH_SCHEMA["parameters"],
        "function": web_search,
    },
    {
        "name": LEARN_APP_SCHEMA["name"],
        "description": LEARN_APP_SCHEMA["description"],
        "parameters": LEARN_APP_SCHEMA["parameters"],
        "function": learn_application,
    },
    {
        "name": SCAN_SCHEMA["name"],
        "description": SCAN_SCHEMA["description"],
        "parameters": SCAN_SCHEMA["parameters"],
        "function": refresh_shortcuts,
    },
    {
        "name": MEDIA_CONTROL_SCHEMA["name"],
        "description": MEDIA_CONTROL_SCHEMA["description"],
        "parameters": MEDIA_CONTROL_SCHEMA["parameters"],
        "function": media_control,
    },
    {
        "name": SET_VOLUME_SCHEMA["name"],
        "description": SET_VOLUME_SCHEMA["description"],
        "parameters": SET_VOLUME_SCHEMA["parameters"],
        "function": set_volume,
    },
    {
        "name": WHATSAPP_SEND_SCHEMA["name"],
        "description": WHATSAPP_SEND_SCHEMA["description"],
        "parameters": WHATSAPP_SEND_SCHEMA["parameters"],
        "function": whatsapp_send,
    },
    {
        "name": BROWSER_SEARCH_SCHEMA["name"],
        "description": BROWSER_SEARCH_SCHEMA["description"],
        "parameters": BROWSER_SEARCH_SCHEMA["parameters"],
        "function": browser_search,
    },
    {
        "name": READ_SCREEN_SCHEMA["name"],
        "description": READ_SCREEN_SCHEMA["description"],
        "parameters": READ_SCREEN_SCHEMA["parameters"],
        "function": read_screen,
    },
    {
        "name": CLICK_TEXT_SCHEMA["name"],
        "description": CLICK_TEXT_SCHEMA["description"],
        "parameters": CLICK_TEXT_SCHEMA["parameters"],
        "function": click_text,
    },
    {
        "name": CLICK_AT_SCHEMA["name"],
        "description": CLICK_AT_SCHEMA["description"],
        "parameters": CLICK_AT_SCHEMA["parameters"],
        "function": click_at,
    },
    {
        "name": VISION_CLICK_SCHEMA["name"],
        "description": VISION_CLICK_SCHEMA["description"],
        "parameters": VISION_CLICK_SCHEMA["parameters"],
        "function": vision_click,
    },
    {
        "name": SCREEN_ANALYZE_SCHEMA["name"],
        "description": SCREEN_ANALYZE_SCHEMA["description"],
        "parameters": SCREEN_ANALYZE_SCHEMA["parameters"],
        "function": ekran_analizi,
    },
    {
        "name": HAFIZA_KAYDET_SCHEMA["name"],
        "description": HAFIZA_KAYDET_SCHEMA["description"],
        "parameters": HAFIZA_KAYDET_SCHEMA["parameters"],
        "function": hafizaya_kaydet,
    },
    {
        "name": HAFIZA_GETIR_SCHEMA["name"],
        "description": HAFIZA_GETIR_SCHEMA["description"],
        "parameters": HAFIZA_GETIR_SCHEMA["parameters"],
        "function": hafizadan_getir,
    },
    {
        "name": AKILLI_MUZIK_SCHEMA["name"],
        "description": AKILLI_MUZIK_SCHEMA["description"],
        "parameters": AKILLI_MUZIK_SCHEMA["parameters"],
        "function": akilli_muzik_cal,
    },
    {
        "name": HISSE_EKLE_SCHEMA["name"],
        "description": HISSE_EKLE_SCHEMA["description"],
        "parameters": HISSE_EKLE_SCHEMA["parameters"],
        "function": hisse_ekle,
    },
    {
        "name": HISSE_CIKAR_SCHEMA["name"],
        "description": HISSE_CIKAR_SCHEMA["description"],
        "parameters": HISSE_CIKAR_SCHEMA["parameters"],
        "function": hisse_cikar,
    },
    {
        "name": PORTFOY_SCHEMA["name"],
        "description": PORTFOY_SCHEMA["description"],
        "parameters": PORTFOY_SCHEMA["parameters"],
        "function": portfoy_durumu,
    },
    {
        "name": SISTEM_SAGLIGI_SCHEMA["name"],
        "description": SISTEM_SAGLIGI_SCHEMA["description"],
        "parameters": SISTEM_SAGLIGI_SCHEMA["parameters"],
        "function": sistem_sagligi,
    },
    {
        "name": HAVA_DURUMU_SCHEMA["name"],
        "description": HAVA_DURUMU_SCHEMA["description"],
        "parameters": HAVA_DURUMU_SCHEMA["parameters"],
        "function": hava_durumu,
    },
    {
        "name": BENI_ARA_SCHEMA["name"],
        "description": BENI_ARA_SCHEMA["description"],
        "parameters": BENI_ARA_SCHEMA["parameters"],
        "function": beni_ara,
    },
    {
        "name": PANO_OKU_SCHEMA["name"],
        "description": PANO_OKU_SCHEMA["description"],
        "parameters": PANO_OKU_SCHEMA["parameters"],
        "function": pano_oku,
    },
    {
        "name": PANO_YAZ_SCHEMA["name"],
        "description": PANO_YAZ_SCHEMA["description"],
        "parameters": PANO_YAZ_SCHEMA["parameters"],
        "function": pano_yaz,
    },
    {
        "name": SISTEM_KONTROL_SCHEMA["name"],
        "description": SISTEM_KONTROL_SCHEMA["description"],
        "parameters": SISTEM_KONTROL_SCHEMA["parameters"],
        "function": sistem_kontrolu,
    },
    {
        "name": HATIRLATICI_EKLE_SCHEMA["name"],
        "description": HATIRLATICI_EKLE_SCHEMA["description"],
        "parameters": HATIRLATICI_EKLE_SCHEMA["parameters"],
        "function": hatirlatici_ekle,
    },
    {
        "name": HATIRLATICI_LISTELE_SCHEMA["name"],
        "description": HATIRLATICI_LISTELE_SCHEMA["description"],
        "parameters": HATIRLATICI_LISTELE_SCHEMA["parameters"],
        "function": hatirlatici_listele,
    },
    {
        "name": HATIRLATICI_SIL_SCHEMA["name"],
        "description": HATIRLATICI_SIL_SCHEMA["description"],
        "parameters": HATIRLATICI_SIL_SCHEMA["parameters"],
        "function": hatirlatici_sil,
    },
    {
        "name": BRIFING_AYARLA_SCHEMA["name"],
        "description": BRIFING_AYARLA_SCHEMA["description"],
        "parameters": BRIFING_AYARLA_SCHEMA["parameters"],
        "function": brifing_ayarla,
    },
    {
        "name": NOT_EKLE_SCHEMA["name"],
        "description": NOT_EKLE_SCHEMA["description"],
        "parameters": NOT_EKLE_SCHEMA["parameters"],
        "function": not_ekle,
    },
    {
        "name": BILGI_ARA_SCHEMA["name"],
        "description": BILGI_ARA_SCHEMA["description"],
        "parameters": BILGI_ARA_SCHEMA["parameters"],
        "function": bilgi_ara,
    },
    {
        "name": NOT_SIL_SCHEMA["name"],
        "description": NOT_SIL_SCHEMA["description"],
        "parameters": NOT_SIL_SCHEMA["parameters"],
        "function": not_sil,
    },
    {
        "name": DOSYA_INDEKS_SCHEMA["name"],
        "description": DOSYA_INDEKS_SCHEMA["description"],
        "parameters": DOSYA_INDEKS_SCHEMA["parameters"],
        "function": dosyalari_indeksle,
    },
    {
        "name": SCREEN_VERIFY_SCHEMA["name"],
        "description": SCREEN_VERIFY_SCHEMA["description"],
        "parameters": SCREEN_VERIFY_SCHEMA["parameters"],
        "function": ekran_dogrula,
    },
    {
        "name": WEB_FETCH_SCHEMA["name"],
        "description": WEB_FETCH_SCHEMA["description"],
        "parameters": WEB_FETCH_SCHEMA["parameters"],
        "function": web_fetch,
    },
    {
        "name": KLASOR_DUZENLE_SCHEMA["name"],
        "description": KLASOR_DUZENLE_SCHEMA["description"],
        "parameters": KLASOR_DUZENLE_SCHEMA["parameters"],
        "function": klasor_duzenle,
    },
    {
        "name": PDF_BIRLESTIR_SCHEMA["name"],
        "description": PDF_BIRLESTIR_SCHEMA["description"],
        "parameters": PDF_BIRLESTIR_SCHEMA["parameters"],
        "function": pdf_birlestir,
    },
    {
        "name": RESIM_DONUSTUR_SCHEMA["name"],
        "description": RESIM_DONUSTUR_SCHEMA["description"],
        "parameters": RESIM_DONUSTUR_SCHEMA["parameters"],
        "function": resim_donustur,
    },
    {
        "name": PENCERE_YONET_SCHEMA["name"],
        "description": PENCERE_YONET_SCHEMA["description"],
        "parameters": PENCERE_YONET_SCHEMA["parameters"],
        "function": pencere_yonet,
    },
    {
        "name": AG_ARACI_SCHEMA["name"],
        "description": AG_ARACI_SCHEMA["description"],
        "parameters": AG_ARACI_SCHEMA["parameters"],
        "function": ag_araci,
    },
    {
        "name": SUREC_YONET_SCHEMA["name"],
        "description": SUREC_YONET_SCHEMA["description"],
        "parameters": SUREC_YONET_SCHEMA["parameters"],
        "function": surec_yonet,
    },
    {
        "name": PANO_GECMISI_SCHEMA["name"],
        "description": PANO_GECMISI_SCHEMA["description"],
        "parameters": PANO_GECMISI_SCHEMA["parameters"],
        "function": pano_gecmisi,
    },
    {
        "name": PANO_GECMISINI_AC_SCHEMA["name"],
        "description": PANO_GECMISINI_AC_SCHEMA["description"],
        "parameters": PANO_GECMISINI_AC_SCHEMA["parameters"],
        "function": pano_gecmisini_ac,
    },
    {
        "name": KLAVYE_FARE_SCHEMA["name"],
        "description": KLAVYE_FARE_SCHEMA["description"],
        "parameters": KLAVYE_FARE_SCHEMA["parameters"],
        "function": klavye_fare,
    },
    {
        "name": RUTIN_SCHEMA["name"],
        "description": RUTIN_SCHEMA["description"],
        "parameters": RUTIN_SCHEMA["parameters"],
        "function": rutin,
    },
    {
        "name": KUR_SCHEMA["name"],
        "description": KUR_SCHEMA["description"],
        "parameters": KUR_SCHEMA["parameters"],
        "function": kur,
    },
    {
        "name": HABERLER_SCHEMA["name"],
        "description": HABERLER_SCHEMA["description"],
        "parameters": HABERLER_SCHEMA["parameters"],
        "function": haberler,
    },
    {
        "name": BIRIM_CEVIR_SCHEMA["name"],
        "description": BIRIM_CEVIR_SCHEMA["description"],
        "parameters": BIRIM_CEVIR_SCHEMA["parameters"],
        "function": birim_cevir,
    },
    {
        "name": ZAMANLAYICI_SCHEMA["name"],
        "description": ZAMANLAYICI_SCHEMA["description"],
        "parameters": ZAMANLAYICI_SCHEMA["parameters"],
        "function": zamanlayici,
    },
    {
        "name": WINGET_YONET_SCHEMA["name"],
        "description": WINGET_YONET_SCHEMA["description"],
        "parameters": WINGET_YONET_SCHEMA["parameters"],
        "function": winget_yonet,
    },
    {
        "name": BOLGE_OKU_SCHEMA["name"],
        "description": BOLGE_OKU_SCHEMA["description"],
        "parameters": BOLGE_OKU_SCHEMA["parameters"],
        "function": bolge_oku,
    },
    {
        "name": PANO_DONUSTUR_SCHEMA["name"],
        "description": PANO_DONUSTUR_SCHEMA["description"],
        "parameters": PANO_DONUSTUR_SCHEMA["parameters"],
        "function": pano_donustur,
    },
    {
        "name": DOSYA_HIJYENI_SCHEMA["name"],
        "description": DOSYA_HIJYENI_SCHEMA["description"],
        "parameters": DOSYA_HIJYENI_SCHEMA["parameters"],
        "function": dosya_hijyeni,
    },
    {
        "name": TARAYICI_SCHEMA["name"],
        "description": TARAYICI_SCHEMA["description"],
        "parameters": TARAYICI_SCHEMA["parameters"],
        "function": tarayici,
    },
    {
        "name": ARAYUZ_SCHEMA["name"],
        "description": ARAYUZ_SCHEMA["description"],
        "parameters": ARAYUZ_SCHEMA["parameters"],
        "function": arayuz,
    },
    {
        "name": BELGE_OZETLE_SCHEMA["name"],
        "description": BELGE_OZETLE_SCHEMA["description"],
        "parameters": BELGE_OZETLE_SCHEMA["parameters"],
        "function": belge_ozetle,
    },
    {
        "name": TETIKLEYICI_SCHEMA["name"],
        "description": TETIKLEYICI_SCHEMA["description"],
        "parameters": TETIKLEYICI_SCHEMA["parameters"],
        "function": tetikleyici,
    },
    {
        "name": VIDEO_OZETLE_SCHEMA["name"],
        "description": VIDEO_OZETLE_SCHEMA["description"],
        "parameters": VIDEO_OZETLE_SCHEMA["parameters"],
        "function": video_ozetle,
    },
]

try:
    from tools.plugin_loader import load_plugins

    _REGISTRY.extend(load_plugins({entry["name"] for entry in _REGISTRY}))
except Exception as exc:  # noqa: BLE001
    log.warning("Plugin yukleyici baslatilamadi: %s", exc)


def list_tools() -> list[dict]:
    """Kayitli tool'larin kopyasini doner."""
    return [dict(entry) for entry in _REGISTRY]


def get_tool(name: str) -> dict | None:
    for entry in _REGISTRY:
        if entry["name"] == name:
            return entry
    return None


def execute_tool(name: str, args: dict | None = None, confirmed: bool = False) -> dict:
    """Tool'u guvenli sekilde calistirir; her durumda dict doner (crash yok).

    BaseException da yakalanir (pytesseract SystemExit gibi): tek bir tool
    hatasi butun bot process'ini olduremez. Gercek kapatma sinyalleri
    (KeyboardInterrupt/Cancelled) aynen yukseltilir.

    `confirmed=True`, kullanicinin bir onay akisini onayladigini belirtir; bu
    durumda `_confirmed` parametresini destekleyen tool'lara bayrak enjekte
    edilir (guvenlik kontrollerini ikinci kez tetiklemeden islemi calistirir).
    """
    import asyncio

    entry = get_tool(name)
    if entry is None:
        return {"error": f"Bilinmeyen tool: {name}"}
    args = dict(args or {})
    # Gemini'nin fazladan gonderdigi alanlari ele (sadece semadaki parametreler).
    allowed = set(entry["parameters"].get("properties", {}).keys())
    filtered = {k: v for k, v in args.items() if k in allowed}
    if confirmed:
        try:
            import inspect

            if "_confirmed" in inspect.signature(entry["function"]).parameters:
                filtered["_confirmed"] = True
        except (TypeError, ValueError):
            pass
    try:
        result = entry["function"](**filtered)
    except TypeError as exc:
        return {"error": f"Parametre hatasi ({name}): {exc}"}
    except (KeyboardInterrupt, asyncio.CancelledError):
        raise
    except BaseException as exc:  # noqa: BLE001 — SystemExit dahil
        return {"error": f"Tool hatasi ({name}): {exc}"}
    if not isinstance(result, dict):
        return {"result": result}
    return result


def get_function_declarations():
    """Registry'yi google-genai function_declarations formatina cevirir.

    google SDK import'u bilerek fonksiyon icinde yapilir: paket kurulu
    degilse bile tools modulu ve testler calisabilsin.
    """
    from google.genai import types

    return [
        types.FunctionDeclaration(
            name=entry["name"],
            description=entry["description"],
            parameters_json_schema=entry["parameters"],
        )
        for entry in _REGISTRY
    ]
