# Agent ve RAG Tabanlı Otonom Gübreleme ve Sulama Asistanı (BST207)

**Domates** ve **Buğday** için geliştirilmiş, **FAO-56** tabanlı akıllı ajan destekli sulama/gübreleme karar destek sistemi ve **insan onaylı (HITL — Human-in-the-Loop)** güvenlik mimarisi.

## Proje Amacı ve Mimari Özeti

Sistem; meteoroloji, toprak sensörü ve zirai bilgi tabanı (RAG) verilerini birleştirerek bitki gelişim evresine uygun günlük sulama ve gübreleme önerileri üretir. Kritik güvenlik ilkesi olarak **sayısal dozlar hiçbir zaman LLM tarafından tahmin edilmez**:

1. **Veri Getirme (İklim + Sensör Ajanları):** Hava durumu/tahmin (`tools/weather.py`) ve IoT toprak sensörü okumaları (`tools/iot_mock.py`) işlenir; `ET0`, efektif yağış, iklim riskleri, nem trendi ve sensör anomalileri çıkarılır.
2. **Vektör Tarama (RAG Ajanı):** `data/guides/` altındaki zirai rehberler ChromaDB üzerinde taranır; kaynak atıflı (`[1]`, `[2]`) agronomi önerileri üretilir.
3. **Deterministik Doz Hesaplama (`tools/calculator.py`):** FAO-56 / CROPWAT denklemleriyle (Penman-Monteith / Hargreaves `ET0`, `ETc = Kc × ET0`, `TAW`, `RAW`, `Dr`, randıman) sulama dozu; toprak NPK yeterlilik eğrisi, EC tuzluluk kısıtı ve pH bazlı azot kaynağı seçimiyle gübre planı hesaplanır.
4. **Cooldown ve HITL Güvenlik Katmanı (`workflow/cooldown.py`, `workflow/hitl.py`):** Bekleme süresi hafızası gereksiz tekrarları bastırır; insan onay katmanı (`Onayla` / `Doz Düzenle` / `Reddet`) tüm kararları gerekçeleriyle birlikte SQLite (`data/logs.db`) veritabanına kaydeder.
5. **Günlük Rapor ve Arayüz (`workflow/report.py`, `app/streamlit_app.py`):** Markdown/JSON günlük raporlar, etkileşimli Streamlit kontrol paneli ve sabit takvim karşılaştırma simülasyonu sunar.

### Proje Yapısı

```text
agri_assistant/
├── data/          # Ürün/evre tanımları (crops.py), rehberler (guides/), SQLite loglama (logger.py), vector_db/
├── tools/         # IoT sensör simülatörü (iot_mock.py), hava durumu + Geocoding (weather.py), FAO-56 (calculator.py)
├── rag/           # ChromaDB vektör deposu (vector_store.py) ve başlangıç indeksleme (seed_data.py)
├── agents/        # climate_agent, sensor_agent, rag_agent, Pydantic şemaları (schemas.py), LLM fabrikası (llm.py)
├── workflow/      # pipeline.py, report.py, hitl.py, cooldown.py, benchmark.py
├── app/           # streamlit_app.py (web arayüzü), controller.py (UI iş mantığı)
├── examples/      # demo_scenario.py (uçtan uca çok günlük kapalı döngü senaryo)
└── tests/         # Birim ve regresyon testleri (86 test)
```

---

## Kurulum ve Çalıştırma (Windows)

Proje kök dizininde (`agri_assistant/`) aşağıdaki adımları izleyin.

### 1. Windows PowerShell

> **PowerShell ExecutionPolicy Notu:** Sanal ortam aktivasyon betiği (`Activate.ps1`) Windows'ta güvenlik politikası nedeniyle engellenirse, yalnızca mevcut terminal oturumu için önce `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` komutunu çalıştırın.

```powershell
# 1) Sanal ortam oluştur ve etkinleştir (yalnızca bu süreç için ExecutionPolicy izniyle)
python -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1

# 2) Bağımlılıkları kur ve örnek ortam dosyasını kopyala
pip install -r requirements.txt
Copy-Item .env.example .env

# 3) Streamlit arayüzünü başlat
streamlit run app/streamlit_app.py
```

### 2. Windows Komut İstemi (CMD)

```cmd
:: 1) Sanal ortam oluştur ve etkinleştir
python -m venv .venv
.venv\Scripts\activate.bat

:: 2) Bağımlılıkları kur ve örnek ortam dosyasını kopyala
pip install -r requirements.txt
copy .env.example .env

:: 3) Streamlit arayüzünü başlat
streamlit run app/streamlit_app.py
```

### Örnek Çok Günlük Kapalı Döngü Senaryo (CLI)

```powershell
python examples/demo_scenario.py --no-llm
```

---

## Ortam Değişkenleri (`.env`) ve Otomatik Yedek Mod

Proje kökündeki `.env` dosyasında yer alan API anahtarları **isteğe bağlıdır**:

| Değişken | Amaç | Anahtar Yoksa Davranış |
|---|---|---|
| `OPENWEATHER_API_KEY` | Canlı hava durumu, 5 günlük tahmin ve OpenWeatherMap Geocoding (`/geo/1.0/direct`) | Otomatik olarak **Simüle (Mock)** hava durumu ve yerel Türkiye şehir koordinat tablosuna düşer. |
| `GOOGLE_API_KEY` / `OPENAI_API_KEY` (`LLM_PROVIDER=auto`) | Ajan özet ve açıklamalarının LLM ile zenginleştirilmesi | Ajanlar **kural tabanlı** modda çalışır; sayısal FAO-56 hesapları etkilenmez. |

- Anahtar eksikse veya canlı serviste HTTP/ağ hatası oluşursa uygulama kesintisiz çalışmaya devam eder.
- Streamlit arayüzünde eksik API anahtarları için **sağ alt köşede sabit ve kapatılabilir (`×`) bir uyarı kartı** gösterilir; kullanıcı ilgili anahtarları `.env` dosyasına ekleyerek canlı/LLM modlarını dilediği zaman etkinleştirebilir.

---

## Testler

Tüm birim ve regresyon testlerini çevrimdışı (API anahtarı gerekmeden) çalıştırmak için:

```powershell
pytest -q -p no:cacheprovider
```

*(Alternatif: `python -m pytest -q -p no:cacheprovider`)*

- **Durum:** **86 geçen birim test** (`tests/test_phase1.py`–`test_phase5.py`, `tests/test_knowledge_base.py`, `tests/test_bug_fixes.py`).

---

## Benchmark CLI (Akıllı Ajan vs. Sabit Takvim)

Aynı tarla, aynı başlangıç toprak durumu ve aynı günlük iklim dizisi üzerinde akıllı ajan ile FAO-56'dan türetilmiş sabit takvim yaklaşımını kıyaslar. Tüm farklar tek işaret kuralına uyar: **`Fark = Ajan − Takvim`** (pozitif = ajan daha fazla, negatif = ajan daha az; yön yorumu her satırda dürüstçe belirtilir).

```powershell
# 12 koşullu özet (2 ürün × 2 evre × 3 iklim) + %80 kısmi doldurma modu
python -m workflow.benchmark --summary-12 --partial-refill

# Tek senaryo örneği (Domates, Çiçeklenme, 21 gün, Değişken iklim)
python -m workflow.benchmark --crop domates --stage ciceklenme --days 21 --profile degisken

# Tek senaryo + kısmi doldurma (%80) veya özel doldurma oranı
python -m workflow.benchmark --crop domates --stage ciceklenme --days 21 --profile kurak --partial-refill
python -m workflow.benchmark --crop bugday --stage gelisim --days 21 --profile yagisli --refill-fraction 0.75
```

---

## Güvenlik Sınırları (Guardrail) ve HITL Mantığı

### 35 mm Tek Seferlik Üst Sınır ve Bölünmüş Uygulama

- **Sulama üst sınırı (`tools/calculator.py`):** Derine sızma (drenaj) ve besin yıkanmasını önlemek için tek seferlik güvenli brüt sulama üst sınırı **domateste 35 mm** (buğdayda **40 mm**; kumlu/hafif bünyeli düşük su tutma kapasiteli topraklarda sırasıyla `%70` / `%85` ölçekli) olarak sınırlandırılır.
- **Otomatik bölme (`split_application`):** Hesaplanan toplam sulama ihtiyacı bu sınırı aşarsa bugünkü uygulama üst sınırla kısıtlanır, kalan miktar ve önerilen bölünmüş gün sayısı raporda ve HITL formunda açıkça gösterilir.
- **Gübre üst sınırı:** Tek seferlik saf besin üst sınırları (domates `N ≤ 5`, `P2O5 ≤ 6`, `K2O ≤ 8`, toplam `NPK ≤ 15 kg/da`; buğday `N ≤ 8`, `P2O5 ≤ 8`, `K2O ≤ 10`, toplam `NPK ≤ 20 kg/da`) aşılırsa gübreleme otomatik olarak birden fazla bölünmüş doza ayrılır.

### Eşik ve Anomali Tetikli HITL Mekanizması (`workflow/hitl.py`)

Arayüzde tüm önerileri insan onayına sunan tam HITL moduna (`require_approval=True`) ek olarak, `HITLTriggerConfig` ile rutin düşük riskli kararları kilitlemeden yalnızca riskli durumlarda HITL onayını zorunlu kılan eşik/anomali kapısı çalışır:

- **Sensör anomalileri:** Toprak nemi `<%5` veya `>%95`; sensör/ortam sıcaklığı `<0 °C` veya `>50 °C`; `EC ≥ 5.0 dS/m` veya ürün `ec_max × 1.5` (domates için `3.75 dS/m`); `pH < 3.5` veya `> 9.5`; veri kalitesi `supheli` (ardışık okumada `>%15` ani nem sıçraması, donmuş sensör veya geçersiz okuma).
- **Bölünmüş uygulama ve yüksek doz eşikleri:** Sulama veya gübreleme bölünmüş uygulamaya (`split_application`) düştüğünde ya da tek seferlik öneri kritik otomatik eşikleri (brüt sulama `>30 mm`, ticari gübre `>25 kg/da`, saf NPK `>12 kg/da`) aştığında HITL onayı zorunlu tutulur.
- **Yağış ve Cooldown koruması:** 24 saatte `≥15 mm` şiddetli yağış bekleniyorsa gübreleme ertelenir; bekleme süresi (Cooldown) içindeki tekrar öneriler bastırılır ancak nem veya NPK kritik eşikten fazla düşerse Cooldown otomatik kırılır.

---

## Arayüz Sekmeleri (`app/streamlit_app.py`)

Sol kenar çubuğunda ürün/evre, tarla alanı, sulama randımanı, **Şehir / Ülke seçimi** (29 popüler Türkiye tarım şehri + `Diğer (Serbest Giriş)` ile OpenWeather Geocoding / yerel tablo ve isteğe bağlı manuel enlem/boylam), canlı/simüle hava durumu, manuel sensör müdahalesi, Cooldown/zaman kontrolü ve opsiyonel LLM anahtarı bulunur. Ana paneldeki 5 sekme:

1. **📊 Günlük Analiz & İş Akışı:** Üstte kaynak etiketli **5 günlük kompakt hava durumu şeridi**, özet metrikler, 5 adımlı görsel pipeline kartları, eylem planı, uyarılar/guardrail, İklim + FAO-56 hesap detayları, saatlik toprak nemi/sıcaklık grafiği ve doğrudan RAG soru-cevap alanı.
2. **✅ HITL Onay & Cooldown:** Sulama ve gübreleme Cooldown hafıza kartları, aktif ve eski bekleyen onay formları (`Onayla` / `Doz Düzenle` / `Reddet` + gerekçe), SQLite `approval_logs` ve `decision_logs` geçmiş tabloları.
3. **📈 Sabit Takvim vs Akıllı Ajan Simülasyonu:** 7–60 günlük paralel karşılaştırma, kısmi doldurma (`%80`) seçeneği, hedef bantlı SVG nem grafiği, kümülatif su/gübre grafikleri, `mm/hedef gün` verimlilik tablosu ve `.md` / `.csv` indirme.
4. **📄 Günlük Rapor & Dışa Aktarım:** Günlük analiz raporunun tam Markdown önizlemesi ve `.md` / `.json` dışa aktarımı.
5. **❓ Nasıl Kullanılır?:** Sistemin amacı, kontrol paneli alanlarının açıklaması, guardrail/HITL kuralları ile `Fark (Ajan - Takvim)` ve `mm/hedef gün` metriklerinin okuma rehberini içeren yerleşik kullanım kılavuzu.

---

> Sunum ve jüri savunması için teknik soru-cevaplar ile 12 koşullu benchmark özetine [SAVUNMA_OZETI.md](SAVUNMA_OZETI.md) dosyasından ulaşabilirsiniz.
