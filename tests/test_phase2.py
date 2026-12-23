"""FAZ 2 testleri: hesaplayıcı (bağımlılıksız) + RAG (langchain/chroma kuruluysa).

Çalıştırma: proje kökünden `python -m pytest tests -q`
RAG testleri ağ gerektirmez (HashEmbeddings + geçici Chroma dizini).
"""
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import calculator as calc
from tools.calculator import DailyClimate, SoilProperties


# ----------------------------------------------------------------------------
# Hesaplayıcı
# ----------------------------------------------------------------------------
def test_extraterrestrial_radiation_fao_example8():
    # FAO-56 Örnek 8: 20°G, 3 Eylül (J=246) -> Ra = 32.2 MJ/m²/gün
    assert calc.extraterrestrial_radiation(-20, 246) == pytest.approx(32.2, abs=0.2)


def test_penman_monteith_fao_example18():
    # FAO-56 Örnek 18 (Brüksel, 6 Temmuz): ET0 = 3.9 mm/gün
    et0 = calc.et0_penman_monteith(
        t_min=12.3, t_max=21.5, wind_2m=calc.wind_speed_2m(10 / 3.6, 10), latitude_deg=50.8,
        day_of_year=187, elevation_m=100, rh_min=63, rh_max=84, sunshine_hours=9.25)
    assert et0 == pytest.approx(3.9, abs=0.1)


def test_hargreaves_reasonable_and_etc():
    et0 = calc.et0_hargreaves(18, 32, 40.2, 196)   # Bursa, temmuz
    assert 4.0 < et0 < 8.0
    assert calc.crop_et(et0, "domates", "ciceklenme") == pytest.approx(1.15 * et0)
    assert calc.crop_et(et0, "bugday", "hasat") < calc.crop_et(et0, "bugday", "ciceklenme")


def test_type_safety():
    with pytest.raises(TypeError):
        calc.et0_hargreaves("18", 30, 40, 200)
    with pytest.raises(TypeError):
        calc.crop_et(True, "domates", "gelisim")
    with pytest.raises(ValueError):
        calc.irrigation_requirement("domates", "gelisim", moisture_pct=-5, et0_mm=5)
    with pytest.raises(ValueError):
        calc.et0_hargreaves(30, 20, 40, 200)        # tmax < tmin
    with pytest.raises(KeyError):
        calc.crop_et(5, "domates", "yok")
    with pytest.raises(ValueError):
        SoilProperties(field_capacity_pct=10, wilting_point_pct=20)


def test_taw_raw_and_depletion():
    soil = SoilProperties(38, 8)
    taw = calc.total_available_water(soil, 0.5)
    assert taw == pytest.approx(150.0)
    assert calc.readily_available_water(taw, 0.4) == pytest.approx(60.0)
    assert calc.depletion_from_moisture(38, soil, 0.5) == 0
    assert calc.depletion_from_moisture(28, soil, 0.5) == pytest.approx(50.0)
    assert calc.depletion_from_moisture(2, soil, 0.5) == pytest.approx(taw)   # TAW'a kırpılır
    assert calc.water_stress_coefficient(30, 150, 60) == 1.0
    assert calc.water_stress_coefficient(105, 150, 60) == pytest.approx(0.5)


def test_irrigation_requirement_logic():
    dry = calc.irrigation_requirement("domates", "ciceklenme", moisture_pct=22, et0_mm=6, efficiency=0.9, area_da=5)
    assert dry.irrigate and dry.net_mm > 0
    assert dry.gross_mm == pytest.approx(dry.net_mm / 0.9, rel=1e-3)
    assert dry.total_volume_m3 == pytest.approx(dry.volume_m3_per_da * 5, rel=1e-3)
    assert dry.predicted_moisture_pct < 22 and dry.reasons

    wet = calc.irrigation_requirement("domates", "ciceklenme", moisture_pct=37, et0_mm=3)
    assert not wet.irrigate and wet.net_mm == 0

    rainy = calc.irrigation_requirement("domates", "ciceklenme", moisture_pct=22, et0_mm=6, rain_forecast_mm=25)
    assert rainy.net_mm <= dry.net_mm
    assert rainy.split_application is not None and dry.split_application is not None
    assert rainy.split_application["total_required_net_mm"] < dry.split_application["total_required_net_mm"]

    # Tek seferlik üst sınırın altındaki durumda yağış doğrudan net dozu azaltır
    dry_light = calc.irrigation_requirement("domates", "ekim", moisture_pct=27, et0_mm=6)
    rainy_light = calc.irrigation_requirement("domates", "ekim", moisture_pct=27, et0_mm=6, rain_forecast_mm=5)
    assert dry_light.split_application is None and rainy_light.split_application is None
    assert rainy_light.net_mm < dry_light.net_mm


def test_irrigation_single_application_cap_and_split():
    # Aşırı kurak domates çiçeklenme: tek seferlik 35 mm brüt sınırı aşılır ve bölünmüş uygulama döner
    extreme_tomato = calc.irrigation_requirement(
        "domates", "ciceklenme", moisture_pct=10, et0_mm=8, efficiency=0.9, area_da=4
    )
    assert extreme_tomato.irrigate
    assert extreme_tomato.gross_mm == pytest.approx(35.0)
    assert extreme_tomato.net_mm == pytest.approx(31.5)
    assert extreme_tomato.total_volume_m3 == pytest.approx(35.0 * 4)
    split = extreme_tomato.split_application
    assert split is not None and split["capped"] is True
    assert split["max_single_gross_mm"] == pytest.approx(35.0)
    assert split["total_required_gross_mm"] > 35.0
    assert split["remaining_gross_mm"] == pytest.approx(split["total_required_gross_mm"] - 35.0, abs=0.02)
    assert split["remaining_net_mm"] == pytest.approx(split["total_required_net_mm"] - 31.5, abs=0.02)
    assert split["recommended_split_days"] >= 2
    assert split["remaining_applications"] == split["recommended_split_days"] - 1
    assert any("üst sınır" in r.lower() or "bölün" in r.lower() for r in extreme_tomato.reasons)

    # Aşırı kurak buğday başaklanma: tek seferlik 40 mm brüt sınırı uygulanır
    extreme_wheat = calc.irrigation_requirement("bugday", "ciceklenme", moisture_pct=12, et0_mm=7, efficiency=0.8)
    assert extreme_wheat.irrigate
    assert extreme_wheat.gross_mm == pytest.approx(40.0)
    assert extreme_wheat.net_mm == pytest.approx(32.0)
    assert extreme_wheat.split_application is not None
    assert extreme_wheat.split_application["max_single_gross_mm"] == pytest.approx(40.0)
    assert extreme_wheat.split_application["recommended_split_days"] >= 2

    # Kumlu / düşük su tutma kapasiteli toprakta tek seferlik sınır daha düşüktür
    sandy = SoilProperties(field_capacity_pct=18.0, wilting_point_pct=6.0)
    sandy_cap = calc.max_single_irrigation_gross_mm("domates", sandy)
    assert sandy_cap < 35.0
    sandy_plan = calc.irrigation_requirement("domates", "ciceklenme", moisture_pct=8, et0_mm=6, soil=sandy)
    assert sandy_plan.gross_mm == pytest.approx(sandy_cap)
    assert sandy_plan.split_application is not None
    assert sandy_plan.split_application["max_single_gross_mm"] == pytest.approx(sandy_cap)


def test_water_balance_conservation():
    climate = [DailyClimate(et0_mm=6.0) for _ in range(10)] + [DailyClimate(et0_mm=2.0, rain_mm=80)]
    # buğday başaklanma: Zr=1.2 m -> TAW=360 mm, RAW=198 mm; 190 mm'den başlayınca 2. gün RAW aşılır
    days = calc.simulate_water_balance("bugday", "ciceklenme", climate, initial_depletion_mm=190)
    assert len(days) == 11
    for d in days:
        # Dr_end = Dr_start - Peff - I + ETc + DP (kırpma sınırları içinde)
        expected = d.depletion_start_mm - d.effective_rain_mm - d.irrigation_mm + d.etc_adj_mm + d.deep_percolation_mm
        assert d.depletion_end_mm == pytest.approx(expected, abs=0.01)
    assert any(d.irrigation_mm > 0 for d in days)     # otomatik sulama tetiklendi
    assert all(d.ks == 1.0 for d in days)             # sulama sonrası stres yok
    assert days[-1].deep_percolation_mm > 0          # aşırı yağış drenaja gider
    no_irr = calc.simulate_water_balance("bugday", "ciceklenme", climate[:10], 190, auto_irrigate=False)
    assert no_irr[-1].ks < 1.0                        # sulamasız stres oluşur


def test_fertilizer_plan():
    low = calc.fertilizer_plan("domates", "ciceklenme", 10, 5, 50, ec_ds_m=1.0, ph=6.5)
    high = calc.fertilizer_plan("domates", "ciceklenme", 80, 45, 330, ec_ds_m=1.0, ph=6.5)
    assert low.nutrients_kg_da["K2O"] > high.nutrients_kg_da["K2O"]
    # ürün dönüşüm tutarlılığı
    assert low.products_kg_da["DAP (18-46-0)"] * 0.46 == pytest.approx(low.nutrients_kg_da["P2O5"], abs=0.02)
    assert low.products_kg_da["Potasyum Sülfat (0-0-50)"] * 0.5 == pytest.approx(low.nutrients_kg_da["K2O"], abs=0.02)

    salty = calc.fertilizer_plan("domates", "ciceklenme", 10, 5, 50, ec_ds_m=3.0, ph=6.5)
    assert salty.products_kg_da == {} and any("EC" in w for w in salty.warnings)

    alkaline = calc.fertilizer_plan("bugday", "gelisim", 10, 10, 100, ec_ds_m=1.0, ph=8.0, splits=2)
    assert "Amonyum Sülfat (21-0-0)" in alkaline.products_kg_da
    name = "Amonyum Sülfat (21-0-0)"
    assert alkaline.per_application_kg_da[name] == pytest.approx(alkaline.products_kg_da[name] / 2, abs=0.01)
    with pytest.raises(ValueError):
        calc.fertilizer_plan("bugday", "gelisim", 10, 10, 100, 1.0, 7.0, splits=0)


def test_fertilizer_single_application_cap_and_split():
    # Besince tamamen fakir toprakta yüksek azot dozu (12 kg/da N > 8 kg/da sınır) tek seferde verilmez
    high_n_wheat = calc.fertilizer_plan("bugday", "gelisim", 0, 0, 0, ec_ds_m=1.0, ph=7.0, splits=1)
    assert high_n_wheat.splits == 2
    assert high_n_wheat.split_application is not None and high_n_wheat.split_application["capped"] is True
    assert high_n_wheat.split_application["requested_splits"] == 1
    assert high_n_wheat.split_application["recommended_splits"] == 2
    assert high_n_wheat.split_application["remaining_applications"] == 1
    assert high_n_wheat.split_application["per_application_nutrients_kg_da"]["N"] <= 8.0
    urea = high_n_wheat.products_kg_da["Üre (46-0-0)"]
    assert high_n_wheat.per_application_kg_da["Üre (46-0-0)"] == pytest.approx(urea / 2, abs=0.01)
    assert any("üst sınır" in w.lower() and "bölün" in w.lower() for w in high_n_wheat.warnings)

    # Aynı ihtiyaç zaten splits=2 ile istendiğinde ek bölünme uyarısı oluşmaz
    already_split = calc.fertilizer_plan("bugday", "gelisim", 0, 0, 0, ec_ds_m=1.0, ph=7.0, splits=2)
    assert already_split.splits == 2
    assert already_split.split_application is None

    # Domates çiçeklenmede aşırı fakir toprak: K2O ve toplam NPK üst sınırı aşılır
    high_tomato = calc.fertilizer_plan("domates", "ciceklenme", 0, 0, 0, ec_ds_m=1.0, ph=6.5, splits=1)
    assert high_tomato.splits >= 2
    assert high_tomato.split_application is not None and high_tomato.split_application["capped"] is True
    per_nutrients = high_tomato.split_application["per_application_nutrients_kg_da"]
    assert per_nutrients["K2O"] <= 8.0
    assert sum(per_nutrients.values()) <= 15.0 + 0.05
    assert any("üst sınır" in w.lower() for w in high_tomato.warnings)

    # EC sınırı aşıldığında gübreleme durdurulur ve bölünmüş uygulama tetiklenmez
    stopped = calc.fertilizer_plan("domates", "ciceklenme", 0, 0, 0, ec_ds_m=3.0, ph=6.5, splits=1)
    assert stopped.products_kg_da == {}
    assert stopped.split_application is None


# ----------------------------------------------------------------------------
# RAG
# ----------------------------------------------------------------------------
@pytest.fixture
def rag_mod():
    pytest.importorskip("langchain_chroma")
    pytest.importorskip("langchain_text_splitters")
    from rag import vector_store
    return vector_store


@pytest.fixture
def guide_dir(tmp_path):
    d = tmp_path / "data" / "guides"
    d.mkdir(parents=True)
    for name in ("bugday_rehber.md", "domates_rehber.md"):
        shutil.copy(ROOT / "data" / "guides" / name, d / name)
    return tmp_path / "data"


def _store(rag_mod, tmp_path, data_dir, name="test"):
    return rag_mod.AgriVectorStore(persist_directory=tmp_path / "db", collection_name=name,
                                   embeddings=rag_mod.HashEmbeddings(), data_dir=data_dir)


def test_hash_embeddings_deterministic(rag_mod):
    e = rag_mod.HashEmbeddings(dim=256)
    a, b = e.embed_query("Buğday sulama"), e.embed_query("bugday SULAMA")
    assert a == b                                     # Türkçe katlama + büyük/küçük harf
    assert sum(x * x for x in a) == pytest.approx(1.0)


def test_index_search_with_citations(rag_mod, tmp_path, guide_dir):
    vs = _store(rag_mod, tmp_path, guide_dir)
    stats = vs.index(include_crop_table=False)
    assert stats.files == 2 and stats.chunks_added > 0 and not stats.used_seed

    resp = vs.search("domates çiçeklenme döneminde düzensiz sulama çiçek dökümü", k=4, crop="domates")
    assert resp.has_evidence
    assert all(e.crop in ("domates", "genel") for e in resp.evidences)
    assert resp.evidences[0].source == "domates_rehber.md"
    assert resp.citations()[0].startswith("[1] domates_rehber.md")
    assert "[1]" in resp.context()
    assert [e.ref for e in resp.evidences] == list(range(1, len(resp.evidences) + 1))

    wheat = vs.search("buğday başaklanma su stresi", k=3)
    assert any(e.crop == "bugday" for e in wheat.evidences)

    ans = vs.answer("Domates çiçeklenme döneminde sulama", crop="domates")
    assert "[" in ans.text and ans.citations


def test_index_idempotent_and_prune(rag_mod, tmp_path, guide_dir):
    vs = _store(rag_mod, tmp_path, guide_dir, "prune")
    first = vs.index()
    n = vs.count()
    again = vs.index()
    assert again.chunks_added == 0 and vs.count() == n == first.chunks_total

    extra = guide_dir / "genel_not.txt"
    extra.write_text("Gece sulaması mantar hastalığı riskini artırabilir.", encoding="utf-8")
    assert vs.index().chunks_added >= 1 and vs.count() > n
    extra.unlink()
    assert vs.index().chunks_removed >= 1 and vs.count() == n


def test_seed_fallback_when_no_documents(rag_mod, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    vs = _store(rag_mod, tmp_path, empty, "seed")
    stats = vs.index()
    assert stats.used_seed and vs.count() > 0
    resp = vs.search("RAW kolay alınabilir su tükenme", k=3)
    assert resp.has_evidence and any(e.source.startswith("seed:") for e in resp.evidences)
    crop_rows = vs.search("Domates çiçeklenme Kc hedef toprak nemi", k=5, crop="domates")
    assert any(e.source == "data/crops.py" for e in crop_rows.evidences)


def test_empty_store_and_bad_query(rag_mod, tmp_path, guide_dir):
    vs = _store(rag_mod, tmp_path, guide_dir, "empty")
    assert not vs.search("herhangi bir soru").has_evidence
    with pytest.raises(ValueError):
        vs.search("   ")
