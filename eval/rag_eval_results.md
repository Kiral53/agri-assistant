# RAG Getirme (Retrieval) Değerlendirme Raporu

- **Çalışma Tarihi:** `2026-12-23 23:56:30`
- **Soru Seti:** `eval\rag_eval_questions.json` (**28 soru**)
- **Bilgi Tabanı:** `data/guides/` (8 rehber dosyası) | **Ürün Filtresi:** Açık (`crop` + `genel`)

## 1. Embedding Karşılaştırma Özeti

| Embedding Yaklaşımı | Model Kimliği | Durum | İndeks (Parça) | Doğru @1 | Hit@1 (%) | Doğru @3 | Hit@3 (%) | Başarısız (@3) |
|---|---|---|---|---|---|---|---|---|
| **HashEmbeddings (Çevrimdışı N-Gram)** | `hash1024` | Çalıştı | 59 | 27 / 28 | **%96.4** | 27 / 28 | **%96.4** | 1 |
| **Anlamsal (paraphrase-multilingual-MiniLM-L12-v2)** | `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` | Çalıştı | 59 | 21 / 28 | **%75.0** | 26 / 28 | **%92.9** | 2 |

### Kısa Karşılaştırma Yorumu
- **Hit@1 farkı (`Anlamsal (paraphrase-multilingual-MiniLM-L12-v2)` − `HashEmbeddings (Çevrimdışı N-Gram)`):** `-21.4` puan (`21/28` vs `27/28`).
- **Hit@3 farkı (`Anlamsal (paraphrase-multilingual-MiniLM-L12-v2)` − `HashEmbeddings (Çevrimdışı N-Gram)`):** `-3.6` puan (`26/28` vs `27/28`).

## 2. Başarısız Olan Soruların Detayı

### HashEmbeddings (Çevrimdışı N-Gram) (`hash1024`)
- **Hit@3 dışında kalan (tamamen kaçırılan) sorular (1 adet):** `Q05`

| ID | Soru | Beklenen Kaynak › Bölüm | Getirilen İlk 3 Parça |
|---|---|---|---|
| `Q05` | Toprakta aşırı tuzluluk çıktı, gübrelemeyi kesip tuzu kök bölgesinden aşağı yıkamak için ne yapmalıyım? | ec_tuzluluk_ph_yonetimi.json › Yıkama Sulaması (Leaching Fraction) Uygulaması veya ec_tuzluluk_ph_yonetimi.json › Fertigasyon Durdurma ve Doz Azaltma Eşikleri | #1 fertigasyon_ve_besin_yonetimi.md › Su ve Besin Etkileşimi (0.28); #2 fertigasyon_ve_besin_yonetimi.md › Yoğun Yağış Öngörüsünde Gübreleme Ertelemesi (0.27); #3 bugday_rehber.md › Ekim ve çıkış (0.26) |

- **Hit@1 kaçırılıp Hit@2–3 içinde yakalanan sorular (0 adet):** Yok.

### Anlamsal (paraphrase-multilingual-MiniLM-L12-v2) (`sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`)
- **Hit@3 dışında kalan (tamamen kaçırılan) sorular (2 adet):** `Q05`, `Q19`

| ID | Soru | Beklenen Kaynak › Bölüm | Getirilen İlk 3 Parça |
|---|---|---|---|
| `Q05` | Toprakta aşırı tuzluluk çıktı, gübrelemeyi kesip tuzu kök bölgesinden aşağı yıkamak için ne yapmalıyım? | ec_tuzluluk_ph_yonetimi.json › Yıkama Sulaması (Leaching Fraction) Uygulaması veya ec_tuzluluk_ph_yonetimi.json › Fertigasyon Durdurma ve Doz Azaltma Eşikleri | #1 domates_iklim_stresi_sorun_giderme.json › Domateste Çiçek Ucu Çürüklüğü (Kalsiyum ve Nem Dengesizliği) (0.65); #2 fertigasyon_ve_besin_yonetimi.md › Su ve Besin Etkileşimi (0.62); #3 fertigasyon_ve_besin_yonetimi.md › Damla Sulama ile Fertigasyon İlkeleri (0.61) |
| `Q19` | Buğdayı biçerdöverle hasat etmek için dane nemi yüzde kaç olmalı, hasat öncesi geç sulama zarar verir mi? | bugday_rehber.md › Olgunlaşma ve hasat | #1 bugday_iklim_stresi_sorun_giderme.txt › Metin (0.69); #2 fertigasyon_ve_besin_yonetimi.md › Yoğun Yağış Öngörüsünde Gübreleme Ertelemesi (0.68); #3 bugday_rehber.md › Kardeşlenme ve sapa kalkma (0.67) |

- **Hit@1 kaçırılıp Hit@2–3 içinde yakalanan sorular (5 adet):** `Q01` (sıra #2), `Q04` (sıra #3), `Q11` (sıra #2), `Q14` (sıra #2), `Q28` (sıra #2)

| ID | Doğru Sıra | Soru | #1 Sıradaki Yanlış Parça | Beklenen Kaynak › Bölüm |
|---|---|---|---|---|
| `Q01` | #2 | Hasada yakın domatesler çatlıyor, sulamayı nasıl ayarlamalıyım? | domates_iklim_stresi_sorun_giderme.json › Domateste Çiçek Ucu Çürüklüğü (Kalsiyum ve Nem Dengesizliği) (0.66) | domates_iklim_stresi_sorun_giderme.json › Domateste Meyve Çatlaması ve Hasat Öncesi Sulama Yönetimi veya domates_rehber.md › Hasat dönemi |
| `Q04` | #3 | Domates fidelerinin alt yapraklarında sararma başladı, hangi besin eksik olabilir? | domates_iklim_stresi_sorun_giderme.json › Domateste Çiçek Ucu Çürüklüğü (Kalsiyum ve Nem Dengesizliği) (0.57) | domates_rehber.md › Sorun giderme |
| `Q11` | #2 | Domateste gelişim döneminde aşırı azot verirsek yaprak ve meyve tutumunu nasıl etkiler? | domates_iklim_stresi_sorun_giderme.json › Domateste Meyve Çatlaması ve Hasat Öncesi Sulama Yönetimi (0.72) | domates_rehber.md › Vejetatif gelişim veya fertigasyon_ve_besin_yonetimi.md › Bölünmüş Azot Uygulaması ve Evre Planlaması |
| `Q14` | #2 | Buğday ekiminde tohum yatağı nemi nasıl tutulmalı ve ekimle birlikte hangi taban gübresi verilir? | bugday_iklim_stresi_sorun_giderme.txt › Metin (0.57) | bugday_rehber.md › Ekim ve çıkış |
| `Q28` | #2 | Tarladaki toprak nem sensörü sabahtan beri hiç değişmeden aynı sayıyı gösteriyor, cihaza güvenip yüksek hacimli suyu açayım mı? | genel_agronomi_ilkeleri.txt › Metin (0.64) | genel_agronomi_ilkeleri.txt › Metin (donmuş/şüpheli sensör) |
