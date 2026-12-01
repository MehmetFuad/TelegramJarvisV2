# JARVIS — Kisisel Yapay Zeka Asistani

Windows üzerinde çalışan, Telegram ve yerel masaüstü panelinden Türkçe komutla
bilgisayarını yöneten kişisel asistan. Gemini'nin function calling ve multimodal
(görsel) yeteneklerini kullanır: sohbet etmez, gerçek işlem yapar (uygulama açar,
dosya bulur, sesi ayarlar, ekranı okur, görsel öğelere tıklar, mesaj gönderir...).

**JARVIS v2.0** ile ücretsiz telefon araması (Piper TTS + Cloudflare Tunnel),
kalıcı hafıza, akıllı müzik, portföy/hava/sistem takibi, arka plan gözcüsü ve
Glassmorphism HUD arayüzü eklendi. Tüm yeni özellikler **ücretsizdir**; ağır
`yfinance`/`pandas` bağımlılığı yerine hafif HTTP/JSON kullanılır. Ses: yerel
**Piper `tr_TR-fahrettin-medium`** (CPU, 0 GPU; model ~60 MB, ilk kullanımda
indirilir). Ölçülen boşta RAM tüketimi: **~82 MB** (masaüstü `pywebview` penceresi
ve Piper/ONNX ses modeli hariç; ses modeli ~150 MB ekler).

> **Neler yapabildiğinin tam ve güncel listesi:** [ABILITIES.md](ABILITIES.md)

---

## Hızlı başlangıç

1. **Python 3.11/3.12 (64-bit)** kur; kurulumda **“Add python.exe to PATH”** işaretle.
2. Proje klasöründe PowerShell aç ve çalıştır:
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\kurulum.ps1
   ```
3. `.env.example` → `.env` kopyala; `TELEGRAM_BOT_TOKEN`,
   `ALLOWED_TELEGRAM_USER_ID` ve `GEMINI_API_KEY_1` alanlarını doldur.
4. Arka plan servisi: `.\.venv\Scripts\python.exe run.py`
   Masaüstü paneli: `.\.venv\Scripts\python.exe app.py`
5. Telegram’da `/start`; panel: [http://127.0.0.1:8000](http://127.0.0.1:8000).

> İlk çalıştırmada `data/` klasörü ve yerel Piper ses modeli (~60 MB) otomatik
> oluşturulur/indirilir; sonrasında ses tamamen çevrimdışı çalışır. Ayrıntılı
> adımlar aşağıdadır.

---

## 1. Gereksinimler

| Gereksinim | Detay |
|---|---|
| **İşletim sistemi** | **Windows 10 veya 11** (zorunlu). Linux/macOS'ta çalışmaz; `pywin32`, `pycaw`, `win32com`, Win32 API kullanılır. |
| **Python** | **3.11 veya 3.12** (önerilen). 3.10 desteklenir. **3.13 ve üzeri önerilmez**; `pywin32`, `pycaw`, `pywebview` gibi paketlerde uyum sorunları çıkabilir. |
| **İnternet** | Gemini API için gerekli. İlk OCR kullanımında Türkçe dil dosyası indirilir. |
| **Disk** | ~500 MB (sanal ortam + paketler) + Piper ses modeli ~60 MB (ilk indirme). Proje kendisi ~150 KB'dır. |
| **Mikrofon** | Opsiyonel (masaüstü panelinde sesli komut için). |
| **Tesseract OCR** | Opsiyonel (ekran okuma / OCR için). **v4 veya üzeri**. PATH'e eklemek zorunlu değildir. |
| **Telefon araması** | Opsiyonel. Yerel **Piper** TTS (ücretsiz, anahtarsız) + Cloudflare Tunnel (ücretsiz). Mikrofon/HTTPS gerekir. |
| **Yönetici izni** | **Gerekmez.** Kurulum ve çalışma normal kullanıcı yetkisiyle yapılır. |

> `__pycache__` klasörleri **kurulmaz**; Python ilk çalıştırmada kendisi
> oluşturur. Depoda görünmemeleri normaldir, eksiklik değildir.

---

## 2. Kurulum (adım adım)

### 2.1 Projeyi indir

- **Git ile:** `git clone <repo-adresi>` (önerilir; güncellemesi kolaydır)
- **ZIP ile:** GitHub sayfasında **Code → Download ZIP** → sağ tık **Extract All**

Öneri: `C:\Jarvis` gibi **kısa ve yerel** bir klasör seç. OneDrive/Google Drive
gibi senkronize klasörlerde log ve SQLite dosyaları kilitlenebilir veya eski
sürümler geri gelebilir.

### 2.2 Python'u kur

1. [python.org/downloads](https://www.python.org/downloads/) → **Python 3.11.x
   veya 3.12.x** (64-bit).
2. Kurulumun ilk ekranında **“Add python.exe to PATH”** kutusunu **mutlaka**
   işaretle.
3. Yeni bir PowerShell aç ve doğrula:

```powershell
python --version
```

> Birden fazla Python varsa sorun değil; kurulum script'i projeye özel `.venv`
> oluşturur ve onu kullanır. Sisteme bir şey bulaştırmaz.

### 2.3 Otomatik kurulum

Proje klasöründe PowerShell aç (boş yere **Shift + sağ tık → “Open PowerShell
window here”**):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\kurulum.ps1
```

Script: Python sürümünü kontrol eder → `.venv` oluşturur → bağımlılıkları kurar
→ `.env` yoksa `.env.example`'dan kopyalar → sonraki adımları yazar.

“Script çalıştırılamıyor / execution policy” hatası alırsan `-ExecutionPolicy
Bypass` kısmını atlama. Kalıcı çözüm (opsiyonel):

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

**Manuel kurulum (script'siz):**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

### 2.4 Gemini API anahtarı al

1. [Google AI Studio → API Keys](https://aistudio.google.com/app/apikey)
   adresine Google hesabınla gir.
2. **“Create API key”** → projeyi seç → anahtarı kopyala.
3. Ücretsiz kotada günlük/dakikalık limit olabilir. Limit dolarsa asistan
   “yogun” der; yedek anahtar tanımlarsan otomatik geçer.

**Tek anahtar yeterlidir.** `.env` içinde yalnızca `GEMINI_API_KEY_1`
doldurursan sistem çalışır ve hiçbir yedeğe geçmez.

**Çoklu anahtar (opsiyonel):** `GEMINI_API_KEY_2` … `GEMINI_API_KEY_5` de
doldurulabilir (toplam 5). Sıra:

1. `GEMINI_API_KEY_1` denenir.
2. Kota/limit/hata olursa sıradaki (`_2`, `_3`, …) denenir.
3. Anahtarlar arasında ~4.3 sn hız sınırı vardır (ücretsiz 15 RPM).
4. Bir sonraki mesajda tekrar `_1` öncelikli başlanır; 429 alan anahtar
   `retryDelay` kadar dinlendirilir.

Anahtar değişse bile **sohbet bağlamı korunur**; geçmiş sıfırlanmaz.

### 2.5 Telegram botu oluştur

1. Telegram'da [@BotFather](https://t.me/BotFather) ile sohbet başlat.
2. `/newbot` gönder:
   - **Bot adı** (görünen isim),
   - **kullanıcı adı** (`bot` ile bitmeli, benzersiz).
3. BotFather sana şu formatta bir **token** verir:

```
<botfather-token>
```

Token **şifre gibidir**; kimseyle paylaşma, ekran görüntüsüne alma, koda yazma.
Sızarsa BotFather'da `/revoke` ile iptal edip yenisini al.

### 2.6 Kendi Telegram kullanıcı ID'ni öğren

Bot yalnızca **senin** hesabından gelen komutlara cevap verir. ID'ni öğrenmek
için [@userinfobot](https://t.me/userinfobot) ile sohbet başlat; `Id: 123456789`
gibi bir sayı verir. Not al.

### 2.7 `.env` dosyasını doldur

Proje klasöründeki `.env` dosyasını Not Defteri ile aç (gizli dosya olabilir;
“Tüm dosyalar” seç):

```dotenv
# --- Telegram ---
TELEGRAM_BOT_TOKEN=<botfather-token>
ALLOWED_TELEGRAM_USER_ID=<telegram-user-id>

# --- Gemini ---
GEMINI_API_KEY_1=<gemini-api-key>
# Yedek kullanmayacaksan _2 ve _3'u bos birak:
GEMINI_API_KEY_2=
GEMINI_API_KEY_3=
GEMINI_MODEL=gemini-3.5-flash-lite

# --- Dashboard (varsayilanlar yeterli) ---
DASHBOARD_HOST=127.0.0.1
DASHBOARD_PORT=8000
```

Kurallar:

- Değerlerin etrafına **tırnak koyma**: `GEMINI_API_KEY_1="<gemini-api-key>"` yerine
  `GEMINI_API_KEY_1=<gemini-api-key>`.
- `=` işaretinin iki yanında **boşluk bırakma**.
- Satır başına `#` yorum satırıdır; anahtarı yorum satırına yazma.
- Dosyayı **UTF-8** kaydet; adı **tam olarak `.env`** kalmalı (`.env.txt`
  olursa okunmaz).
- Dosyayı **silme/yeniden adlandırma**; JARVIS tüm ayarları buradan okur.

### 2.8 Çalıştır

**Arka plan servisi (Telegram botu + dashboard):**

```powershell
.\.venv\Scripts\python.exe run.py
```

Başarılı çıktı örneği:

```
Dashboard: http://127.0.0.1:8000 adresinden erisilebilir.
JARVIS Telegram botu baslatiliyor (polling)...
Bot calisiyor. Durdurmak icin Ctrl+C.
```

**Masaüstü uygulaması (ayrı terminal veya çift tık):**

```powershell
.\.venv\Scripts\python.exe app.py
```

Pencere açılır; backend kapalıysa kendisi başlatır. Pencereyi kapatmak botu
durdurmaz.

**Telegram'dan test:** bota `/start`, ardından örn. `Notepad ac` yaz.

**Dashboard:** tarayıcıdan [http://127.0.0.1:8000](http://127.0.0.1:8000).
Durum, canlı log, onay geçmişi, komut paneli, uygulama/kanal yönetimi burada.

### 2.9 Masaüstü kısayolu ve otomatik başlangıç (opsiyonel)

```powershell
# Masaustune JARVIS kisayolu
powershell -ExecutionPolicy Bypass -File scripts\masaustu_kisayolu_olustur.ps1

# Bilgisayar acilinca arka planda otomatik baslat (Gorev Zamanlayici)
powershell -ExecutionPolicy Bypass -File scripts\kur_otomatik_baslangic.ps1

# Otomatik baslangici kaldir
powershell -ExecutionPolicy Bypass -File scripts\otomatik_baslangici_kaldir.ps1
```

Notlar:

- Otomatik başlangıç **oturum açınca** çalışır.
- Proje klasörünü taşırsan kısayol/otomatik başlangıç eski yolu gösterir; iki
  script'i yeniden çalıştır.
- Durdurmak için: Telegram `/kapat`, dashboard **Durdur** veya Görev
  Yöneticisi'nden Python süreci.

### 2.10 OCR (ekran okuma) — opsiyonel

1. [UB-Mannheim Tesseract](https://github.com/UB-Mannheim/tesseract/wiki)
   → **v5 (64-bit)** kur.
2. Kurulumda **Turkish** dilini işaretle (zorunlu değil; JARVIS eksikse ilk
   kullanımda indirir).
3. PATH'e eklemek **zorunlu değildir**: JARVIS `Program Files` altında v4+ arar
   ve PATH'teki eski sürümü yok sayar.
4. Kurulumdan sonra JARVIS'i yeniden başlat. İlk OCR birkaç saniye yavaş
   olabilir (dil dosyası indirir).

Tesseract olmadan da her şey çalışır; yalnızca metin OCR özellikleri anlaşılır
hata verir. **Görsel tıklama (`vision_click`) Tesseract'a ihtiyaç duymaz**;
Gemini multimodal ile çalışır.

### 2.11 Telefon araması + ücretsiz Cloudflare Tunnel (opsiyonel)

JARVIS seni telefonundan arayabilir: Telegram `/ara` (veya "beni ara") →
tek kullanımlık link → telefonda neon "JARVIS CALL" ekranı → mikrofonla konuş →
JARVIS sesiyle yanıt. Ses yerel **Piper** (`tr_TR-fahrettin-medium`) ile üretilir;
tamamen ücretsizdir, API anahtarı istemez ve çevrimdışı çalışır.

1. Bağımlılıkları kur (requirements ile birlikte gelir):

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

2. Cloudflare Tunnel'ı **yalnızca bir kez** kur (ücretsiz, hesap gerekmez):

```powershell
winget install --id Cloudflare.cloudflared
```

`run.py` her açılışta `cloudflared` sürecini **siyah CMD penceresi açmadan**
otomatik başlatır (`core/tunnel_manager.py`, `CREATE_NO_WINDOW`). Adresi
`https://...trycloudflare.com` çıktısından yakalar; `.env` içindeki
`PUBLIC_TUNNEL_URL` satırını **kendi kendine günceller**. Manuel pencere veya
komut gerekmez.

İlk açılışta `.env`'deki değer boş olabilir; `run.py` başladıktan birkaç saniye
sonra otomatik dolar. İstersen başlangıç değeri olarak boş bırak:

```dotenv
PUBLIC_TUNNEL_URL=
CALL_TOKEN_TTL=900
```

3. `run.py`'yi başlat, Telegram'dan `/ara` gönder (veya "beni ara" yaz).
   Linke telefonundan dokun, **ARAMAYI CEVAPLA** de, **KONUŞ** ile konuş.
   Dashboard'da `Tunnel:` göstergesi aktif adresi gösterir.

Notlar:

- **Telefonun mikrofonu için HTTPS gerekir**; Cloudflare Tunnel bunu sağlar.
  Tünel hazır değilse link `127.0.0.1` olur ve telefondan açılmaz.
- Link **tek kullanımlıktır** ve `CALL_TOKEN_TTL` saniye (varsayılan 15 dk)
  geçerlidir. Süre dolarsa `/ara` ile yenisini al.
- Quick tunnel adresi her yeniden başlatmada **değişir**; `tunnel_manager`
  yeni adresi otomatik yakalayıp `.env`'e yazar. `run.py` kapanınca cloudflared
  süreci de temiz kapatılır, yetim süreç kalmaz.
- `cloudflared` süreci beklenmedik şekilde kapanırsa **5 saniye içinde** otomatik
  yeniden başlatılır.
- Kalıcı adres istersen Cloudflare hesabıyla ücretsiz *named tunnel*
  kullanabilirsin.
- Tunnel açıkken dashboard internete açılır. Linki kimseyle paylaşma; token
  tek kullanımlık olsa da dashboard'a erişimi kısıtlı tut.
- Ses sentezi başarısız olursa telefon sayfası tarayıcının
  `speechSynthesis` sesine otomatik düşer.
- **Ses:** Yerel **Piper `tr_TR-fahrettin-medium`** (CPU, 0 GPU). Model
  `data/piper/` altındadır; yoksa ilk kullanımda otomatik indirilir, sonra
  tamamen çevrimdışı çalışır. Model yolu `JARVIS_PIPER_MODEL` ile değiştirilebilir.
- **Hız:** `JARVIS_TTS_SPEED` (varsayılan `0.90` = normalin %90'ı; `1.0` normal,
  daha yavaş için 0.8, daha hızlı için 1.1). Değişiklikten sonra `run.py`
  yeniden başlatılmalıdır.
- **Tanıtım MP3’ü varsayılan olarak KAPALIDIR** (`JARVIS_INTRO_MP3=`).
  İstersen bir dosya yolu vererek arama açılışına kendi kaydını ekleyebilirsin;
  ardından dinamik Piper cümlesi gelir.
- Kaydedilen şarkılarda URL varsa `akilli_muzik_cal` arama yapmaz, **doğrudan
  videoyu** açar.

---

## 3. Model değiştirme (`GEMINI_MODEL`)

```dotenv
GEMINI_MODEL=gemini-3.5-flash-lite
```

- Değişiklik **JARVIS yeniden başlatıldığında** geçerli olur.
- Yazdığın ad **Google tarafından yayınlanmış ve anahtarının erişebildiği** bir
  model olmalı. Var olmayan bir ad (örn. henüz çıkmamış `gemini-3.6-...`)
  yazarsan çağrılar “model bulunamadı” hatası verir.
- Bu durumda sistem tüm yedek anahtarları boşuna denemez; hızlıca
  “GEMINI_MODEL kullanilamiyor” der.
- Görsel tıklama için seçtiğin modelin **görüntü (multimodal) desteği** olmalı.

### 3.1 Araç döngüsü sınırları

Çok adımlı işlemlerde (aç → ara → tıkla → yaz...) model art arda tool çağırır.
Eski 5 adımlık sınır “çok fazla art arda işlem gerekti” hatasına yol açıyordu.
Artık `.env` ile ayarlanır:

```dotenv
MAX_TOOL_STEPS=30
MAX_REPEAT_TOOL_CALLS=8
```

- `MAX_TOOL_STEPS`: bir komutta en fazla kaç Gemini/tool turu (varsayılan 20).
  Uzun görevler için 30-50 yapılabilir.
- `MAX_REPEAT_TOOL_CALLS`: aynı aracın **aynı parametrelerle** kaç kez
  çağrılabileceği (varsayılan 8). Meşru tekrarlar (kaydırma, tıklama) için
  gevşek tutulur.
- Değişiklik için `run.py` yeniden başlatılmalıdır. Sınıra ulaşılırsa işlem
  güvenlik için durur ve o ana kadar yapılanlar korunur.

---

### 3.2 Dil (TR/EN)

```dotenv
JARVIS_LANG=tr
```

- Telegram: `/dil tr` veya `/dil en`.
- Dashboard: üstteki **TR/EN** düğmesi.
- Asistan yanıtları seçilen dilde üretilir; araç çıktıları model tarafından
  çevrilir. TTS sesi yerel **Piper Fahrettin**'dir (Türkçe); İngilizce modda metin
  İngilizce olur, ses Türkçe aksanlı okuyabilir. Arayüz etiketleri şimdilik Türkçe
  kalır.

---

### 3.3 Gemini ücretsiz kota (15 istek/dakika)

Ücretsiz katmanda `gemini-3.5-flash-lite` için **dakikada 15 istek/anahtar**
sınırı vardır. Çok adımlı görevler bu sınırı kolayca aşabiliyordu. Artık:

```dotenv
GEMINI_KEY_INTERVAL=4.3
GEMINI_MAX_WAIT=8
```

- Her anahtar için istekler arasında **4.3 sn** hız sınırı uygulanır (≈15 RPM).
- Birden fazla anahtar varsa sırayla dağıtılır; biri 429 alırsa `retryDelay`
  kadar dinlendirilir ve diğer anahtar kullanılır.
- Tüm anahtarlar beklemedeyse en fazla `GEMINI_MAX_WAIT` kadar beklenir; sonra
  anlaşılır bir “kota” mesajı döner.
- HTML dosyaları Gemini’ye gönderilmeden önce script/style’den arındırılır ve
  60.000 karakterle sınırlanır.
- Pil raporu tek çağrıda sağlık yüzdesi/ kapasite özeti döndürür; modelin HTML’i
  tekrar tekrar PowerShell ile okumasına gerek kalmaz.

---

## 4. Görsel tıklama (`vision_click`)

Tesseract'a bağımlı olmadan ekrandaki ikon, oynat tuşu, renk alanı, video veya
metinsiz butonları bulup tıklayan modül: `tools/vision_click.py`.

- Ekranı **tüm monitörler dahil** yakalar (mss), bellek içinde JPEG'e çevirir.
- Süreç **DPI farkındalığı** (Per-Monitor V2) açılır; normalize kutudan fare
  koordinat uzayına matematiksel eşleme yapılır. %125/%150 ölçekte kayma olmaz.
- Gemini'dan `[ymin, xmin, ymax, xmax]` (0–1000) ister; markdown/```json/
  trailing comma/alternatif kutu formatlarını tolere eder.
- Fareyi **ışınlamaz**: hafif kavisli, ivmeli yol + kısa basış süresi.
- `found=false`, düşük güven veya geçersiz kutu → **tıklama yapmaz**.
- Mevcut çoklu anahtar failover'ını (`GEMINI_API_KEY_1/2/3`) kullanır.
- Ek bağımlılık yoktur (mss + Pillow + Win32 ctypes; hepsi zaten kurulu).

`vision_click` yalnızca görsel hedefler içindir; **metin** okumak için
`read_screen` / `click_text` daha hızlıdır.

---

## 4B. JARVIS v2/v3 — yeni modüller

Toplam **65 tool** (plugin'lerle artabilir). Tümü mevcut `TOOL_SCHEMA`, loglama ve
hata yakalama standartlarına uyar; hiçbir araç servisi çökertmez.

| Modül | Dosya / tool'lar | Ne yapar |
|---|---|---|
| Telefon araması | `core/phone_call.py`, `core/voice_engine.py`, `tools/phone_tool.py` (`beni_ara`), `/call/{token}`, `/ws/call/{token}`, `/ara` | Tek kullanımlık link, Piper Fahrettin sesi, telefon mikrofonu + WebSocket |
| Hafıza & müzik | `tools/memory_music.py`: `hafizaya_kaydet`, `hafizadan_getir`, `akilli_muzik_cal` | Kalıcı tercihler; sormadan favori müzik, URL doğrudan açılır |
| Portföy | `tools/portfolio_tracker.py`: `hisse_ekle`, `hisse_cikar`, `portfoy_durumu` | BIST (`.IS`) + global fiyat, günlük %, kâr/zarar (yfinance yok) |
| Sistem sağlığı | `tools/system_health.py`: `sistem_sagligi` | CPU/RAM, GPU sıcaklığı, Windows Update, son bildirimler |
| Hava durumu | `tools/weather_tool.py`: `hava_durumu` | Anlık, **yarın**, **7 gün**, **saatlik** (Open-Meteo) |
| Ekran analizi | `tools/screen_vision.py`: `ekran_analizi`, `ekran_dogrula` | Multimodal yorum + ajan doğrulaması |
| Telegram medya | `telegram_bot/bot.py`, `core/channel_flow.py` | Sesli mesaj transkripti + sesli yanıt, foto/PDF/Word analizi |
| Hatırlatıcı & brifing | `tools/reminders.py`, `core/scheduler.py` | Hatırlatma/briefing; **kapalıyken kaçanlar sonradan söylenmez** |
| Bilgi tabanı | `tools/knowledge_base.py` | Notlar + dosya indeksi, SQLite **FTS5** arama |
| Pano & sistem | `tools/clipboard_tool.py`, `tools/system_control.py` | Pano oku/yaz; parlaklık, gece modu, Wi-Fi/BT, çöp, pil, disk (kilit yok) |
| Plugin sistemi | `plugins/`, `tools/plugin_loader.py` | `plugins/*.py` ile yeni tool yükleme (örnek plugin dahil) |
| Çoklu dil | `core/i18n.py`, `/dil`, Dashboard dil düğmesi | Asistan yanıt dili TR/EN; araç çıktıları çevrilir |
| Arka plan gözcüsü | `core/proactive_watcher.py` | 5 dk hisse ±%5 → arama, 1 dk 85°C uyarı, Update/bildirim |
| HUD | `dashboard/static/index.html`, `call.html`, `app.py` | 3 panelli neon arayüz, TTS, mini mod, Komut Merkezi |

Veritabanı (`data/jarvis.db`) tabloları: `user_memory`, `music_preferences`,
`portfolio`, `reminders`, `briefings`, `notes`, `files_index` (+ FTS5),
`clipboard_history` — WAL + `timeout=30` (`core/db.py`).

---

## 4C. JARVIS v4 — hız ve üretkenlik modülleri

| Modül | Dosya / tool'lar | Ne yapar |
|---|---|---|
| Görünmez web okuyucu | `tools/web_fetch.py`: `web_fetch` | URL'yi arka planda indirir, HTML'i temiz **Markdown**'a çevirir; tarayıcı/ekran görüntüsü açmaz |
| Dosya düzenleyici | `tools/file_organizer.py`: `klasor_duzenle`, `pdf_birlestir`, `resim_donustur` | İndirilenler'i türlere göre toplar; PDF birleştirir; JPG/PNG/WEBP dönüştürme + sıkıştırma |
| Pencere yönetimi | `tools/window_manager.py`: `pencere_yonet` | Açık pencereleri listeler/odaklar; sola/sağa yaslar; küçültür/büyütür; hepsini küçültür |
| Ağ teşhisi | `tools/network_tools.py`: `ag_araci` | Yerel/genel IP, ping, indirme hızı (Mbps), site erişim kontrolü, ARP ile yerel cihazlar |
| Süreç yöneticisi | `tools/process_killer.py`: `surec_yonet` | RAM/CPU'ya göre süreç listesi; ada göre kapatma; yanıt vermeyen (hung) süreçleri temizleme — **onay ister** |
| Hızlı komutlar | `core/fast_path.py` (otomatik) | "sesi 20 yap", "hava nasıl", "chrome aç", "ekran görüntüsü al", "saat kaç" gibi komutları **Gemini'ye gitmeden** milisaniyeler içinde çalıştırır (kota tasarrufu) |
| Pano geçmişi | `core/clipboard_history.py`, `tools/clipboard_tool.py`: `pano_gecmisi`, `pano_gecmisini_ac` | Arka planda son 500 pano kaydını SQLite'a yazar; "az önce kopyaladığım linki aç" gibi istekleri karşılar |
| Canlı ilerleme | `core/gemini_brain.py` progress + `telegram_bot/bot.py` | Uzun görevlerde Telegram mesajını `edit_message_text` ile günceller ("⏳ Adım 2: ...") |

Notlar:
- `web_fetch`, `file_organizer` için `beautifulsoup4`; PDF birleştirme için `pypdf` gerekir
  (`requirements.txt`'e eklendi).
- `klasor_duzenle` ve `resim_donustur` **orijinal dosyaları silmez**; taşır veya yeni
  dosya üretir. Önce `dry_run=True` ile plan görülebilir.
- `surec_yonet` kritik sistem süreçlerini ve botun kendi süreç ağacını korur; ada göre
  eşleşme alt-dizgi değil, güvenli tam/ön-ek/kelime mantığıyla yapılır.
- Hızlı komutlar yalnızca Türkçe modda ve kısa/net kalıplarda devreye girer; diğer
  durumlarda normal Gemini akışı kullanılır.

---

## 4D. JARVIS v5 — otomasyon ve entegrasyon modülleri

| Modül | Dosya / tool'lar | Ne yapar |
|---|---|---|
| Klavye/fare | `tools/keyboard_tool.py`: `klavye_fare` | Yazma, tuş/kısayol, kaydırma, tıklama, sürükleme |
| Rutinler | `tools/routines.py`: `rutin` | Kullanıcı tanımlı çalışma/oyun/gece modları (SQLite, JSON adımlar) |
| Günlük bilgi | `tools/daily_info.py`: `kur`, `haberler`, `birim_cevir` | Döviz/kripto/altın, RSS haber başlıkları, birim çevirme |
| Zamanlayıcı | `tools/timer_tool.py`: `zamanlayici` | Geri sayım, pomodoro, kronometre |
| winget | `tools/winget_tool.py`: `winget_yonet` | Liste/güncelleme; kur & yükselt **onay ister** |
| Bölge okuma | `tools/region_ocr.py`: `bolge_oku` | Ekranın bir bölgesini/pencereyi OCR veya Gemini ile analiz eder |
| Pano dönüştürme | `tools/clipboard_transform.py`: `pano_donustur` | Büyük/küçük, ters, çeviri, link/e-posta/numara ayıklama |
| Dosya hijyeni | `tools/file_hygiene.py`: `dosya_hijyeni` | Büyük/yinelenen dosya, temp temizliği (onaylı), disk analizi |
| Gerçek tarayıcı | `core/browser_session.py`, `tools/browser_tool.py`: `tarayici` | Playwright + Chrome ile DOM tabanlı gezinme, tıklama, form, sekme |
| UI Automation | `tools/uia_tool.py`: `arayuz` | Native uygulamalarda kontrol adıyla tıklama/yazma/menü |
| Belge zekâsı | `tools/knowledge_base.py`: `belge_ozetle` | PDF/Word/Excel/PPT okuma + indeksleme + özet |
| Tetikleyiciler | `tools/triggers_tool.py`: `tetikleyici` | Klasör, süreç (RAM), pil ve ağ olaylarında Telegram bildirimi |
| Video özeti | `tools/video_tool.py`: `video_ozetle` | YouTube transkriptini çekip zaman damgalı özet/soru cevabı |

Notlar:
- Yeni bağımlılıklar: `playwright`, `pywinauto`, `openpyxl`, `python-pptx`,
  `youtube-transcript-api` (`requirements.txt`).
- Playwright **kurulu Chrome'u** kullanır (`channel="chrome"`); Chrome yoksa
  `playwright install chromium` gerekir. Oturum `data/browser_profile` altında kalıcıdır.
- Rutinler **tamamen kullanıcı tanımlıdır**; hazır sabit mod yoktur. Örnek:
  `rutin(islem="ekle", ad="ise basla", adimlar=[...])`.
- `temp` temizliği ve winget kur/yükselt onay ister; `buyuk`/`yinelenen`/`disk` salt okur.
- Tetikleyiciler ilk kontrolde sessizce başlangıç durumunu kaydeder; sonraki
  değişimlerde bildirir (spam koruması).

---

## 4E. JARVIS v5.3 — yerel Piper sesi ve yeni arayüz

### Ses (`core/voice_engine.py`)
- Tek motor: yerel **Piper `tr_TR-fahrettin-medium`** (Türkçe, CPU, **0 GPU**).
  Model ~60 MB; `data/piper/` altına ilk kullanımda otomatik indirilir, sonra
  tamamen çevrimdışı çalışır.
- Model yükleme ~0.5 sn; cümle sentezi CPU'da ~0.1-0.3 sn (uzun metin parçalanır).
- Çıktı 22.05 kHz MP3 (lameenc). Telefon araması, Telegram sesli yanıt ve panelin
  "sesli okuma" özelliği aynı sesi kullanır.
- Konuşma hızı `JARVIS_TTS_SPEED` (varsayılan `0.90` = %10 daha yavaş).
- Ses artık yalnızca yerel Piper Fahrettin'dir; eski ses sistemleri ve referans
  dosyaları kaldırıldı. Ses durumu panelde **Komut Merkezi → Sistem → Ses**
  satırında "Fahrettin hazır" olarak görünür.
- Model yolu `JARVIS_PIPER_MODEL` ile değiştirilebilir (başka bir Piper `.onnx` +
  `.onnx.json` çifti kullanılabilir).

Yeni `.env` ayarları:

```dotenv
JARVIS_TTS_SPEED=0.90
JARVIS_PIPER_MODEL=data/piper/tr_TR-fahrettin-medium.onnx
JARVIS_INTRO_MP3=
```

### Arayüz (Glassmorphism)
- Koyu gece mavisi + kozmik mor zemin üzerinde yumuşak pastel aurora geçişleri.
- Buzlu cam (glassmorphism) kartlar/butonlar; kenarlarda ince ışık kırılması
  (gradyan kenar) ve köşe parıltısı. Köşe yuvarlatma ölçülü (kart 14px, buton 10px).
- Sadeleştirilmiş düzen: sohbet merkezde; solda hızlı başlat + hafıza; sağda
  sistem + portföy. Hatırlatıcı, bilgi tabanı, sistem kontrolü, hava ve eklentiler
  **Komut Merkezi**'nde; uygulama/kanal/loglar katlanmış **Gelişmiş** bölümünde.
- Tüm mevcut işlevler ve API bağlantıları korunur: `dashboard/static/index.html`
  ve telefon araması `dashboard/static/call.html`.
- Statik dosyalar her istekte diskten okunur; yeni arayüz `run.py` yeniden
  başlatılmadan da görünür. Ses dönüşümü için `run.py`'yi yeniden başlatın.

---

## 5. Yapılmaması gerekenler (kurallar)

**Gizlilik / güvenlik**

1. **`.env` dosyasını GitHub'a veya kimseye göndermeyin.** İçinde Telegram
   token'ı ve Gemini anahtarları vardır.
2. Anahtarları **koda, README'ye, ekran görüntüsüne** yazmayın.
3. Telegram token'ı sızarsa **hemen** BotFather `/revoke`; Gemini anahtarı
   sızarsa AI Studio'dan **silip yenisini** oluşturun.
4. `ALLOWED_TELEGRAM_USER_ID=0` bırakmayın; bot kimseye cevap vermez.
   Başkasının ID'sini yazmayın (bilgisayarınızı yönetebilir).
5. `DASHBOARD_HOST`'u `0.0.0.0` yapmayın, portu dışarı açmayın. Dashboard
   kimlik doğrulaması olmadan yalnızca bu bilgisayarda çalışmak üzere
   tasarlandı.
6. Ekran görüntüleri ve `data/` kişisel veri içerebilir; paylaşmadan temizleyin.

**Çalıştırma**

7. **Aynı token ile iki JARVIS çalıştırmayın.** İkinci örnek `Conflict` alır ve
   sessizce çekilir. Tek `run.py` yeterlidir.
8. `run.py` çalışırken `data/` altındaki dosyaları elle düzenlemeyin/silmeyin.
9. Projeyi **yönetici olarak çalıştırmayın**; gerek yoktur, riski artırır.
10. JARVIS açıkken bilgisayarı kilitlemeyin ve aynı anda fare/klavye otomasyonu
    başlatmayın; otomasyon yanlış yere tıklayabilir.
11. Pencereyi kapatmak botu durdurmaz; `/kapat` veya dashboard “Durdur” kullanın.

**Kurulum / sistem**

12. **Python 3.13/3.14 ile zorlamayın.** Hata alırsanız 3.11/3.12 kurup
    `scripts\kurulum.ps1`'i tekrar çalıştırın.
13. **Linux/macOS'ta** çalıştırmayı denemeyin; Windows'a özeldir.
14. `.env` dosyasını `.env.txt` olarak kaydetmeyin, adını değiştirmeyin.
15. Proje klasörünü OneDrive/Drive gibi **senkronize klasöre koymayın**; dosya
    kilitleri, eski sürümlerin geri gelmesi ve log tekrarları sorun çıkarır.
16. `GEMINI_MODEL` alanına doğrulanmamış/uydurma model adı yazmayın.
17. `Tesseract` **v3 veya daha eskisini** kullanmayın; OCR sessizce bozulur.
18. `data/` klasörünü elle oluşturmak zorunda değilsiniz; uygulama oluşturur.
    Silerseniz öğrenilen uygulamalar/kanallar/geçmiş sıfırlanır (anahtarlar
    `.env`'de olduğu için silinmez).

---

## 6. Sorun giderme

| Belirti | Neden / Çözüm |
|---|---|
| `TELEGRAM_BOT_TOKEN eksik/gecersiz` | `.env` doldurulmamış veya dosya adı `.env.txt`. Düzelt, yeniden başlat. |
| Bot cevap vermiyor | `ALLOWED_TELEGRAM_USER_ID` yanlış ya da `run.py` çalışmıyor. `/ping` dene. |
| `Conflict` / iki bot | Aynı token'la ikinci örnek çalışıyor. Diğerini kapat; tek `run.py`. |
| `Gemini API anahtarlari gecersiz` | Anahtar silinmiş/yanlış kopyalanmış. AI Studio'dan yenisini al. |
| `Gemini su an yogun (kota/limit)` | Ücretsiz kota doldu. Bekle veya `GEMINI_API_KEY_2`…`_5` ekle. |
| `GEMINI_MODEL kullanilamiyor` | Model adı yanlış/erişilemiyor. Geçerli model yaz, yeniden başlat. |
| `Tesseract ... bulunamadi` | Tesseract yok/eski. v4+ kur, yeniden başlat. |
| `vision_click` yanlış yere tıklıyor | Hedefi daha net tarif et; görüntü ölçeğini kontrol et. `dry_run` ile önce koordinatı doğrula. |
| `vision_click` “koordinat ayiklanamadi” | Model görsel yanıtı bozuk döndü. Tekrar dene; hedefi somutlaştır. |
| Ses ayarlanmıyor | `pycaw`/`comtypes` kurulu olmalı; çıkış cihazı seçili olmalı. |
| Mikrofon çalışmıyor | Windows ayarlarından JARVIS/Python'a mikrofon izni ver. |
| Dashboard açılmıyor | Port 8000 dolu. `.env`'de `DASHBOARD_PORT=8001` yap. |
| `pycache` yok, eksik mi? | Hayır. Python otomatik oluşturur. |
| Türkçe karakter bozuk | Dosyaları UTF-8 kaydet; `chcp 65001` dene. |
| `Script cannot be loaded` | `-ExecutionPolicy Bypass` ekle veya `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`. |
| İlk çalıştırma yavaş | OCR dil dosyası indiriliyor olabilir; sonraki çağrılar hızlanır. |
| TTS sesi gelmiyor | `piper-tts` kurulu mu ve `data/piper/` modeli var mı? `JARVIS_TTS_SPEED`/`JARVIS_PIPER_MODEL` ayarlarını kontrol et; telefon sayfası tarayıcı sesine düşer. |
| Arama linki telefonda açılmıyor | `cloudflared` kurulu mu? `run.py` başladıktan birkaç saniye sonra Dashboard’daki `Tunnel:` göstergesi yeşil olmalı. Değilse `data/jarvis.log` içinde `jarvis.tunnel` satırlarına bak. |
| "Bağlantı geçersiz/kullanılmış" | Token tek kullanımlık ve süreli. Telegram'dan `/ara` ile yenisini al. |
| Portföy fiyatı gelmiyor | Sembolü kontrol et; BIST için `THYAO` yeterli (`.IS` otomatik). İnternet gerekli. |
| CPU sıcaklığı okunamıyor | Bazı anakartlarda WMI termal sensörü yoktur; GPU sıcaklığı `nvidia-smi` ile gelir. |
| HUD panelleri boş | `run.py` çalışıyor mu? `/api/system`, `/api/portfolio`, `/api/memory` yanıt veriyor mu? |
| Windows Update kontrolü yavaş | İlk sorgu 10-30 sn sürebilir; sonrası 30 dk önbelleklenir. |

Loglar: `data/jarvis.log`, `data/jarvis.db`, `data/app_crash.log`.

---

## 7. Sıfırlama, yedekleme ve güncelleme

- **Ayarları sıfırlama:** `.env`'i `.env.example`'dan yeniden kopyala.
- **Öğrenilenleri sıfırlama:** JARVIS'i durdur, `data` klasörünü sil, yeniden
  başlat.
- **Güncelleme:** `git pull` → bağımlılıklar değiştiyse
  `.\.venv\Scripts\python.exe -m pip install -r requirements.txt` → yeniden
  başlat.
- **Yedek:** `.env` ve (istersen) `data/`. `.env`'i asla paylaşma.

---

## 8. Proje yapısı

```
Jarvis/
├─ run.py                  # Arka plan servisi (Telegram botu + dashboard)
├─ app.py                  # Masaüstü uygulaması (pywebview)
├─ config.py               # .env okuyan tek merkez
├─ core/
│  ├─ gemini_brain.py      # Gemini + tool döngüsü + anahtar failover
│  ├─ channel_flow.py      # Telegram/panel ortak konuşma akışı
│  ├─ session_state.py     # Kısa süreli hafıza + bekleyen onay/seçim
│  ├─ pending_flow.py      # Onay/seçim yardımcıları
│  ├─ logger.py            # Konsol + SQLite + dönen dosya log
│  ├─ db.py                # Ortak SQLite (WAL): hafıza/müzik/portföy tabloları
│  ├─ voice_engine.py      # Piper Fahrettin TTS (yerel, CPU, MP3)
│  ├─ phone_call.py        # Tek kullanımlık arama tokeni + Telegram linki
│  ├─ tunnel_manager.py    # cloudflared otomatik başlatma + URL yakalama
│  ├─ scheduler.py         # Hatırlatıcı + günlük brifing döngüsü
│  ├─ i18n.py              # TR/EN asistan dili
│  ├─ proactive_watcher.py # Gözcü: hisse/sıcaklık/update/bildirim
│  ├─ clipboard_history.py # Pano geçmişi dinleyicisi (SQLite)
│  ├─ fast_path.py         # Hızlı komut eşleştirme (Gemini'siz)
│  ├─ browser_session.py   # Kalıcı Playwright/Chrome oturumu
│  └─ status.py            # Paylaşılan durum
├─ tools/                  # 65 yetenek (her biri TOOL_SCHEMA + fonksiyon)
│  ├─ vision_click.py      # Gemini multimodal + DPI kalibreli görsel tıklama
│  ├─ screen_vision.py     # OCR + ekran analizi + ekran_dogrula (ReAct)
│  ├─ memory_music.py      # Kalıcı hafıza + akıllı müzik (URL doğrudan açılır)
│  ├─ portfolio_tracker.py # BIST/global hisse takibi (yfinance yok)
│  ├─ system_health.py     # Sıcaklık/RAM/Update/bildirimler
│  ├─ system_control.py    # Parlaklık/gece modu/Wi-Fi/BT/çöp/pil/disk
│  ├─ clipboard_tool.py    # Pano oku/yaz
│  ├─ reminders.py         # Hatırlatıcı + brifing araçları
│  ├─ knowledge_base.py    # Notlar + dosya indeksi (FTS5)
│  ├─ weather_tool.py      # Open-Meteo anlık/yarın/7 gün/saatlik
│  ├─ plugin_loader.py     # plugins/*.py yükleyici
│  ├─ phone_tool.py        # beni_ara: güvenilir arama linki
│  ├─ web_fetch.py         # Arka plan HTML -> Markdown okuyucu
│  ├─ file_organizer.py    # Klasör düzenle / PDF birleştir / resim dönüştür
│  ├─ window_manager.py    # Pencere & çoklu monitör yönetimi
│  ├─ network_tools.py     # IP / ping / hız / site / yerel cihazlar
│  ├─ process_killer.py    # Süreç listele/kapat (onaylı)
│  ├─ keyboard_tool.py     # Yazma/kısayol/kaydırma/sürükleme
│  ├─ routines.py          # Kullanıcı tanımlı rutinler (SQLite)
│  ├─ daily_info.py        # kur / haberler / birim_cevir
│  ├─ timer_tool.py        # geri sayım / pomodoro / kronometre
│  ├─ winget_tool.py       # winget liste/kur/güncelle (onaylı)
│  ├─ region_ocr.py        # Ekran bölgesi OCR + analiz
│  ├─ clipboard_transform.py # Pano dönüştürme (çeviri dahil)
│  ├─ file_hygiene.py      # Büyük/yinelenen dosya, temp, disk
│  ├─ browser_tool.py      # Playwright DOM tabanlı tarayıcı
│  ├─ uia_tool.py          # UI Automation (pywinauto)
│  ├─ triggers_tool.py     # Klasör/süreç/pil/ağ tetikleyicileri
│  └─ video_tool.py        # YouTube transkript + timestamplı özet
├─ plugins/                # Kullanıcı plugin'leri (örnek dahil)
├─ telegram_bot/           # Bot handler'ları + medya + /ara + /dil
├─ dashboard/              # FastAPI + Glassmorphism HUD + mobil arama + Komut Merkezi
│  └─ static/              # index.html (Glassmorphism), call.html (telefon)
├─ scripts/                # Kurulum, kısayol, otomatik başlangıç
├─ data/                   # Çalışma verisi (git'e girmez, otomatik oluşur)
├─ assets/                 # Simge
├─ requirements.txt
├─ .env.example
├─ README.md
└─ ABILITIES.md            # Yapabildiklerinin listesi
```

Yeni yetenek: `tools/` altına `TOOL_SCHEMA` + fonksiyon (dict döndürmeli) yaz,
`tools/__init__.py` içindeki `_REGISTRY` listesine ekle. Onay için
`requires_confirmation`, seçim için `ambiguous` alanlarını döndür.

---

## 9. Güvenlik özeti

- Anahtarlar yalnızca `.env`'de; `.env` ve `data/` git'e girmez.
- Dashboard yalnızca `127.0.0.1` dinler; dışarıya açmayın.
- Telegram'da yalnızca senin ID'n komut verebilir.
- Tehlikeli terminal komutları onay ister.
- Tool'lar senin kullanıcı yetkilerinle çalışır; yönetici izni istemez.
- Fare/klavye otomasyonu senin oturumunda çalışır: çalışırken bilgisayarı
  başkasına bırakma.
