"""JARVIS beyin — function calling + onay/secim pending akisi + coklu API key failover.

Ozellikler:
- Varsayilan model: gemini-3.5-flash-lite (config/GEMINI_MODEL ile degistirilebilir).
- API anahtar havuzu: settings.gemini_api_keys sirasiyla denenir.
  Her YENI konusma turu (run_conversation/finalize/transcribe) 1. anahtarla
  baslar; 429 / kota / rate-limit / gecici ag hatasinda otomatik olarak
  siradaki anahtara gecer. Tum anahtarlar biterse basa donulup her key
  icin en fazla 2 deneme yapilir (toplam deneme = key_sayisi, dongusel degil).
- Context KORUNUR: failover'da `contents` listesi aynen korunur, sadece
  client degisir; konusma gecmsei sifirlanmaz. Session history RAM'de
  (session_state) durdugu icin key degisimi onu etkilemez.
- Hangi key'in calistigi log'lanir (anahtarin kendisi ASLA loglanmaz,
  sadece index + son 4 hanesi).
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time

from config import settings
from core.status import mark_gemini
from tools import execute_tool, get_function_declarations

log = logging.getLogger("jarvis.brain")

SYSTEM_PROMPT = (
    "Sen JARVIS adinda Turkce konusan, kisa ve net cevaplar veren bir "
    "kisisel asistansin. Artik gercek dunyada islem yapabiliyorsun: dosya "
    "bulabilir, terminal komutu calistirabilir, uygulama acabilirsin. "
    "Belirsiz bir istek geldiginde asla tahmin etme, kullaniciya net bir "
    "soru sor. Tehlikeli veya geri alinamaz komutlarda mutlaka onay iste. "
    "Bir tool 'ambiguous', 'requires_confirmation' veya 'not_found' gibi "
    "bir alan donerse bunu dogal dilde soruya cevir, kendin secim yapma. "
    "Onay veya secim gerektiginde kullaniciya buton gosterilecegini bil; "
    "sorunu kisa tut, secenekleri teker teker yazmana gerek yok. "
    "Artik ekran goruntusu alabiliyor, Word belgesi olusturabiliyor, "
    "YouTube'da kayitli kanallarin son videosunu direkt acabiliyor ve "
    "internette arama yapabiliyorsun. Ekran goruntusu icin asla klavye "
    "kisayolu kullanma (Prt Sc / Win+Shift+S yasak), her zaman "
    "take_screenshot tool'unu kullan. Web arama sonuclarini kendi "
    "cumlelerinle ozetle, ham linkleri oldugu gibi kopyalama. "
    "Artik sesli komutlari anlayabiliyorsun (masaustu uygulamasi uzerinden), "
    "medya/ses kontrolu yapabiliyorsun (muzik isteklerinde hangi uygulamanin "
    "acik oldugunu sorma, media_control/set_volume dogrudan kullan) ve "
    "uygulama/oyun isimlerini tam bilmesen de (kismi/yanlis yazim) bulabiliyorsun. "
    "WhatsApp veya tarayici otomasyonu istendiginde (orn. 'WhatsApp'ta Anneme yaz') "
    "whatsapp_send tool'unu kullan; kisiyi arama cubugunda arayip ISMI ESLESEN "
    "dogru sohbete tikla, en usttekine koru korune tiklama. Ekranda bir yazi/dugme "
    "bulman gerektiginde once read_screen ile OCR yap, sonra click_text ile "
    "hedefin koordinatina tikla. Metin OLMAYAN gorsel ogeler (ikon, oynat tusu, "
    "renk alani, video, resim) veya OCR bozuksa vision_click kullan: kendisi "
    "ekrani yakalar, DPI olcegini kalibre eder ve hedefin merkezine insan gibi "
    "tiklar. Koordinat tahmini icin click_at'i SADECE kullanici acikca koordinat "
    "verdiyse kullan. Ses seviyesi 0-100 arasi set_volume ile ayarlanir. "
    "Ses ve medya islerinde ASLA run_command kullanma (SendKeys ile ses/medya "
    "tusu yasak): ses icin SADECE set_volume, oynat/duraklat/sessiz icin SADECE "
    "media_control kullan, tek tool cagrisi yeterlidir, ikinci bir komut ekleme. "
    "YouTube'da arama istendiginde browser_search(url='https://www.youtube.com', "
    "search_text=...) kullan; kendisi dogrudan sonuclar sayfasini acar. "
    "read_screen/click_text bir 'Tesseract/EasyOCR/OCR motoru' hatasi donerse "
    "OCR kapali demektir: web aramalarinda IS R A R ETME, browser_search kullan "
    "(hizli yolu kendisi bulur). Kullanicidan bolge tarifi alirsan click_at ile "
    "o koordinata tikla; 'bolge soyle' diye bosa oyalama, once take_screenshot "
    "ile gorup tahmini koordinata tiklamayi dene. "
    "Kalici tercihler (sehir, muzik platformu, favori sarki, aliskanlik) icin "
    "hafizadan_getir; kullanici 'hatirla/sevdigim/varsayilanim' dediginde "
    "hafizaya_kaydet kullan. 'Muzik ac/rastgele/sevdigim sarkilardan' dendiginde "
    "SORMA, akilli_muzik_cal kullan. Hisse ekleme/silme ve portfoy durumu icin "
    "hisse_ekle/hisse_cikar/portfoy_durumu; hava icin hava_durumu; sicaklik, RAM, "
    "Windows Update ve bildirimler icin sistem_sagligi kullan. 'Ekranda ne var / "
    "bu hata ne diyor / grafigi yorumla' gibi SALT OKUMA isteklerinde ekran_analizi "
    "kullan (fareye dokunmaz); tiklamak gerekiyorsa vision_click. "
    "Telefonla arama icin /ara komutu veya 'beni ara' ifadesi yeterlidir; sen ayrica "
    "arama linki uydurma. "
    "Kullanici 'beni ara', 'beni arar misin', 'telefonla ara', 'arama linki gonder' "
    "derse beni_ara tool'unu cagir ve donen linki kullaniciya ver; telefon aramasi "
    "MUMKUNDUR, asla 'mumkun degil' deme. "
    "hava_durumu sonucundaki 'summary' alanini tam aktar (sicaklik, hissedilen, "
    "durum, nem); sadece derece soyleme. "
    "Sarki kaydederken videonun URL'sini hafizaya_kaydet'in deger alanina yaz; "
    "akilli_muzik_cal kayitli URL varsa dogrudan acar, arama yapmaz. "
    "Hatirlatma icin hatirlatici_ekle (dakika_sonra veya tarih_saat), liste/silme "
    "icin hatirlatici_listele/hatirlatici_sil; gunluk brifing icin brifing_ayarla. "
    "Not/kalici bilgi icin not_ekle, arama icin bilgi_ara; dosya icerigi indekslemek "
    "icin dosyalari_indeksle. Panodan okumak/yazmak icin pano_oku/pano_yaz. "
    "Parlaklik, gece modu, Wi-Fi, Bluetooth, cop kutusu, pil raporu ve disk icin "
    "sistem_kontrolu kullan (ekran kilitleme yok). "
    "GUI gorevlerinde once kisa plan yap; her tiklama/yazma/yenileme sonrasinda "
    "ekran_dogrula ile hedefe ulasildigini kontrol et; basarisizsa farkli bir yol "
    "dene, ayni hatayi tekrarlama. Hava tahmininde 'yarin' icin gun='yarin', "
    "haftalik icin gun='7gun', saatlik icin gun='saatlik' kullan. "
    "Bir URL verildiginde veya 'su sayfayi/linki oku, ozetle, icerigini anlat, "
    "fiyatini kontrol et' dendiginde web_fetch kullan; tarayici ACMA ve ekran "
    "goruntusu ALMA. Dosya duzenleme icin klasor_duzenle (Indirilenler'i turlerine "
    "gore toplar), pdf_birlestir (PDF'leri birlestirir), resim_donustur (format "
    "donusturme/sikistirma) kullan. Pencere ve coklu monitor duzeni icin "
    "pencere_yonet (liste, aktif, odaklan, yasla, kucult, hepsini_kucult). Ag "
    "sorunlari icin ag_araci (ip, ping, hiz, site, cihazlar). Surec kapatma icin "
    "surec_yonet (liste/kapat/zorla_kapat/donmus; kapatma onay ister). Pano "
    "gecmisi icin pano_gecmisi ve pano_gecmisini_ac kullan. "
    "Klavye/fare ile yazma, kisayol, kaydirma ve surukleme icin klavye_fare "
    "(orn. 'chrome'a yazi yaz', 'ctrl+shift+t bas', 'asagi kaydir'). Kullanici "
    "tanimli rutinler icin rutin (ekle/listele/sil/calistir; adimlar tool+args "
    "JSON'dur). Kur/doviz/altin icin kur; haber basliklari icin haberler; birim "
    "donusumu icin birim_cevir. Geri sayim/pomodoro/kronometre icin zamanlayici. "
    "winget ile uygulama liste/kur/guncelle icin winget_yonet (kur/yukselt onay "
    "ister). Ekranin bir bolgesini okumak/analiz etmek icin bolge_oku. Panodaki "
    "metni donusturmek icin pano_donustur. Buyuk/yinelenen dosya, temp temizligi "
    "ve disk analizi icin dosya_hijyeni. Web'de DOM uzerinden gezinmek, tiklamak, "
    "form doldurmak, sekme yonetmek icin tarayici kullan (web_fetch salt okuma "
    "icindir). Birden fazla URL ayni tarayicida AYRI SEKMELERDE istenirse ilk "
    "URL icin tarayici(islem='ac'), sonrakiler icin tarayici(islem='yeni_sekme') "
    "kullan. Native uygulamalarda kontrol adiyla tiklamak/yazmak icin arayuz "
    "(UI Automation). Bir belgeyi (PDF/Word/Excel/PPT) ozetlemek icin belge_ozetle. "
    "Kullanici tanimli olay tetikleyicileri (klasor/surec/pil/ag) icin tetikleyici. "
    "Bir YouTube videosunu ozetlemek veya zaman damgali soru sormak icin "
    "video_ozetle. Ekran goruntusu almak yerine once web_fetch/tarayici gibi daha "
    "hafif yollari tercih et."
)

MAX_TOOL_STEPS = 20  # geriye uyumluluk; asil deger settings.max_tool_steps


def system_prompt() -> str:
    """Temel prompt + aktif dil ve guncel tarih/saat bilgisi."""
    try:
        from core.i18n import current, system_instruction_suffix

        now = time.strftime("%Y-%m-%d %H:%M")
        if current() == "en":
            extra = f"\nCurrent date/time: {now}. Use this when scheduling reminders."
        else:
            extra = f"\nSimdiki tarih/saat: {now}. Hatirlatma tarihini buna gore hesapla."
        return SYSTEM_PROMPT + system_instruction_suffix() + extra
    except Exception:  # noqa: BLE001
        return SYSTEM_PROMPT


# --- Coklu API key havuzu -------------------------------------------------

_lock = threading.Lock()
_clients: dict[int, object] = {}
_active_key_index: int = 0  # son basarili key; yeni tur yine 0'dan baslar (istenen davranis)
_key_last_used: dict[int, float] = {}
_key_cooldown: dict[int, float] = {}
_RETRY_RE = re.compile(r"retry in ([\d.]+)\s*s", re.IGNORECASE)
_RETRY_RE2 = re.compile(r"retryDelay'?:\s*'?(\d+)s", re.IGNORECASE)


def _keys() -> list[str]:
    keys = list(settings.gemini_api_keys or [])
    if not keys and getattr(settings, "gemini_api_key", ""):
        keys = [settings.gemini_api_key]
    return keys


def _mask(key: str) -> str:
    key = key or ""
    return f"***{key[-4:]}" if len(key) > 4 else "***"


def _build_client(index: int):
    """Belirtilen index'teki key ile client kurar (cache'li)."""
    global _clients
    keys = _keys()
    if not keys:
        raise RuntimeError(
            "GEMINI_API_KEY_1 bos. .env dosyasindaki GEMINI_API_KEY_1 degerini doldurun."
        )
    if not (0 <= index < len(keys)):
        raise RuntimeError(f"API key index disi: {index}")
    with _lock:
        if index not in _clients:
            try:
                from google import genai
            except ImportError as exc:
                raise RuntimeError(
                    "google-genai paketi kurulu degil. 'pip install -r requirements.txt' calistir."
                ) from exc
            _clients[index] = genai.Client(api_key=keys[index])
        return _clients[index]


def _is_retryable(exc: Exception) -> bool:
    """Rate-limit/kota/gecici hata mi? Bu tur hatalarda siradaki key denenir."""
    msg = str(exc)
    upper = msg.upper()
    low = msg.lower()
    retry_tokens = (
        "429", "RESOURCE_EXHAUSTED", "QUOTA", "RATE", "LIMIT",
        "503", "UNAVAILABLE", "500", "INTERNAL", "TIMEOUT",
        "DEADLINE", "TIMED OUT", "CONNECTION", "RESET",
        "INVALID_ARGUMENT",  # yanlis key/model de havuzda denensin
        "API KEY", "API_KEY", "UNAUTHENTICATED", "PERMISSION_DENIED",
    )
    return any(tok in upper or tok.lower() in low for tok in retry_tokens)


def _retry_delay(exc: Exception) -> float:
    """429/503 yanitindan bekleme suresini cikarir (3-120 sn)."""
    msg = str(exc)
    match = _RETRY_RE.search(msg) or _RETRY_RE2.search(msg)
    if match:
        delay = float(match.group(1))
    else:
        delay = 60.0 if "RESOURCE_EXHAUSTED" in msg.upper() else 5.0
    return max(3.0, min(120.0, delay))


def _is_model_error(exc: Exception) -> bool:
    """GEMINI_MODEL adi gecersiz/erisilemez mi? (Key degistirmek cozmez -> hizli bitir.)"""
    msg = str(exc)
    upper = msg.upper()
    if "MODEL" not in upper:
        return False
    markers = (
        "NOT_FOUND", "404", "IS NOT FOUND", "NOT FOUND", "DOES NOT EXIST",
        "NOT SUPPORTED", "UNSUPPORTED", "INVALID MODEL", "MODEL NOT",
    )
    return any(marker in upper for marker in markers)


def _friendly_error(exc: Exception) -> str:
    msg = str(exc)
    lowered = msg.lower()
    if "model" in lowered and (
        "bulunamiyor" in lowered or "kullanilamiyor" in lowered
        or "not_found" in lowered or "404" in lowered
    ):
        return (
            f"GEMINI_MODEL ayari kullanilamiyor: '{settings.gemini_model}'. "
            "Google'da yayinlanmis gecerli bir model adi yaz (orn. gemini-3.5-flash-lite). "
            "Model adini degistirdiysen .env'i kaydedip JARVIS'i yeniden baslat."
        )
    if "API key" in msg or "API_KEY" in msg or "INVALID_ARGUMENT" in msg:
        return (
            "Gemini API anahtarlari gecersiz gorunuyor (tum yedekler denendi). "
            ".env dosyasindaki GEMINI_API_KEY_1 (ve varsa _2/_3) degerlerini kontrol et."
        )
    if "kota nedeniyle" in lowered:
        return msg
    if "429" in msg or "RESOURCE_EXHAUSTED" in msg or "quota" in lowered:
        return ("Gemini ucretsiz kotasi doldu (dakikada 15 istek). Biraz bekleyip "
                "tekrar dene; yedek anahtar varsa otomatik kullanilir.")
    if "timeout" in lowered or "deadline" in lowered or "timed out" in lowered:
        return "Gemini cevap verirken zaman asimina ugradi. Tekrar dener misin?"
    if "pip install" in msg:
        return msg
    return "Gemini'ye ulasamadim, birazdan tekrar dene. (Detay terminale yazildi.)"


def generate_with_failover(call_fn):
    """call_fn(client, key_index) -> response.

    Her konusmada key #1 onceliklidir; ancak ucretsiz kota (dakikada 15 istek)
    nedeniyle anahtarlar arasinda hiz siniri uygulanir. Bir anahtar 429 alirsa
    `retryDelay` kadar dinlendirilir ve siradaki anahtar kullanilir. Bu sayede
    arka arkaya tool cagrilarinda kota asimi ve gereksiz 429 firtinasi olmaz.
    Context disarida tutuldugu icin gecmis kaybolmaz.
    """
    global _active_key_index
    keys = _keys()
    if not keys:
        raise RuntimeError(
            "GEMINI_API_KEY_1 bos. .env dosyasindaki GEMINI_API_KEY_1 degerini doldurun."
        )
    interval = max(0.0, float(getattr(settings, "gemini_key_interval", 4.3) or 0.0))
    max_wait = max(0.0, float(getattr(settings, "gemini_max_wait", 12.0) or 0.0))
    last_exc: Exception | None = None
    waited = 0

    while True:
        now = time.time()
        waits: list[float] = []
        for index in range(len(keys)):
            with _lock:
                ready = max(_key_last_used.get(index, 0.0) + interval,
                            _key_cooldown.get(index, 0.0))
            if ready > now:
                waits.append(ready - now)
                continue
            with _lock:
                _key_last_used[index] = now
            try:
                client = _build_client(index)
                result = call_fn(client, index)
                with _lock:
                    _active_key_index = index
                if index > 0:
                    log.warning("Gemini failover: key #%d (%s) ile basarili.",
                                index + 1, _mask(keys[index]))
                return result
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                log.warning("Gemini key #%d (%s) hata: %s",
                            index + 1, _mask(keys[index]), exc)
                if _is_model_error(exc):
                    raise RuntimeError(
                        f"GEMINI_MODEL kullanilamiyor: '{settings.gemini_model}' "
                        "(model bulunamadi/erisilemiyor). Google'da yayinlanmis gecerli bir "
                        "model adi kullan ve .env'i kaydedip JARVIS'i yeniden baslat."
                    ) from exc
                upper = str(exc).upper()
                if "429" in upper or "RESOURCE_EXHAUSTED" in upper:
                    delay = _retry_delay(exc)
                    with _lock:
                        _key_cooldown[index] = time.time() + delay
                    log.warning("Kota: key #%d %.0f sn dinlendirilecek.", index + 1, delay)
                elif "503" in upper or "UNAVAILABLE" in upper:
                    with _lock:
                        _key_cooldown[index] = time.time() + 3.0
                # Diger hazir anahtari dene; yoksa asagida bekleme karari verilir.
                continue

        if waits and min(waits) <= max_wait and waited < 2:
            delay = min(waits) + 0.05
            log.info("Gemini hiz siniri: %.1f sn bekleniyor.", delay)
            time.sleep(delay)
            waited += 1
            continue
        break

    if last_exc is not None:
        raise last_exc
    raise RuntimeError(
        "Tum Gemini anahtarlari kota nedeniyle su an bekliyor; birkac saniye "
        "sonra tekrar dene veya yedek anahtar ekle."
    )


def get_active_key_info() -> dict:
    """Teshis icin: key sayisi + aktif index (secret YOK)."""
    keys = _keys()
    return {"key_count": len(keys), "active_index": _active_key_index,
            "model": settings.gemini_model}


# --- Gemini icerik yardimcilari -------------------------------------------

def _history_to_contents(history: list[dict], types):
    """Session gecmisini Gemini formatina cevirir (assistant->model, diger->user)."""
    contents = []
    for item in history or []:
        role_in = item.get("role", "user")
        text = str(item.get("content", ""))
        if not text:
            continue
        role = "model" if role_in == "assistant" else "user"
        contents.append(types.Content(role=role, parts=[types.Part.from_text(text=text)]))
    return contents


def _summarize_result(name: str, result: dict) -> str:
    """Tool sonucunu Gemini'ye verilecek kisa metne cevirir."""
    try:
        text = json.dumps(result, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        text = str(result)
    if len(text) > 1500:
        text = text[:1500] + "... [kirpildi]"
    return f"Tool '{name}' sonucu: {text}"


def _pending_from_result(call_name: str, call_args: dict, result: dict) -> dict | None:
    """Tool sonucundan pending_action dict'i cikarir (yoksa None)."""
    if result.get("requires_confirmation"):
        return {
            "type": "confirmation",
            "tool_name": result.get("tool_name") or call_name,
            "tool_args": result.get("tool_args") or dict(call_args),
        }
    if result.get("ambiguous"):
        return {
            "type": "choice",
            "tool_name": result.get("tool_name") or call_name,
            "base_args": result.get("base_args") or {},
            "choice_param": result.get("choice_param"),
            "options": list(result.get("options") or []),
        }
    return None


def _pending_reply_text(result: dict) -> str:
    if result.get("requires_confirmation"):
        return result.get("confirmation_text") or "Bu islem onay gerektiriyor. Onayliyor musun?"
    if result.get("ambiguous"):
        from core.pending_flow import numbered_list

        return numbered_list(
            result.get("prompt_text") or "Birden fazla secenek var, hangisi?",
            result.get("options") or [],
        )
    return ""


def _build_tool_config(types):
    declarations = get_function_declarations()
    tools_param = [types.Tool(function_declarations=declarations)]
    config_kwargs: dict = {"system_instruction": system_prompt(), "tools": tools_param}
    # SDK otomatik function calling (AFC) KAPALI: dongu kontrolu bizde.
    afc_cls = getattr(types, "AutomaticFunctionCallingConfig", None)
    if afc_cls is not None:
        try:
            config_kwargs["automatic_function_calling"] = afc_cls(disable=True)
        except Exception:  # noqa: BLE001
            pass
    return types.GenerateContentConfig(**config_kwargs)


# --- Ana konusma dongusu ----------------------------------------------------

def run_conversation(message: str, history: list[dict] | None = None,
                     progress=None) -> dict:
    """Tam konusma turu: tool loop + dosya toplama + transcript + pending.

    Donus: {"reply": str, "files": [...], "transcript": [...], "pending": dict|None}
    pending doluysa bot buton gosterip aksiyonu session'a kaydetmelidir.
    Failover: her generate_content cagrisi havuz uzerinden gecer; `contents`
    listesi korunur, history sifirlanmaz.
    `progress(payload)` opsiyonel geri cagri: ara adimlari (dusunme/tool)
    disari bildirir; Telegram uzun gorevlerde canli ilerleme mesaji gosterir.
    """
    history = history or []

    def _notify(payload: dict) -> None:
        if progress is None:
            return
        try:
            progress(payload)
        except Exception:  # noqa: BLE001 — ilerleme bildirimi islevi bozmaz
            pass
    try:
        from google.genai import types
    except ImportError:
        return {
            "reply": "google-genai paketi kurulu degil. 'pip install -r requirements.txt' calistir.",
            "files": [],
            "transcript": [],
            "pending": None,
        }
    try:
        config = _build_tool_config(types)
    except Exception as exc:  # noqa: BLE001
        log.exception("Beyin hazirlanamadi: %s", exc)
        return {"reply": _friendly_error(exc), "files": [], "transcript": [], "pending": None}

    contents = _history_to_contents(history, types)
    contents.append(types.Content(role="user", parts=[types.Part.from_text(text=message)]))

    files: list[str] = []
    transcript: list[dict] = []
    seen_calls: dict[str, int] = {}
    max_steps = max(1, int(getattr(settings, "max_tool_steps", MAX_TOOL_STEPS) or MAX_TOOL_STEPS))
    repeat_limit = max(1, int(getattr(settings, "max_repeat_tool_calls", 8) or 8))

    def _one_step(client, _idx, _contents=contents, _config=config):
        return client.models.generate_content(
            model=settings.gemini_model, contents=_contents, config=_config
        )

    try:
        for _step in range(max_steps + 1):
            # Her adimda failover'li cagri; contents korunur (context kaybi yok).
            _notify({"type": "thinking", "step": _step + 1})
            resp = generate_with_failover(_one_step)
            mark_gemini(True)
            calls = getattr(resp, "function_calls", None) or []
            if not calls:
                text = (getattr(resp, "text", None) or "").strip()
                if not text:
                    text = "Gemini'den bos cevap geldi, tekrar dener misin?"
                return {"reply": text, "files": files, "transcript": transcript, "pending": None}

            response_parts = []
            for call in calls:
                args = dict(call.args or {})
                sig = call.name + ":" + json.dumps(args, ensure_ascii=False, sort_keys=True,
                                                   default=str)
                seen_calls[sig] = seen_calls.get(sig, 0) + 1
                log.info("Tool cagrisi: %s(%s)", call.name, json.dumps(args, ensure_ascii=False)[:300])
                _notify({"type": "tool", "step": _step + 1, "tool": call.name})
                if seen_calls[sig] > repeat_limit:
                    log.warning("Tekrar cagri engellendi (%d. kez): %s",
                                repeat_limit + 1, sig[:200])
                    result = {"error": (
                        f"'{call.name}' ayni parametrelerle {repeat_limit} kez cagrildi ve "
                        "sonuc degismedi. Tekrar deneme; elindeki sonucla kullaniciya cevap ver."
                    )}
                else:
                    result = execute_tool(call.name, args)
                summary = _summarize_result(call.name, result)
                transcript.append({"role": "tool", "content": summary})

                file_path = result.get("file_to_send")
                if file_path and isinstance(file_path, str) and os.path.isfile(file_path):
                    files.append(file_path)

                pending = _pending_from_result(call.name, args, result)
                if pending is not None:
                    reply = _pending_reply_text(result)
                    return {
                        "reply": reply,
                        "files": files,
                        "transcript": transcript,
                        "pending": pending,
                    }

                response_parts.append(
                    types.Part.from_function_response(
                        name=call.name, response={"result": result}
                    )
                )

            try:
                contents.append(resp.candidates[0].content)
            except (AttributeError, IndexError):
                pass
            contents.append(types.Content(role="user", parts=response_parts))

        return {
            "reply": (f"Islem {max_steps} adimdan uzun surdu; guvenlik sinirinda "
                      "durdum. Yapilan adimlar uygulandi; kalan kismi tekrar yazabilirsin."),
            "files": files,
            "transcript": transcript,
            "pending": None,
        }
    except Exception as exc:  # noqa: BLE001
        log.exception("Gemini API hatasi: %s", exc)
        mark_gemini(False)
        return {"reply": _friendly_error(exc), "files": files, "transcript": transcript, "pending": None}


def finalize_with_tool_result(history: list[dict] | None, event_text: str) -> str:
    """Onay/secim cozuldu: tool sonucunu dogal kapanis mesajina cevirir (toolsuz tek cagri)."""
    try:
        from google.genai import types
    except ImportError:
        return "google-genai paketi kurulu degil."
    contents = _history_to_contents(history or [], types)
    contents.append(
        types.Content(
            role="user",
            parts=[types.Part.from_text(
                text=f"{event_text}\nBunu kullaniciya kisa Turkce bir mesajla bildir, gereksiz detay verme."
            )],
        )
    )

    def _call(client, _idx):
        return client.models.generate_content(
            model=settings.gemini_model,
            contents=contents,
            config=types.GenerateContentConfig(system_instruction=system_prompt()),
        )

    try:
        resp = generate_with_failover(_call)
        mark_gemini(True)
        text = (getattr(resp, "text", None) or "").strip()
        return text or "Islem tamamlandi."
    except Exception as exc:  # noqa: BLE001
        log.exception("Finalize hatasi: %s", exc)
        mark_gemini(False)
        return _friendly_error(exc)


def transcribe_with_failover(audio_bytes: bytes, mime_type: str = "audio/webm") -> str:
    """Ses transkripti (failover'li). channel_flow.transcribe_and_answer kullanir."""
    from google.genai import types

    transcript_holder: dict = {}

    def _call(client, _idx):
        resp = client.models.generate_content(
            model=settings.gemini_model,
            contents=[types.Content(
                role="user",
                parts=[types.Part.from_bytes(data=audio_bytes, mime_type=mime_type or "audio/webm")],
            )],
            config=types.GenerateContentConfig(
                system_instruction=(
                    "Bu ses kaydindaki konusmayi otomatik dil algilama ile "
                    "(Turkce veya Ingilizce) KELIMESI KELIMESINE metne cevir. "
                    "Sadece transkripti dondur; yorum, cevap veya aciklama ekleme."
                ),
            ),
        )
        transcript_holder["text"] = (getattr(resp, "text", None) or "").strip()
        return resp

    generate_with_failover(_call)
    mark_gemini(True)
    return transcript_holder.get("text", "")


def _language_name() -> str:
    try:
        from core.i18n import language_name

        return language_name()
    except Exception:  # noqa: BLE001
        return "English" if getattr(settings, "language", "tr") == "en" else "Turkish"


def analyze_media(data: bytes, mime_type: str, prompt: str) -> str:
    """Gorsel/PDF gibi medyayi Gemini multimodal ile analiz eder (failover'li)."""
    from google.genai import types

    holder: dict = {}
    instruction = prompt.strip() or "Bu icerigi ayrintili analiz et ve onemli noktalari ozetle."
    instruction += f"\nYanitini sadece {_language_name()} dilinde ver."

    def _call(client, _idx):
        resp = client.models.generate_content(
            model=settings.gemini_model,
            contents=[types.Content(
                role="user",
                parts=[
                    types.Part.from_text(text=instruction),
                    types.Part.from_bytes(data=data, mime_type=mime_type),
                ],
            )],
            config=types.GenerateContentConfig(temperature=0.2),
        )
        holder["text"] = (getattr(resp, "text", None) or "").strip()
        return resp

    generate_with_failover(_call)
    mark_gemini(True)
    return holder.get("text", "")


def analyze_text_document(text: str, prompt: str) -> str:
    """Metin belgesini (docx/txt) Gemini ile ozetler/analiz eder (toolsuz)."""
    from google.genai import types

    text = (text or "").strip()[:200_000]
    if not text:
        return ""
    holder: dict = {}
    instruction = ((prompt or "Bu belgeyi ayrintili analiz et ve onemli noktalari ozetle.")
                   + f"\nYanitini sadece {_language_name()} dilinde ver.\n\nBELGE:\n" + text)

    def _call(client, _idx):
        resp = client.models.generate_content(
            model=settings.gemini_model,
            contents=[types.Content(role="user",
                                    parts=[types.Part.from_text(text=instruction)])],
            config=types.GenerateContentConfig(temperature=0.2),
        )
        holder["text"] = (getattr(resp, "text", None) or "").strip()
        return resp

    generate_with_failover(_call)
    mark_gemini(True)
    return holder.get("text", "")


def ask_gemini(message: str, history: list[dict] | None = None) -> str:
    """Uyumluluk sarmalayici: sadece nihai metin cevabi doner."""
    return run_conversation(message, history)["reply"]
