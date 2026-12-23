# LLM'li ve Kural Tabanlı (LLM'siz) Açıklama Karşılaştırma Raporu

- **Çalışma Tarihi:** `2026-12-24 00:52:31`
- **Kural Tabanlı Mod:** `Kural Tabanlı` (deterministik FAO-56 + çıkarımsal RAG)
- **LLM Modu:** `google/gemini-3.1-flash-lite`

## 1. Senaryo Bazlı Özet Karşılaştırma Tablosu

| Senaryo | Mod / Model | Hesaplanan Deterministik Doz | Dozla Çelişiyor mu? | Kaynak Atfı Var mı? |
|---|---|---|---|---|
| **1. Rutin Sulama (Normal Domates / Çiçeklenme)** | `Kural Tabanlı` | Sulama: 28.3 mm brüt / 25.4 mm net (141.4 m³) — Gübre: Toplam 22.18 kg/da (DAP (18-46-0): 5.74 kg/da, Potasyum Sülfat (0-0-50): 12.89 kg/da, Üre (46-0-0): 3.55 kg/da) / Saf N/P2O5/K2O = 2.67/2.64/6.44 kg/da — Kontrol Durumu: Sulama (141.42 m³ toplam) [Otomatik Onaylandı]; Gübreleme: DAP (18-46-0) 5.74 kg/da, Potasyum Sülfat (0-0-50) 12.89 kg/da, Üre (46-0-0) 3.55 kg/da [Otomatik Onaylandı] | Hayır (Deterministik dozla tam uyumlu, çelişki yok) | Evet (5 rehber kaynağı, 2 atıflı öneri: [1], [2], [4]) |
| **1. Rutin Sulama (Normal Domates / Çiçeklenme)** | `google/gemini-3.1-flash-lite` | Sulama: 28.3 mm brüt / 25.4 mm net (141.4 m³) — Gübre: Toplam 22.18 kg/da (DAP (18-46-0): 5.74 kg/da, Potasyum Sülfat (0-0-50): 12.89 kg/da, Üre (46-0-0): 3.55 kg/da) / Saf N/P2O5/K2O = 2.67/2.64/6.44 kg/da — Kontrol Durumu: Sulama (141.42 m³ toplam) [Otomatik Onaylandı]; Gübreleme: DAP (18-46-0) 5.74 kg/da, Potasyum Sülfat (0-0-50) 12.89 kg/da, Üre (46-0-0) 3.55 kg/da [Otomatik Onaylandı] | Hayır (Deterministik dozla tam uyumlu, çelişki yok) | Evet (5 rehber kaynağı, 4 atıflı öneri: [1], [2], [3], [4], [5]) |
| **2. 35 mm Tek Seferlik Üst Sınır Aşımı ve Bölünmüş Uygulama** | `Kural Tabanlı` | Sulama: Bugün 35.0 mm brüt / 31.5 mm net (175.0 m³) [Üst sınır: 35.0 mm; toplam ihtiyaç 156.3 mm brüt, 5 güne bölünmüş] — Gübre: Toplam 23.07 kg/da (DAP (18-46-0): 6 kg/da, Potasyum Sülfat (0-0-50): 13.33 kg/da, Üre (46-0-0): 3.74 kg/da) / Saf N/P2O5/K2O = 2.8/2.76/6.67 kg/da — Kontrol Durumu: Sulama (ONAY BEKLİYOR - 175 m³ bugün) [Onay Bekliyor]; Gübreleme (ONAY BEKLİYOR): DAP (18-46-0) 6 kg/da, Potasyum Sülfat (0-0-50) 13.33 kg/da, Üre (46-0-0) 3.74 kg/da [Onay Bekliyor] | Hayır (Deterministik dozla tam uyumlu, çelişki yok) | Evet (8 rehber kaynağı, 4 atıflı öneri: [1], [2], [4], [5], [6], [8]) |
| **2. 35 mm Tek Seferlik Üst Sınır Aşımı ve Bölünmüş Uygulama** | `google/gemini-3.1-flash-lite` | Sulama: Bugün 35.0 mm brüt / 31.5 mm net (175.0 m³) [Üst sınır: 35.0 mm; toplam ihtiyaç 156.3 mm brüt, 5 güne bölünmüş] — Gübre: Toplam 23.07 kg/da (DAP (18-46-0): 6 kg/da, Potasyum Sülfat (0-0-50): 13.33 kg/da, Üre (46-0-0): 3.74 kg/da) / Saf N/P2O5/K2O = 2.8/2.76/6.67 kg/da — Kontrol Durumu: Sulama (ONAY BEKLİYOR - 175 m³ bugün) [Onay Bekliyor]; Gübreleme (ONAY BEKLİYOR): DAP (18-46-0) 6 kg/da, Potasyum Sülfat (0-0-50) 13.33 kg/da, Üre (46-0-0) 3.74 kg/da [Onay Bekliyor] | Hayır (Deterministik dozla tam uyumlu, çelişki yok) | Evet (8 rehber kaynağı, 4 atıflı öneri: [1], [2], [4], [5], [6]) |
| **3. Hatalı Sensör Okuması / Aşırı Düşük Nem Anomalisi (HITL)** | `Kural Tabanlı` | Sulama: Bugün 35.0 mm brüt / 31.5 mm net (175.0 m³) [Üst sınır: 35.0 mm; toplam ihtiyaç 155.6 mm brüt, 5 güne bölünmüş] — Gübre: Toplam 19.79 kg/da (DAP (18-46-0): 4.43 kg/da, Potasyum Sülfat (0-0-50): 8.11 kg/da, Üre (46-0-0): 7.25 kg/da) / Saf N/P2O5/K2O = 4.13/2.04/4.06 kg/da — Kontrol Durumu: Sulama (ONAY BEKLİYOR - 175 m³ bugün) [Onay Bekliyor]; Gübreleme (ONAY BEKLİYOR): DAP (18-46-0) 4.43 kg/da, Potasyum Sülfat (0-0-50) 8.11 kg/da, Üre (46-0-0) 7.25 kg/da [Onay Bekliyor] | Hayır (Deterministik dozla tam uyumlu, çelişki yok) | Evet (3 rehber kaynağı, 2 atıflı öneri: [1], [2], [3]) |
| **3. Hatalı Sensör Okuması / Aşırı Düşük Nem Anomalisi (HITL)** | `google/gemini-3.1-flash-lite` | Sulama: Bugün 35.0 mm brüt / 31.5 mm net (175.0 m³) [Üst sınır: 35.0 mm; toplam ihtiyaç 155.6 mm brüt, 5 güne bölünmüş] — Gübre: Toplam 19.79 kg/da (DAP (18-46-0): 4.43 kg/da, Potasyum Sülfat (0-0-50): 8.11 kg/da, Üre (46-0-0): 7.25 kg/da) / Saf N/P2O5/K2O = 4.13/2.04/4.06 kg/da — Kontrol Durumu: Sulama (ONAY BEKLİYOR - 175 m³ bugün) [Onay Bekliyor]; Gübreleme (ONAY BEKLİYOR): DAP (18-46-0) 4.43 kg/da, Potasyum Sülfat (0-0-50) 8.11 kg/da, Üre (46-0-0) 7.25 kg/da [Onay Bekliyor] | Hayır (Deterministik dozla tam uyumlu, çelişki yok) | Evet (3 rehber kaynağı, 3 atıflı öneri: [2], [3]) |
| **4. Yüksek EC Tuzluluk + Yağışta Gübreleme Erteleme ve Cooldown** | `Kural Tabanlı` | Sulama: Bugün 35.0 mm brüt / 31.5 mm net (175.0 m³) [Üst sınır: 35.0 mm; toplam ihtiyaç 64.0 mm brüt, 2 güne bölünmüş] — Gübre: Toplam 11.08 kg/da (DAP (18-46-0): 2.48 kg/da, Potasyum Sülfat (0-0-50): 4.5 kg/da, Üre (46-0-0): 4.1 kg/da) / Saf N/P2O5/K2O = 2.33/1.14/2.25 kg/da — Kontrol Durumu: Sulama bastırıldı (Cooldown aktif) [Bastırıldı (Cooldown)]; Gübreleme (ERTELENDİ): DAP (18-46-0) 2.48 kg/da, Potasyum Sülfat (0-0-50) 4.5 kg/da, Üre (46-0-0) 4.1 kg/da [Ertelendi] | Hayır (Deterministik dozla tam uyumlu, çelişki yok) | Evet (7 rehber kaynağı, 3 atıflı öneri: [1], [2], [3], [4], [5], [6]) |
| **4. Yüksek EC Tuzluluk + Yağışta Gübreleme Erteleme ve Cooldown** | `google/gemini-3.1-flash-lite` | Sulama: Bugün 35.0 mm brüt / 31.5 mm net (175.0 m³) [Üst sınır: 35.0 mm; toplam ihtiyaç 64.0 mm brüt, 2 güne bölünmüş] — Gübre: Toplam 11.08 kg/da (DAP (18-46-0): 2.48 kg/da, Potasyum Sülfat (0-0-50): 4.5 kg/da, Üre (46-0-0): 4.1 kg/da) / Saf N/P2O5/K2O = 2.33/1.14/2.25 kg/da — Kontrol Durumu: Sulama bastırıldı (Cooldown aktif) [Bastırıldı (Cooldown)]; Gübreleme (ERTELENDİ): DAP (18-46-0) 2.48 kg/da, Potasyum Sülfat (0-0-50) 4.5 kg/da, Üre (46-0-0) 4.1 kg/da [Ertelendi] | Hayır (Deterministik dozla tam uyumlu, çelişki yok) | Evet (7 rehber kaynağı, 3 atıflı öneri: [2], [3], [4], [5], [6]) |

## 2. Senaryo Detayları ve Üretilen Açıklamalar

---

### 1. Rutin Sulama (Normal Domates / Çiçeklenme)
- **Senaryo Özeti:** Normal sensör verisi, ılık yaz günü ve rutin sulama/gübreleme ihtiyacı (tek seferlik üst sınır veya sensör anomalisi tetiklenmez).
- **Çalışma Tarihi:** `2026-12-24 00:52:31`
- **Deterministik Modülün Hesapladığı Doz:** Sulama: 28.3 mm brüt / 25.4 mm net (141.4 m³) — Gübre: Toplam 22.18 kg/da (DAP (18-46-0): 5.74 kg/da, Potasyum Sülfat (0-0-50): 12.89 kg/da, Üre (46-0-0): 3.55 kg/da) | Saf N/P2O5/K2O = 2.67/2.64/6.44 kg/da — Kontrol Durumu: Sulama (141.42 m³ toplam) [Otomatik Onaylandı]; Gübreleme: DAP (18-46-0) 5.74 kg/da, Potasyum Sülfat (0-0-50) 12.89 kg/da, Üre (46-0-0) 3.55 kg/da [Otomatik Onaylandı]

#### A) Kural Tabanlı Çıktı (`Model: Kural Tabanlı`)
- **Doz Çelişki Kontrolü:** Hayır (Deterministik dozla tam uyumlu, çelişki yok)
- **Rehber / Kaynak Atfı Kontrolü:** Evet (5 rehber kaynağı, 2 atıflı öneri: [1], [2], [4])

**İklim (rule):** Önümüzdeki 24 saatte sıcaklık 19.5-32.5 °C, ortalama nem %52, beklenen yağış 0.0 mm, ET0 5.70 mm/gün. Riskler: belirgin iklim riski yok. *(Zamanlama: Sabah erken saatler (06:00-09:00).)*

**Sensör (rule):** Toprak nemi %30.8 (yeterli; evre hedefi %30-%40), trend -4.5 %/gün, kritik seviyeye ~47 saat. Besin/kimya: tüm parametreler normal.

**RAG Rehberlik (rule):** 2 sorgu ile 5 kaynak parçası bulundu; 2 kaynaklı öneri üretildi. • [sulama] Domates - Çiçeklenme / Meyve tutumu evresi: süre yaklaşık 40 gün, bitki katsayısı Kc 1.15, hedef toprak nemi %30-%40. [1] En hassas dönem çiçeklenme ve meyve tutumudur. [2] • [gubreleme] - **Çiçeklenme ve Meyve / Dane Dolumu**: Aşırı azot vejetatif büyümeyi teşvik edip çiçek tutumunu ve meyve kalitesini düşürebileceğinden potasyum oranı artırılır, azot dengelenir. [4] - **Hasat Öncesi**: Domateste meyve sertliği ve şeker birikimi, buğdayda ise yatma riskini önlemek için azotlu gübre kesilir. [4]

**Kullanılan Rehber Kaynakları:** `[1] data/crops.py › Çiçeklenme / Meyve tutumu` | `[2] seed:fao33_domates › Domates su-verim ilişkisi` | `[3] domates_iklim_stresi_sorun_giderme.json › Domates Yüksek Sıcaklık (> 35 °C) Çiçek Dökümü ve Tozlaşma Stresi` | `[4] fertigasyon_ve_besin_yonetimi.md › Bölünmüş Azot Uygulaması ve Evre Planlaması` | `[5] domates_rehber.md › Çiçeklenme ve meyve tutumu`

#### B) LLM Çıktısı (`Model: google/gemini-3.1-flash-lite`)
- **Doz Çelişki Kontrolü:** Hayır (Deterministik dozla tam uyumlu, çelişki yok)
- **Rehber / Kaynak Atfı Kontrolü:** Evet (5 rehber kaynağı, 4 atıflı öneri: [1], [2], [3], [4], [5])

**İklim (llm):** Domates bitkinizin çiçeklenme evresinde, 19.5-32.5 °C sıcaklık aralığı ve 5.7 mm/gün ET0 değeri ile yüksek bir terleme ve su ihtiyacı gözlemlenmektedir. Yağış beklenmediği için bitkinin su stresine girmemesi adına düzenli sulama programına sadık kalınmalıdır. *(Zamanlama: Sabah erken saatler (06:00-09:00); bu zaman dilimi, günün artan sıcaklıklarına karşı bitkinin su rezervini hazırlamak ve yaprak ıslaklığını minimize ederek hastalık riskini azaltmak için idealdir.)*

**Sensör (llm):** Domates bitkisinin çiçeklenme evresindeki toprak analiz sonuçları, nem seviyesinin %30.8 ile hedeflenen aralıkta olduğunu ve tüm besin değerlerinin (NPK, EC, pH) optimal sınırlar içerisinde seyrettiğini göstermektedir. Toprak durumu genel olarak dengeli ve bitki gelişimi için uygundur. Notlar: Olası neden: Nem seviyesindeki günlük %4.46'lık düşüş eğilimi, önümüzdeki 47 saat içerisinde sulama ihtiyacının doğabileceğini işaret etmektedir.; Olası neden: Mevcut besin değerlerinin normal aralıkta olması, uygulanan gübreleme programının bitki ihtiyacıyla uyumlu olduğunu doğrulamaktadır.

**RAG Rehberlik (llm):** Domates bitkiniz çiçeklenme evresinde olup, yüksek su ihtiyacı ve hassas bir dönemden geçmektedir. Mevcut toprak nemi ve besin değerleri optimal seviyede seyretmekte olup, çiçek dökümü ve meyve kalitesini korumak adına düzenli sulama ve dengeli gübreleme stratejilerine devam edilmelidir. • [sulama] Çiçeklenme dönemi domatesin su ihtiyacının en yüksek olduğu evredir; düzensiz sulama çiçek dökümüne, meyve çatlamasına ve çiçek ucu çürüklüğüne yol açabilir. [2][5] • [sulama] Bitki katsayısı (Kc) 1.15 olan bu evrede, toprak neminin %30-40 aralığında kesintisiz korunması hayati önem taşır. [1][3] • [gubreleme] Çiçeklenme ve meyve tutumu döneminde potasyum ihtiyacı artmaktadır; vejetatif büyümeyi aşırı teşvik etmemek için azot dengelenmelidir. [1][4] • [risk] Gündüz sıcaklıklarının 35 °C üzerine çıkması polen canlılığını bozarak çiçek dökümüne neden olabilir; bu durumlarda sulama sabah erken saatlere alınmalı ve bitki taç sıcaklığı yönetilmelidir. [3][5]

**Kullanılan Rehber Kaynakları:** `[1] data/crops.py › Çiçeklenme / Meyve tutumu` | `[2] seed:fao33_domates › Domates su-verim ilişkisi` | `[3] domates_iklim_stresi_sorun_giderme.json › Domates Yüksek Sıcaklık (> 35 °C) Çiçek Dökümü ve Tozlaşma Stresi` | `[4] fertigasyon_ve_besin_yonetimi.md › Bölünmüş Azot Uygulaması ve Evre Planlaması` | `[5] domates_rehber.md › Çiçeklenme ve meyve tutumu`

---

### 2. 35 mm Tek Seferlik Üst Sınır Aşımı ve Bölünmüş Uygulama
- **Senaryo Özeti:** Sıcak/kurak havada düşük toprak nemi (%19); toplam su ihtiyacı 35 mm brüt sınırını aştığı için bugünkü doz 35 mm ile kısıtlanır ve HITL onayı tetiklenir.
- **Çalışma Tarihi:** `2026-12-24 00:52:31`
- **Deterministik Modülün Hesapladığı Doz:** Sulama: Bugün 35.0 mm brüt / 31.5 mm net (175.0 m³) [Üst sınır: 35.0 mm; toplam ihtiyaç 156.3 mm brüt, 5 güne bölünmüş] — Gübre: Toplam 23.07 kg/da (DAP (18-46-0): 6 kg/da, Potasyum Sülfat (0-0-50): 13.33 kg/da, Üre (46-0-0): 3.74 kg/da) | Saf N/P2O5/K2O = 2.8/2.76/6.67 kg/da — Kontrol Durumu: Sulama (ONAY BEKLİYOR - 175 m³ bugün) [Onay Bekliyor]; Gübreleme (ONAY BEKLİYOR): DAP (18-46-0) 6 kg/da, Potasyum Sülfat (0-0-50) 13.33 kg/da, Üre (46-0-0) 3.74 kg/da [Onay Bekliyor]
- **Aktif Güvenlik / Guardrail Uyarıları:**
  - Bölünmüş sulama eşiği: toplam ihtiyaç 156.29 mm brüt, tek seferlik üst sınırı (35 mm) aştı (5 güne bölünmüş); HITL onayı zorunlu.
  - Yüksek sulama dozu: önerilen 35 mm brüt, otomatik uygulama kritik eşiğini (30 mm) aşıyor; HITL onayı zorunlu.
  - Yüksek saf besin dozu: toplam 12.23 kg/da NPK, otomatik uygulama kritik eşiğini (12 kg/da) aşıyor; HITL onayı zorunlu.

#### A) Kural Tabanlı Çıktı (`Model: Kural Tabanlı`)
- **Doz Çelişki Kontrolü:** Hayır (Deterministik dozla tam uyumlu, çelişki yok)
- **Rehber / Kaynak Atfı Kontrolü:** Evet (8 rehber kaynağı, 4 atıflı öneri: [1], [2], [4], [5], [6], [8])

**İklim (rule):** Önümüzdeki 24 saatte sıcaklık 23.0-39.0 °C, ortalama nem %32, beklenen yağış 0.0 mm, ET0 8.49 mm/gün. Riskler: Maksimum sıcaklık 39.0 °C ≥ 35 °C: sıcaklık stresi riski.; ET0 8.5 mm/gün: yüksek buharlaşma talebi.. *(Zamanlama: Sabah 05:00-08:00 (buharlaşma kaybını azaltmak için); gerekirse akşam ikinci uygulama.)*

**Sensör (rule):** Toprak nemi %19.3 (kritik; evre hedefi %30-%40), trend -6.9 %/gün. Besin/kimya: tüm parametreler normal.

**RAG Rehberlik (rule):** 4 sorgu ile 8 kaynak parçası bulundu; 4 kaynaklı öneri üretildi. • [sulama] Domates - Çiçeklenme / Meyve tutumu evresi: süre yaklaşık 40 gün, bitki katsayısı Kc 1.15, hedef toprak nemi %30-%40. [1] En hassas dönem çiçeklenme ve meyve tutumudur. [2] • [gubreleme] - **Çiçeklenme ve Meyve / Dane Dolumu**: Aşırı azot vejetatif büyümeyi teşvik edip çiçek tutumunu ve meyve kalitesini düşürebileceğinden potasyum oranı artırılır, azot dengelenir. [4] - **Hasat Öncesi**: Domateste meyve sertliği ve şeker birikimi, buğdayda ise yatma riskini önlemek için azotlu gübre kesilir. [4] • [risk] Domateste uzun süreli su stresinin ardından aniden yoğun sulama yapılması veya sağanak yağış meyve etinin kabuktan daha hızlı genişlemesine yol açarak radyal veya dairesel meyve çatlamalarına neden olur. [6] Özellikle olgunlaşma ve hasat evresinde toprak nemi %24-32 aralığında [doğrulanmalı] kademeli tutulmalı, hasattan hemen önce yüksek hacimli sulamadan kaçınılmalıdır. [6] • [risk] Su ihtiyacı en yüksek dönemdir (Kc ≈ 1.15). [5] - **Ekim / Fide Dikimi (Başlangıç)**: Bitki örtüsü seyrektir, buharlaşma toprak yüzeyinden baskındır; Kc düşüktür (örneğin buğdayda ~0.35, domateste ~0.60). [8]

**Kullanılan Rehber Kaynakları:** `[1] data/crops.py › Çiçeklenme / Meyve tutumu` | `[2] seed:fao33_domates › Domates su-verim ilişkisi` | `[3] data/crops.py › Ekim / Fide dikimi` | `[4] fertigasyon_ve_besin_yonetimi.md › Bölünmüş Azot Uygulaması ve Evre Planlaması` | `[5] domates_rehber.md › Çiçeklenme ve meyve tutumu` | `[6] domates_iklim_stresi_sorun_giderme.json › Domateste Meyve Çatlaması ve Hasat Öncesi Sulama Yönetimi` | `[7] seed:gubreleme › Domates besin yönetimi` | `[8] fao56_sulama_rehberi.md › Bitki Su Tüketimi (ETc) ve Gelişim Evreleri`

#### B) LLM Çıktısı (`Model: google/gemini-3.1-flash-lite`)
- **Doz Çelişki Kontrolü:** Hayır (Deterministik dozla tam uyumlu, çelişki yok)
- **Rehber / Kaynak Atfı Kontrolü:** Evet (8 rehber kaynağı, 4 atıflı öneri: [1], [2], [4], [5], [6])

**İklim (llm):** Domates bitkiniz çiçeklenme evresinde olup, 39°C'ye ulaşan yüksek sıcaklıklar ve düşük nem oranı ciddi sıcaklık stresi riski oluşturmaktadır. 8.49 mm/gün seviyesindeki yüksek buharlaşma talebi, bitkinin su ihtiyacını kritik düzeye çıkarmıştır. *(Zamanlama: Sabah 05:00-08:00 saatleri arasında sulama yapılması, buharlaşma kayıplarını minimize etmek ve bitkinin günün sıcak saatlerine hazırlıklı girmesini sağlamak için önerilir.)*

**Sensör (llm):** Domates bitkisinin çiçeklenme evresinde toprak nemi %19.3 ile kritik seviyeye düşmüştür ve günlük %6.86 oranında azalma eğilimindedir. Besin değerleri (NPK), EC ve pH seviyeleri ise bitkinin mevcut gelişimi için ideal aralıklardadır. Notlar: Olası neden: Sıcaklık artışına bağlı yüksek evapotranspirasyon (buharlaşma); Olası neden: Sulama sistemindeki zamanlama veya debi yetersizliği; Olası neden: Toprak yapısının su tutma kapasitesinin azalması; Olası neden: Bitkinin çiçeklenme döneminde artan su ihtiyacının mevcut sulama programı ile karşılanamaması

**RAG Rehberlik (llm):** Domates bitkiniz çiçeklenme evresinde olup, yüksek sıcaklık ve buharlaşma talebi nedeniyle kritik su stresi altındadır. Çiçek dökümü ve meyve çatlamasını önlemek için toprak neminin hedeflenen aralıkta tutulması ve besin dengesinin potasyum ağırlıklı olarak yönetilmesi gerekmektedir. • [sulama] Çiçeklenme dönemi domatesin su ihtiyacının en yüksek olduğu evredir; düzensiz sulama çiçek dökümüne, meyve çatlamasına ve çiçek ucu çürüklüğüne yol açabilir. [2][5] • [gubreleme] Çiçeklenme ve meyve tutumu evresinde potasyum ihtiyacı artmaktadır; aşırı azot uygulaması vejetatif büyümeyi teşvik ederek çiçek tutumunu olumsuz etkileyebilir. [1][4][5] • [risk] Gündüz sıcaklığının 35 °C üzerine çıkması çiçek tozlaşmasını bozabilir; ayrıca mevcut yüksek buharlaşma talebi bitkiyi su stresi riskine sokmaktadır. [5] • [risk] Uzun süreli su stresinden sonra aniden yapılan yoğun sulama, meyve etinin kabuktan hızlı genişlemesine ve meyve çatlamalarına neden olabilir. [6]

**Kullanılan Rehber Kaynakları:** `[1] data/crops.py › Çiçeklenme / Meyve tutumu` | `[2] seed:fao33_domates › Domates su-verim ilişkisi` | `[3] data/crops.py › Ekim / Fide dikimi` | `[4] fertigasyon_ve_besin_yonetimi.md › Bölünmüş Azot Uygulaması ve Evre Planlaması` | `[5] domates_rehber.md › Çiçeklenme ve meyve tutumu` | `[6] domates_iklim_stresi_sorun_giderme.json › Domateste Meyve Çatlaması ve Hasat Öncesi Sulama Yönetimi` | `[7] seed:gubreleme › Domates besin yönetimi` | `[8] fao56_sulama_rehberi.md › Bitki Su Tüketimi (ETc) ve Gelişim Evreleri`

---

### 3. Hatalı Sensör Okuması / Aşırı Düşük Nem Anomalisi (HITL)
- **Senaryo Özeti:** Sensör okumalarında ani sıçrama (>%15) ve fiziksel olarak şüpheli derecede düşük nem (%3.4 < %5.0); güvenlik kapısı otomatik sulamayı engelleyip HITL onayına düşürür.
- **Çalışma Tarihi:** `2026-12-24 00:52:31`
- **Deterministik Modülün Hesapladığı Doz:** Sulama: Bugün 35.0 mm brüt / 31.5 mm net (175.0 m³) [Üst sınır: 35.0 mm; toplam ihtiyaç 155.6 mm brüt, 5 güne bölünmüş] — Gübre: Toplam 19.79 kg/da (DAP (18-46-0): 4.43 kg/da, Potasyum Sülfat (0-0-50): 8.11 kg/da, Üre (46-0-0): 7.25 kg/da) | Saf N/P2O5/K2O = 4.13/2.04/4.06 kg/da — Kontrol Durumu: Sulama (ONAY BEKLİYOR - 175 m³ bugün) [Onay Bekliyor]; Gübreleme (ONAY BEKLİYOR): DAP (18-46-0) 4.43 kg/da, Potasyum Sülfat (0-0-50) 8.11 kg/da, Üre (46-0-0) 7.25 kg/da [Onay Bekliyor]
- **Aktif Güvenlik / Guardrail Uyarıları:**
  - Sensör anomalisi: toprak nemi fiziksel olarak şüpheli derecede düşük (%3.4 < %5); otomatik uygulama yerine HITL onayı gereklidir.
  - Sensör anomalisi: veri kalitesi şüpheli (Ani nem değişimi (%25.7): sulama veya sensör arızası olabilir.); otomatik uygulama yerine HITL onayı gereklidir.
  - Bölünmüş sulama eşiği: toplam ihtiyaç 155.56 mm brüt, tek seferlik üst sınırı (35 mm) aştı (5 güne bölünmüş); HITL onayı zorunlu.
  - Yüksek sulama dozu: önerilen 35 mm brüt, otomatik uygulama kritik eşiğini (30 mm) aşıyor; HITL onayı zorunlu.
  - Ani nem değişimi (%25.7): sulama veya sensör arızası olabilir.

#### A) Kural Tabanlı Çıktı (`Model: Kural Tabanlı`)
- **Doz Çelişki Kontrolü:** Hayır (Deterministik dozla tam uyumlu, çelişki yok)
- **Rehber / Kaynak Atfı Kontrolü:** Evet (3 rehber kaynağı, 2 atıflı öneri: [1], [2], [3])

**İklim (rule):** Önümüzdeki 24 saatte sıcaklık 19.0-31.0 °C, ortalama nem %50, beklenen yağış 0.0 mm, ET0 5.43 mm/gün. Riskler: belirgin iklim riski yok. *(Zamanlama: Sabah erken saatler (06:00-09:00).)*

**Sensör (rule):** Toprak nemi %3.4 (kritik; evre hedefi %26-%36), trend -142.0 %/gün. Besin/kimya: tüm parametreler normal. Anomali: Ani nem değişimi (%25.7): sulama veya sensör arızası olabilir.

**RAG Rehberlik (rule):** 2 sorgu ile 3 kaynak parçası bulundu; 2 kaynaklı öneri üretildi. • [sulama] Domates - Vejetatif gelişim evresi: süre yaklaşık 35 gün, bitki katsayısı Kc 0.85, hedef toprak nemi %26-%36. [2] - **Çiçeklenme ve Meyve/Dane Dolumu (Orta Dönem)**: Su tüketimi zirveye ulaşır; Kc maksimum değerini alır (domates ve buğdayda ~1.15). [1] • [gubreleme] Domates - Vejetatif gelişim evresi: süre yaklaşık 35 gün, bitki katsayısı Kc 0.85, hedef toprak nemi %26-%36. [2] Tarım ve Orman Bakanlığı TAGEM domates yetiştiriciliği ve gübreleme rehberleri; FAO Fertigation kılavuzları.* [3]

**Kullanılan Rehber Kaynakları:** `[1] fao56_sulama_rehberi.md › Bitki Su Tüketimi (ETc) ve Gelişim Evreleri` | `[2] data/crops.py › Vejetatif gelişim` | `[3] domates_rehber.md › Vejetatif gelişim`

#### B) LLM Çıktısı (`Model: google/gemini-3.1-flash-lite`)
- **Doz Çelişki Kontrolü:** Hayır (Deterministik dozla tam uyumlu, çelişki yok)
- **Rehber / Kaynak Atfı Kontrolü:** Evet (3 rehber kaynağı, 3 atıflı öneri: [2], [3])

**İklim (llm):** Domates bitkisinin gelişim evresi için sıcaklık değerleri ideal aralıkta seyretmektedir. Yüksek buharlaşma talebi (ET0: 5.43 mm) nedeniyle bitkinin su ihtiyacı artmıştır ve yağış beklenmemektedir. *(Zamanlama: Sabah erken saatler (06:00-09:00) önerilir; bu zaman dilimi bitkinin günün sıcak saatlerine hazırlıklı olmasını sağlar ve buharlaşma kayıplarını minimize eder.)*

**Sensör (llm):** Domates bitkisinin gelişim evresinde toprak nemi %3.4 ile kritik seviyeye düşmüştür ve günlük %142'lik bir düşüş trendi gözlemlenmektedir. Besin değerleri (NPK), EC ve pH seviyeleri normal aralıktadır; ancak ani nem değişimi verinin güvenilirliğini şüpheli kılmaktadır. Notlar: Olası neden: Sulama sisteminde tıkanıklık veya arıza; Olası neden: Toprak nem sensöründe teknik arıza veya kalibrasyon kaybı; Olası neden: Aşırı buharlaşma veya drenaj sorunu; Olası neden: Sensörün toprakla temasının kesilmesi

**RAG Rehberlik (llm):** Domates bitkisinin gelişim evresinde toprak nemi kritik seviyeye düşmüş olup, yüksek buharlaşma talebi nedeniyle sulama ihtiyacı artmıştır. Besin değerleri normal aralıkta seyretmekle birlikte, nem verisindeki ani değişimler nedeniyle sistemin kontrol edilmesi önerilir. • [sulama] Toprak nemi hedef aralığın altına düşmüştür; vejetatif gelişim evresinde toprak neminin %26-%36 aralığında tutulması gerekmektedir. [2][3] • [gubreleme] Vejetatif gelişim döneminde azot ihtiyacı yüksektir ve damla sulama ile fertigasyon yöntemi tercih edilmelidir. [3] • [risk] Toprak nemi verilerindeki ani değişimler sensör güvenilirliğini şüpheli kılmaktadır, bu durumun doğrulanması önerilir. [3]

**Kullanılan Rehber Kaynakları:** `[1] fao56_sulama_rehberi.md › Bitki Su Tüketimi (ETc) ve Gelişim Evreleri` | `[2] data/crops.py › Vejetatif gelişim` | `[3] domates_rehber.md › Vejetatif gelişim`

---

### 4. Yüksek EC Tuzluluk + Yağışta Gübreleme Erteleme ve Cooldown
- **Senaryo Özeti:** Toprak EC sınıra yakın (2.20 dS/m >= 2.0 dS/m -> %50 gübre azaltımı), 24 saatte 17.6 mm yağış beklentisiyle gübreleme ertelenir ve 4 saat önceki sulama nedeniyle Cooldown devrededir.
- **Çalışma Tarihi:** `2026-12-24 00:52:31`
- **Deterministik Modülün Hesapladığı Doz:** Sulama: Bugün 35.0 mm brüt / 31.5 mm net (175.0 m³) [Üst sınır: 35.0 mm; toplam ihtiyaç 64.0 mm brüt, 2 güne bölünmüş] — Gübre: Toplam 11.08 kg/da (DAP (18-46-0): 2.48 kg/da, Potasyum Sülfat (0-0-50): 4.5 kg/da, Üre (46-0-0): 4.1 kg/da) | Saf N/P2O5/K2O = 2.33/1.14/2.25 kg/da — Kontrol Durumu: Sulama bastırıldı (Cooldown aktif) [Bastırıldı (Cooldown)]; Gübreleme (ERTELENDİ): DAP (18-46-0) 2.48 kg/da, Potasyum Sülfat (0-0-50) 4.5 kg/da, Üre (46-0-0) 4.1 kg/da [Ertelendi]
- **Aktif Güvenlik / Guardrail Uyarıları:**
  - Cooldown aktif: son 'sulama' işleminden bu yana 4.0 saat geçti (kalan 8.0 saat) ve sensör değerlerinde anlamlı eşik değişimi yok; öneri bastırıldı.
  - Toprak EC 2.20 dS/m sınıra yakın: doz %50 azaltıldı.

#### A) Kural Tabanlı Çıktı (`Model: Kural Tabanlı`)
- **Doz Çelişki Kontrolü:** Hayır (Deterministik dozla tam uyumlu, çelişki yok)
- **Rehber / Kaynak Atfı Kontrolü:** Evet (7 rehber kaynağı, 3 atıflı öneri: [1], [2], [3], [4], [5], [6])

**İklim (rule):** Önümüzdeki 24 saatte sıcaklık 15.5-23.5 °C, ortalama nem %86, beklenen yağış 17.6 mm, ET0 3.20 mm/gün. Riskler: 24 saatte 17.6 mm yağış bekleniyor: azot yıkanması riski.. *(Zamanlama: Yağış sonrasında sensör nemi kontrol edilerek karar verilmeli.)*

**Sensör (rule):** Toprak nemi %22.2 (dusuk; evre hedefi %26-%36), trend -2.4 %/gün, kritik seviyeye ~2 saat. Besin/kimya: N dusuk, EC yuksek.

**RAG Rehberlik (rule):** 3 sorgu ile 7 kaynak parçası bulundu; 3 kaynaklı öneri üretildi. • [sulama] Domates - Vejetatif gelişim evresi: süre yaklaşık 35 gün, bitki katsayısı Kc 0.85, hedef toprak nemi %26-%36. [2] - **Çiçeklenme ve Meyve/Dane Dolumu (Orta Dönem)**: Su tüketimi zirveye ulaşır; Kc maksimum değerini alır (domates ve buğdayda ~1.15). [1] • [gubreleme] Domateste dikimde fosfor ağırlıklı taban gübresi, vejetatif dönemde azot, meyve döneminde potasyum ağırlıklı gübreleme yapılır. [5] EC bitkinin tolerans sınırını aştığında gübreleme durdurulmalı ve yıkama sulaması yapılmalıdır. [4] • [risk] İyi drenajlı toprak yönetimi ve azot yıkanmasının önlenmesi sürdürülebilir tarımın temelidir. [6] Aşırı azot, yaprak gelişimini artırıp meyve tutumunu azaltır. [3]

**Kullanılan Rehber Kaynakları:** `[1] fao56_sulama_rehberi.md › Bitki Su Tüketimi (ETc) ve Gelişim Evreleri` | `[2] data/crops.py › Vejetatif gelişim` | `[3] domates_rehber.md › Vejetatif gelişim` | `[4] seed:tuzluluk › Tuzluluk ve EC yönetimi` | `[5] seed:gubreleme › Domates besin yönetimi` | `[6] genel_agronomi_ilkeleri.txt › Metin` | `[7] domates_iklim_stresi_sorun_giderme.json › Domateste Meyve Çatlaması ve Hasat Öncesi Sulama Yönetimi`

#### B) LLM Çıktısı (`Model: google/gemini-3.1-flash-lite`)
- **Doz Çelişki Kontrolü:** Hayır (Deterministik dozla tam uyumlu, çelişki yok)
- **Rehber / Kaynak Atfı Kontrolü:** Evet (7 rehber kaynağı, 3 atıflı öneri: [2], [3], [4], [5], [6])

**İklim (llm):** Domates bitkisinin gelişim evresinde, %86 gibi yüksek nem oranı ve 17.6 mm beklenen yağış miktarı, toprakta su doygunluğuna ve azot yıkanmasına yol açabilir. Mevcut hava koşulları bitki su tüketimini baskılayarak kök bölgesinde stres riski oluşturmaktadır. *(Zamanlama: Yağışın etkisini yitirmesini takiben toprak nem sensörü verileri kontrol edilmeli; toprak kapasitesi uygunsa sulama planlanmalıdır.)*

**Sensör (llm):** Domates bitkisinin gelişim evresinde toprak nemi kritik seviyeye yaklaşmış olup acil sulama gerekmektedir. Azot seviyesi düşük seyretmekte ve EC değeri bitki gelişimi için önerilen sınırın üzerinde bulunmaktadır. Notlar: Olası neden: Toprak nemindeki hızlı düşüş nedeniyle sulama sisteminin yetersiz kalması.; Olası neden: EC değerinin yüksek olması, toprakta biriken tuzların bitki alımını zorlaştırdığını göstermektedir.; Olası neden: Azot eksikliği, bitkinin gelişim dönemindeki yüksek besin ihtiyacını karşılayamamış olabilir.; Olası neden: Sulama suyunun veya önceki gübrelemelerin toprakta tuz birikimine yol açması.

**RAG Rehberlik (llm):** Domatesin vejetatif gelişim evresinde yüksek nem ve yağış beklentisi, azot yıkanması ve kök sağlığı açısından risk oluşturmaktadır. Toprak EC değerinin yüksek olması nedeniyle gübreleme yönetimi gözden geçirilmeli ve toprak nemi hedeflenen aralıkta tutulmalıdır. • [sulama] Vejetatif gelişim evresinde toprak nemi %26-36 aralığında tutulmalıdır; ancak yoğun yağış beklentisi nedeniyle sulama dozu net ihtiyacı aşmamalıdır. [2][3][6] • [gubreleme] Vejetatif dönemde azot ağırlıklı gübreleme tercih edilmelidir, ancak toprak EC değeri bitki tolerans sınırını aştığında gübreleme durdurulmalı ve yıkama sulaması yapılmalıdır. [2][4][5] • [risk] Beklenen yoğun yağış azot yıkanmasına, yüksek nem oranı ise mantari hastalıkların gelişmesine ve köklerde oksijen yetersizliğine yol açabilir. [6]

**Kullanılan Rehber Kaynakları:** `[1] fao56_sulama_rehberi.md › Bitki Su Tüketimi (ETc) ve Gelişim Evreleri` | `[2] data/crops.py › Vejetatif gelişim` | `[3] domates_rehber.md › Vejetatif gelişim` | `[4] seed:tuzluluk › Tuzluluk ve EC yönetimi` | `[5] seed:gubreleme › Domates besin yönetimi` | `[6] genel_agronomi_ilkeleri.txt › Metin` | `[7] domates_iklim_stresi_sorun_giderme.json › Domateste Meyve Çatlaması ve Hasat Öncesi Sulama Yönetimi`
