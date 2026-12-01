# JARVIS — Yetenekler

Bu dosya JARVIS'in neler yapabildiğini kategoriler halinde listeler.
Kurulum adımları ve kurallar için [README.md](README.md) dosyasına bak.

JARVIS komutları **doğal dille** anlar; kalıp ezberlemen gerekmez. Aşağıdaki
örnekler birer kalıptır, birebir aynı cümleyi yazmak zorunda değilsin.

---

## 1. Uygulama ve oyun açma

- Bilgisayarda kurulu uygulama/oyunları ismen açar.
- İsmin bir kısmını veya küçük yazım hatalarını tolere eder.
- Bilmediği bir uygulamayı `.exe` yolu vererek **kalıcı olarak öğrenir**.
- Masaüstü ve Başlat Menüsü kısayollarını tarayarak uygulama indeksi oluşturur
  ve yeni kurulan programlar için indeksi yeniler.
- Birden fazla eşleşme varsa tahmin etmez, **butonlarla sorar**.

Örnek kalıplar:
- “Notepad aç”
- “Hesap makinesini başlat”
- “Şu yoldaki programı aç: C:\...\program.exe” (yol verilirse öğrenir)

---

## 2. Dosya yönetimi

- Masaüstü, Belgeler, İndirilenler ve Resimler klasörlerinde dosya adına göre
  arama yapar (Türkçe/İngilizce klasör adlarını tanır).
- Tek sonuç bulursa dosyayı Telegram'a/panelden gönderir; çok sonuç varsa
  hangisini istediğini sorar.
- Word (`.docx`) belgesi oluşturur: başlık + paragraflar.

Örnek kalıplar:
- “Masaüstünde fatura ara”
- “İndirilenlerde pdf bul”
- “X konusunda kısa bir belge oluştur”

Sınırlar:
- Sistem klasörlerine kendi başına girmez; yalnızca kullanıcı klasörlerini
  tarar (istenirse belirli bir klasör verilebilir).
- Silme/taşıma işlemi yapmaz.

---

## 3. Web ve arama

- API anahtarı gerektirmeyen internet araması yapar ve sonuçları özetler.
- Bilinen arama sitelerinde (arama motorları, video platformları) arama
  sonuçlarını doğrudan açar.
- Diğer sitelerde arama kutusunu bulup arama metnini yazar.
- Kayıtlı bir kanalın (RSS üzerinden) en son içeriğini açar; yeni kanal
  kaydedebilir.

Örnek kalıplar:
- “X hakkında internette ara”
- “YouTube'da Y ara”
- “Google'da hava durumunu ara”
- “Şu kanalın son videosunu aç”

Sınırlar:
- Giriş/2FA/captcha gerektiren sayfalarda otomatik oturum açmaz.
- Sonuçların doğruluğu kaynağa bağlıdır; kritik bilgileri teyit et.

---

## 4. Mesajlaşma (WhatsApp Web)

- WhatsApp Web'i açar, kişiyi arama kutusunda arar ve **ismi eşleşen doğru
  sohbete** tıklar; en üstteki sohbete körü körüne tıklamaz.
- Eşleşme belirsizse tıklamaz, alternatifleri söyler.
- Mesajı Türkçe karakterler bozulmadan gönderir.

Örnek kalıp:
- “WhatsApp'ta <kişi> kişisine <mesaj> yaz”

Sınırlar:
- İlk kullanımda WhatsApp Web'e bir kez **QR ile giriş** yapılmış olmalıdır.
- Otomasyon sırasında bilgisayarı kullanma; yanlış yere tıklama riski vardır.
- Toplu/grup mesajı gönderme ve medya ekleme yoktur.

---

## 5. Ekran okuma (OCR) ve görsel tıklama

**Metin (OCR):**
- Ekran görüntüsü alır ve üzerindeki yazıları metne çevirir.
- Yazının ekrandaki konumunu (koordinatını) bulur.
- Bulunan yazıya/butona fareyle tek veya çift tıklar.
- OCR çalışmadığında, verilen koordinata doğrudan tıklayabilir.
- Ekran dışı koordinatı reddeder; bulunamayan hedefe tıklamaz.

**Görsel nesne (vision_click):**
- Tesseract'a bağımlı değildir; Gemini multimodal ile “insan gibi bakar”.
- İkon, oynat tuşu, renk alanı, video, resim veya metinsiz butonu bulur.
- DPI ölçeğini ( %125/%150 ) otomatik kalibre eder; çoklu monitörde de çalışır.
- Fareyi ışınlamaz; hafif kavisli, ivmeli bir hareketle hedefin merkezine
  gider ve tıklar.
- Emin değilse (`found=false` veya düşük güven) **tıklamaz**.

Örnek kalıplar:
- “Ekranda ne yazıyor?”
- “'Gönder' yazısına tıkla”
- “Kırmızı oynat düğmesine tıkla”
- “Sağ üstteki kapatma ikonuna tıkla”
- “Mavi abone ol butonuna tıkla”
- “Şu noktaya tıkla: 800, 400”

Sınırlar:
- OCR için **Tesseract v4+** gerekir (bkz. README 2.10).
- Görsel tıklama için seçili Gemini modelinin görüntü desteği olmalı.
- Çok küçük/çok düşük kontrastlı öğelerde doğruluk düşebilir; hedefi net tarif et.
- Otomasyon sırasında fareyi kullanma.

---

## 6. Medya ve ses

- Oynat/duraklat, sonraki/önceki parça, sessize al (uygulamadan bağımsız).
- Sistem ses seviyesini 0–100 arasında ayarlar.
- Sessize alınmışsa sesi açar ve **gerçek seviyeyi doğrular**; tutmazsa hata
  bildirir (yanlış “ayarlandı” demez).

Örnek kalıplar:
- “Müziği duraklat”
- “Sonraki şarkı”
- “Sesi 30 yap”
- “Sesi kapat”

Sınırlar:
- Yönetici izni gerekmez.
- Windows ana ses cihazını kontrol eder; uygulama bazlı karıştırıcıyı değil.

---

## 7. Sistem ve belge

- Terminal komutu çalıştırır ve çıktısını döner.
- Tehlikeli görünen komutları (silme, format, kapatma vb.) **onay almadan**
  çalıştırmaz.
- Ekran görüntüsü dosyası üretir.
- Word belgesi oluşturur.

Örnek kalıplar:
- “Saat kaç?”
- “C diskinde ne kadar yer var?”
- “Bu klasördeki dosyaları listele”

Sınırlar:
- Komut çıktısı uzun olursa kısaltılır.
- Uzun süren komutlar zaman aşımına uğrayabilir.
- Ses/medya işleri için terminal komutu kullanılmaz; ilgili yetenekler tercih
  edilir.

---

## 8. Hafıza, onay ve dayanıklılık

- Son mesajları kısa süreli hatırlar (kanal başına ayrı: Telegram / panel).
- Onay ve seçimler butonlarla sunulur; süresi dolan istekler geçersiz olur.
- Birden fazla Gemini anahtarı tanımlıysa (`GEMINI_API_KEY_1/_2/_3`), biri
  limitlenince otomatik diğerine geçer ve **sohbet bağlamını kaybetmez**.
- Bir araç hata verse bile servis çökmez; hata mesajı döner.
- Uzun çok adımlı görevlerde tur sınırı `.env` ile ayarlanır
  (`MAX_TOOL_STEPS`, varsayılan 20; `MAX_REPEAT_TOOL_CALLS`, varsayılan 8).
- Arka plan servisi beklenmedik şekilde kapanırsa kendini yeniden başlatır.

Örnek kalıplar:
- “Sesi 20 yap” (limit hatası olsa bile bağlam korunur)
- “Evet” / “Hayır” (onay butonlarına yazıyla da cevap verilebilir)

---

## 9. Masaüstü paneli ve dashboard

- Yerel panelde sohbet, mikrofonla komut, onay butonları, dosya bağlantıları.
- Canlı log, onay geçmişi, durum göstergeleri.
- Uygulama ve kanal listesini yönetme.
- Tek tuşla düzgün kapatma.

Sınırlar:
- Panel yalnızca bu bilgisayardan (`127.0.0.1`) erişilebilir.
- Uzaktan erişim için tasarlanmamıştır; dışarıya açılmamalıdır.

---

## 10. JARVIS v2.0 yetenekleri

### Telefon araması
- Telegram `/ara` veya doğal dilde “beni ara” → **tek kullanımlık** arama linki.
- Telefon tarayıcısında neon “JARVIS CALL” ekranı: **ARAMAYI CEVAPLA**, **KONUŞ**, **KAPAT**.
- Mikrofonla Türkçe konuşma (tarayıcı konuşma tanıma) veya ses kaydı gönderimi;
  yanıt yerel **Piper `tr_TR-fahrettin-medium`** sesiyle çalar (CPU, 0 GPU;
  model ~60 MB). Konuşma hızı `JARVIS_TTS_SPEED` (varsayılan `0.90`).
  Tanıtım MP3’ü varsayılan olarak **kapalıdır**;
  `.env` içindeki `JARVIS_INTRO_MP3=` ile isterseniz açılabilir.
- “Beni ara / beni arar mısın / telefonla ara” gibi farklı ifadeler `beni_ara`
  aracıyla güvenilir şekilde linke dönüşür.
- Link varsayılan 15 dakika geçerlidir ve ilk bağlantıda tüketilir.
- Telefonun erişebilmesi için ücretsiz Cloudflare Tunnel gerekir; `run.py`
  `cloudflared` sürecini **pencere açmadan** otomatik başlatır, adresi yakalar
  ve `.env`'e yazar. Kapanırsa 5 saniye içinde kendini yeniden başlatır.

### Kalıcı hafıza ve akıllı müzik
- `hafizaya_kaydet` / `hafizadan_getir`: şehir, varsayılan platform, favori şarkılar,
  alışkanlıklar kalıcı olarak saklanır.
- `akilli_muzik_cal`: “müzik aç / rastgele / sevdiğim şarkılardan” dediğinde sormaz;
  kayıtlı favorileri ve platformu kullanır.
- Şarkı kaydederken video URL’si (`youtu.be/...`, `youtube.com/watch...`,
  Spotify) verilirse **doğrudan o bağlantı açılır**; URL arama kutusuna yazılmaz.

### Portföy takibi
- `hisse_ekle`, `hisse_cikar`, `portfoy_durumu`.
- BIST (`THYAO` → `.IS` otomatik) ve global semboller; günlük değişim yüzdesi,
  maliyete göre kâr/zarar. Ücretsiz Yahoo JSON kullanılır; `yfinance`/pandas yok.

### Sistem sağlığı ve hava durumu
- `sistem_sagligi`: CPU/RAM kullanımı, GPU sıcaklığı/kullanımı, bekleyen Windows
  Update, son Windows bildirimleri. Özet veya detaylı rapor.
- `hava_durumu`: Open-Meteo ile kayıtlı/verilen şehrin anlık durumu, hissedilen
  sıcaklık, nem ve rüzgar.

### Arka plan gözcüsü
- 5 dakikada bir portföyü izler; ±%5 üzeri harekette otomatik arama linki gönderir.
- 1 dakikada bir CPU/GPU sıcaklığını izler; 85°C üzerinde uyarır.
- Bekleyen kritik Windows Update ve önemli bildirimleri özetler.
- Aynı uyarıyı kısa sürede tekrarlamaz (spam koruması).

### Ekran analizi (tıklamasız)
- “Ekranda ne var?”, “Bu hata ne diyor?”, “Ekrandaki grafiği yorumla” gibi
  isteklerde ekran görüntüsünü Gemini multimodal’a gönderir, detaylı Türkçe
  analiz döner; **fareye dokunmaz**. Tesseract gerekmez.

### Holografik HUD
- Üç panel: solda hızlı komutlar + hafıza; ortada sohbet (kod bloğu desteği,
  isteğe bağlı **TTS**); sağda CPU/RAM/sıcaklık ve portföy kartları.
- Mini HUD modu ve mobil uyumlu yerleşim.
- “Telefonuma Arama Linki Gönder” hızlı komutu.

---

## 10B. JARVIS v3 yetenekleri

### Telegram medya
- Sesli mesaj/ses dosyası gönder → transkript + yanıt + JARVIS sesli yanıt.
- Fotoğraf gönder → Gemini multimodal analiz (caption soru olarak kullanılır).
- PDF / Word / metin belgesi gönder → özet/analiz. (PDF doğrudan Gemini’ye gider.)

### Hatırlatıcı ve sabah brifingi
- “30 dakika sonra hatırlat”, “yarın 08:30’da …” → kalıcı hatırlatma.
- Günlük brifing (hava + portföy + hatırlatmalar) saatini ayarlar.
- **Önemli:** Hatırlatma/brifing saati PC veya JARVIS kapalıyken geçerse
  sonradan söylenmez; yalnızca JARVIS çalışırken vadesi gelenler bildirilir.

### Yerel bilgi tabanı
- Not ekleme, not silme, notlarda ve indekslenmiş dosyalarda **tam metin arama**.
- Masaüstü/Belgeler/İndirilenler’deki metin ve Word dosyalarını indeksleme.
- FTS5 yoksa otomatik LIKE aramasına düşer.

### Pano ve sistem kontrolleri
- Panoyu oku / panoya yaz; “panodakini özetle” gibi akışlar.
- Parlaklık, gece modu, Wi-Fi, Bluetooth, geri dönüşüm kutusu, pil raporu,
  disk kullanımı. **Ekran kilitleme yoktur.**
- Wi-Fi/Bluetooth bazı sistemlerde yönetici izni isteyebilir; anlaşılır hata döner.

### Ajan modu (planla → yap → doğrula)
- GUI görevlerinde her aksiyondan sonra `ekran_dogrula` ile ekran kontrol edilir.
- Başarısızsa model farklı yol dener; aynı hata tekrarlanmaz.
- Çok adımlı işlemler için tur sınırı `.env` ile ayarlanır.

### Plugin sistemi
- `plugins/` klasörüne `.py` ekleyerek yeni tool kazanılır (`TOOL_SCHEMAS`).
- Örnek: `plugins/ornek_plugin.py` (`tersten_yaz`). Güvenilmeyen plugin çalıştırmayın.

### Çoklu dil
- `/dil tr` / `/dil en` veya Dashboard’daki TR/EN düğmesi.
- Asistan yanıt dili değişir; araç çıktıları model tarafından çevrilir.
- Arayüz etiketleri şimdilik Türkçe kalır (kademeli genişletme).

---

## 10C. JARVIS v4 yetenekleri (hız & üretkenlik)

### Görünmez web okuyucu (`web_fetch`)
- Bir URL'yi tarayıcı açmadan, ekran görüntüsü almadan arka planda okur.
- HTML'i temiz **Markdown**'a çevirir (başlık, paragraf, liste, link, kod bloğu).
- Makale özetleme, dokümantasyon okuma, fiyat/ürün kontrolü için idealdir; ekran
  görüntüsü kotası harcamaz.

### Dosya düzenleyici (`file_organizer`)
- `klasor_duzenle`: İndirilenler'i (veya verilen klasörü) Resimler, Belgeler,
  Arşivler, Kurulumlar, Ses, Video, Kod, Diğer alt klasörlerine taşır. **Dosya
  silmez**; önce `dry_run=True` ile plan görülebilir.
- `pdf_birlestir`: Birden fazla PDF'i tek dosyada birleştirir; orijinaller korunur.
- `resim_donustur`: JPG/PNG/WEBP dönüştürme, kalite ve `max_kb` ile sıkıştırma;
  orijinaller korunur, sonuçlar `donusturulen_<format>` klasörüne yazılır.

### Pencere yönetimi (`pencere_yonet`)
- Açık pencereleri listeler ve "şu an hangi pencere odaklanmış" sorusunu yanıtlar.
- "Chrome'u sol ekrana, VS Code'u sağ ekrana yasla" gibi komutlarla yarım/çeyrek
  ekran yerleşimi; taşıma, boyutlandırma, odaklama, küçültme, büyütme.
- "Arka plandaki tüm pencereleri küçült" desteklenir (aktif pencere korunur).

### Ağ ve bağlantı teşhisi (`ag_araci`)
- Yerel IP, genel (public) IP, hostname ve varsayılan ağ geçidi.
- Ping: kayıp yüzdesi ve min/ortalama/maks gecikme.
- İndirme hızı testi (Mbps).
- Site/sunucu erişim kontrolü ve yanıt süresi.
- ARP tablosundan yerel ağdaki cihazlar (IP/MAC).

### Gelişmiş süreç yöneticisi (`surec_yonet`)
- RAM/CPU'ya göre süreç listesi, ada göre filtreleme.
- "Chrome süreçlerini kapat", "donmuş oyunu zorla kapat" gibi komutlar.
- Kapatma **onay ister**; kritik sistem süreçleri ve botun kendi süreç ağacı
  korunur. İsim eşleşmesi güvenli (tam/ön-ek/kelime) yapılır.

### Hızlı komutlar (fast-path)
- "Sesi 20 yap", "sesi kapat", "müziği duraklat", "sonraki şarkı", "hava nasıl",
  "sistem durumu", "portföy durumum", "ekran görüntüsü al", "ekranı analiz et",
  "chrome aç", "saat kaç" gibi komutlar Gemini'ye istek atmadan (Türkçe modda)
  yerel olarak çalışır. Yanıt ~0.1 sn; ücretsiz kota korunur.

### Görsel pano geçmişi (time-machine)
- Arka planda son 500 pano kaydı SQLite'a yazılır (url / numara / e-posta / metin).
- "Az önce kopyaladığım linki aç", "bugün kopyaladığım numaraları listele" gibi
  istekler `pano_gecmisi` ve `pano_gecmisini_ac` ile karşılanır.

### Canlı ilerleme bildirimi (progress streamer)
- Uzun/çok adımlı görevlerde Telegram mesajı canlı güncellenir:
  "⏳ Adım 2: Sayfa okunuyor...".
- İş 2 saniyeden kısa sürerse ekstra mesaj gönderilmez; sonunda ilerleme mesajı
  silinir (sohbet temiz kalır).

---

## 10D. JARVIS v5 yetenekleri (otomasyon & entegrasyon)

### Klavye/fare (`klavye_fare`)
- `chrome'a "yapay zeka" yaz` · `Ctrl+Shift+T bas` · `aşağı kaydır` · `Enter bas`
- Koordinata tıkla, çift/sağ tıkla, `(x,y) -> (x2,y2)` sürükle.
- Türkçe karakterler panoyla korunur.

### Rutinler (`rutin`) — tamamen kullanıcı tanımlı
- `işe başla adında rutin oluştur` → adımlar tool + args olarak kaydedilir.
- Sonra sadece `işe başla` yazınca tüm adımlar sırayla çalışır (fast-path).
- `rutinlerimi listele`, `oyun modunu sil`, `gece modunu çalıştır`.

### Günlük bilgi (`kur`, `haberler`, `birim_cevir`)
- `dolar kaç TL` · `bitcoin kaç dolar` · `gram altın ne kadar`
- `teknoloji haberlerini özetle` · `ekonomi haberleri` · `son haberler`
- `100 mil kaç km` · `70 F kaç C` · `1 GB kaç MB`

### Zamanlayıcı (`zamanlayici`)
- `10 dakika sonra bana seslen` · `25 dakika pomodoro başlat`
- `kronometre başlat` / `kronometre durdur` · `zamanlayıcı durumu`
- Süre dolunca Telegram'a bildirim gelir (JARVIS açıkken).

### winget (`winget_yonet`)
- `kurulu uygulamaları listele` · `güncelleme var mı`
- `spotify kur` (onaylı) · `7zip'i güncelle` · `tüm güncellemeleri yap` (onaylı)

### Bölge okuma (`bolge_oku`)
- `ekranın sağ üstündeki yazıyı oku` · `bu pencereyi analiz et`
- Boyut/konum verilebilir; `oku` (OCR) veya `analiz` (Gemini, tıklamaz).

### Pano dönüştürme (`pano_donustur`)
- `panodaki metni büyük harfe çevir` · `panodakini İngilizceye çevir`
- `panodaki linkleri ayıkla` · `panodaki numaraları göster` · `panodaki metni ters çevir`

### Dosya hijyeni (`dosya_hijyeni`)
- `büyük dosyaları bul` · `yinelenen dosyaları bul` · `disk analizi`
- `temp klasörünü temizle` (önce plan; temizlik onaylıdır).

### Gerçek tarayıcı (`tarayici`) — Playwright + Chrome
- DOM üzerinden: sayfa aç, aramada ilk sonucu aç, metne göre tıkla, forma yaz,
  sayfayı oku, sekme listele/seç/kapat, geri/ileri/yenile, ekran görüntüsü al.
- `youtube'da "lofi" ara ve ilk videoyu aç` · `açık sekmeleri listele`
- Oturum `data/browser_profile` altında kalıcıdır (çerezler korunur).

### UI Automation (`arayuz`) — pywinauto
- Native uygulamalarda OCR yerine kontrol adıyla çalışır:
  `Notepad'de kontrol listele`, `Ayarlar'da Wi-Fi'ye tıkla`, `metin yaz`.
- Menü yolu: `Dosya > Kaydet`.

### Belge zekâsı (`belge_ozetle` + indeksleme)
- PDF, Word, Excel ve PowerPoint metnini okur, özetler.
- `bu PDF'i özetle: C:\...\rapor.pdf`
- `dosyaları indeksle` sonrası `bilgi_ara` içerikte arama yapar.

### Kullanıcı tanımlı tetikleyiciler (`tetikleyici`)
- Klasör: `İndirilenler'e dosya gelince haber ver`
- Süreç: `Chrome 1 GB RAM'i geçerse uyar`
- Pil: `pil %20'de uyar`
- Ağ: `internet kesilince haber ver`
- İlk kontrolde sessiz başlangıç; sonraki değişimlerde Telegram bildirimi.

### Video özeti (`video_ozetle`) — video_brain
- `bu videoyu özetle: <YouTube linki>` → 10 maddelik, zaman damgalı özet.
- `bu videoda X konusundan hangi dakikada bahsediyor?` → timestamplı cevap.
- Altyazı/transkript arka planda çekilir (youtube-transcript-api; API anahtarı yok).

### Ek hızlı komutlar (fast-path)
- `dolar kaç TL`, `100 mil kaç km`, `70 F kaç C`
- `10 dakika sonra bana seslen`, `pomodoro başlat`, `kronometre başlat`
- `ctrl+shift+t bas`, `aşağı kaydır`, `enter bas`
- `panodaki metni büyük harfe çevir`, `panodaki linkleri ayıkla`
- Kayıtlı bir rutin adı yazıldığında rutin doğrudan (Gemini'siz) çalışır.

---

## 10E. JARVIS v5.3 — yerel ses ve yeni arayüz

### Ses (yerel Piper)
- Tek motor: yerel **Piper `tr_TR-fahrettin-medium`** (Türkçe, CPU, **0 GPU**).
  Model ~60 MB; `data/piper/` altına ilk kullanımda indirilir, sonra tamamen
  çevrimdışı çalışır.
- Model yükleme ~0.5 sn; cümle sentezi CPU'da ~0.1-0.3 sn (uzun metin parçalanır).
  Çıktı 22.05 kHz MP3.
- Konuşma hızı `JARVIS_TTS_SPEED` (varsayılan `0.90` = %10 daha yavaş; `1.0` normal).
- Telefon araması, Telegram sesli yanıt ve panelin "sesli okuma" özelliği aynı sesi
  kullanır. Ses durumu Komut Merkezi → Sistem → **Ses**: "Fahrettin hazır".
- Ses artık yalnızca yerel Piper Fahrettin'dir; eski ses sistemleri ve referans
  dosyaları kaldırıldı.
- Ayar: `JARVIS_TTS_SPEED`, `JARVIS_PIPER_MODEL`, `JARVIS_INTRO_MP3`.

### Arayüz (Glassmorphism)
- Gece mavisi/kozmik mor zemin + pastel aurora geçişleri; buzlu cam kartlar ve
  butonlar; ince ışık kırılması ve köşe parıltısı; ölçülü köşe yuvarlatma.
- Sade düzen: sohbet merkezde, hızlı başlat + hafıza solda, sistem + portföy sağda.
- Tüm araçlar **Komut Merkezi**'nde; uygulama/kanal/loglar katlanmış **Gelişmiş**
  bölümünde. Telefon araması ekranı da aynı tasarım dilini kullanır.
- Mevcut işlevler ve API bağlantıları değişmeden çalışır.

---

## 11. Genel sınırlar

- **Windows 10/11** gerektirir; Linux/macOS desteklenmez.
- Yönetici izni gerektiren sistem değişikliklerini yapmaz.
- Şifre/2FA/captcha çözmez; hesaplara otomatik giriş yapmaz.
- İnternet ve geçerli API anahtarı olmadan dil/akıl yürütme ve görsel analiz
  çalışmaz (yerel uygulama açma gibi bazı işlemler yine de yapılabilir).
- Yaptığı işlemler senin kullanıcı yetkilerinle sınırlıdır.
- Otomasyon (fare/klavye) sırasında bilgisayarı başka biri kullanmamalıdır.
