"""FAZ 5 birim testleri: Sabit Takvim vs Akıllı Ajan Simülasyonu ve Arayüz Denetleyicisi (`app/`).

Çalıştırma: proje kökünden `python -m pytest tests -q`
"""
import ast
import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.controller import DashboardController, build_weather_service
from workflow.benchmark import (
    BenchmarkResult,
    ComparisonSummary,
    FixedScheduleConfig,
    SUMMARY_12_CLIMATES,
    SUMMARY_12_CROPS,
    SUMMARY_12_STAGES,
    StrategyMetrics,
    WeatherScenarioDay,
    _water_per_target_day,
    build_weather_sequence,
    render_summary_12_markdown,
    run_benchmark,
    run_summary_12,
)
from workflow.cooldown import CooldownConfig


# ----------------------------------------------------------------------------
# 1. Sabit Takvim vs Akıllı Ajan Karşılaştırma Simülasyonu
# ----------------------------------------------------------------------------
def test_benchmark_rainy_scenario_agent_uses_less_water_and_fertilizer():
    # Sürekli yağışlı senaryoda sabit takvim körü körüne sulama/gübreleme yaparken,
    # akıllı ajan yağışı hesaba katıp sulamayı atlar ve yoğun yağışta gübreyi erteler.
    rainy_days = [
        WeatherScenarioDay("Kuvvetli yağış", base_temp=18.0, amp=3.5, humidity=88.0, wind_ms=3.5, rain_3h_mm=3.0)
        for _ in range(12)
    ]
    sched = FixedScheduleConfig(
        irrigation_interval_days=2,
        irrigation_gross_mm=30.0,
        fertilization_interval_days=4,
        fertilizer_npk_kg_da=(3.0, 2.0, 4.0),
    )
    res = run_benchmark(
        crop="domates",
        stage="ciceklenme",
        days=12,
        area_da=5.0,
        weather_sequence=rainy_days,
        fixed_schedule=sched,
        initial_moisture=34.0,
        seed=11,
    )

    # Tek işaret kuralı: fark = ajan - takvim -> bu senaryoda su/gübre farkları NEGATİF olmalı
    assert res.fixed_calendar.irrigation_count == 6
    assert res.smart.total_water_gross_mm < res.fixed_calendar.total_water_gross_mm
    assert res.summary.water_diff_mm < 0 and res.summary.water_diff_m3 < 0
    assert res.summary.water_diff_mm == pytest.approx(
        res.smart.total_water_gross_mm - res.fixed_calendar.total_water_gross_mm, abs=0.01
    )
    assert res.summary.water_diff_pct < -50.0
    # Eski adlar (işaret = takvim - ajan) yalnızca geriye uyumluluk içindir
    assert res.summary.water_saved_mm == pytest.approx(-res.summary.water_diff_mm)

    # Yoğun yağışta (24 mm/gün >= 15 mm) ajan gübreyi erteler, sabit takvim 3 kez uygular
    assert res.smart.fertilization_count == 0
    assert res.fixed_calendar.fertilization_count == 3
    assert res.summary.fertilizer_diff_kg_da < 0
    assert res.smart.drained_water_pct <= res.fixed_calendar.drained_water_pct
    assert res.summary.differing_decision_days > 0


def test_benchmark_deterministic_and_outputs_for_both_crops():
    r1 = run_benchmark(crop="domates", stage="ciceklenme", days=14, area_da=4.0, climate_profile="degisken", seed=21)
    r2 = run_benchmark(crop="domates", stage="ciceklenme", days=14, area_da=4.0, climate_profile="degisken", seed=21)

    # Aynı tohum ile tamamen deterministik sonuç
    assert r1.smart == r2.smart
    assert r1.fixed_calendar == r2.fixed_calendar
    assert r1.summary == r2.summary
    assert len(r1.daily) == 14
    assert r1.smart.total_water_m3 == pytest.approx(r1.smart.total_water_gross_mm * 4.0, abs=0.05)

    # Tablo, grafik serisi, SVG ve Markdown çıktıları eksiksiz üretilir
    summary_rows = r1.to_summary_rows()
    daily_rows = r1.to_daily_rows()
    series = r1.to_chart_series()
    svg = r1.to_svg_moisture_chart()
    md = r1.to_markdown()

    assert len(summary_rows) >= 10
    assert all(tuple(r.keys()) == r1.COLUMNS for r in summary_rows)
    assert len(daily_rows) == 14
    assert set(series.keys()) == {"moisture", "cumulative_water", "cumulative_fertilizer", "daily_water"}
    assert len(series["moisture"]) == 14
    assert svg.startswith("<svg") and "<polyline" in svg
    assert "Özet Kıyaslama Tablosu" in md and "Günlük Toprak Nemi" in md

    # Buğday kurak senaryo testi
    wheat = run_benchmark(crop="bugday", stage="ciceklenme", days=10, area_da=20.0, climate_profile="kurak", seed=5)
    assert wheat.crop == "bugday" and len(wheat.daily) == 10
    assert wheat.smart.irrigation_count >= 1


def test_benchmark_validation_errors():
    with pytest.raises(ValueError):
        run_benchmark(days=0)
    with pytest.raises(ValueError):
        run_benchmark(area_da=-2.0)
    with pytest.raises(ValueError):
        FixedScheduleConfig(irrigation_interval_days=0)
    with pytest.raises(KeyError):
        build_weather_sequence(5, profile="bilinmeyen")


def _synthetic_result(agent_more: bool) -> BenchmarkResult:
    """Ajanın takvimden FAZLA kullandığı (veya az kullandığı) deterministik sentetik sonuç."""
    hi, lo = (120.0, 84.0) if agent_more else (84.0, 120.0)
    smart = StrategyMetrics(
        name="Akıllı Ajan", total_water_gross_mm=hi, total_water_m3=hi * 5, irrigation_count=5,
        total_commercial_fertilizer_kg_da=10.0 if agent_more else 4.0,
        total_commercial_fertilizer_kg=50.0 if agent_more else 20.0,
        total_nutrients_kg_da={"N": 4.0, "P2O5": 2.0, "K2O": 3.0},
        fertilization_count=4 if agent_more else 1,
        in_target_range_days=8 if agent_more else 12, critical_stress_days=3 if agent_more else 0,
        moisture_deviation_pct_days=9.0 if agent_more else 1.0, drained_water_pct=2.0 if agent_more else 0.5,
    )
    cal = StrategyMetrics(
        name="Sabit Takvim", total_water_gross_mm=lo, total_water_m3=lo * 5, irrigation_count=4,
        total_commercial_fertilizer_kg_da=7.0, total_commercial_fertilizer_kg=35.0,
        total_nutrients_kg_da={"N": 3.0, "P2O5": 2.0, "K2O": 3.0}, fertilization_count=3,
        in_target_range_days=10, critical_stress_days=1, moisture_deviation_pct_days=4.0, drained_water_pct=1.0,
    )
    summary = ComparisonSummary(
        water_diff_mm=round(hi - lo, 2), water_diff_m3=round((hi - lo) * 5, 2),
        water_diff_pct=round((hi - lo) / lo * 100, 1),
        fertilizer_diff_kg_da=round(smart.total_commercial_fertilizer_kg_da - 7.0, 2),
        fertilizer_diff_kg=round(smart.total_commercial_fertilizer_kg - 35.0, 2),
        fertilizer_diff_pct=round((smart.total_commercial_fertilizer_kg_da - 7.0) / 7.0 * 100, 1),
        critical_stress_days_diff=smart.critical_stress_days - 1,
        target_days_diff=smart.in_target_range_days - 10,
        deviation_diff_pct_days=round(smart.moisture_deviation_pct_days - 4.0, 2),
        drainage_diff_pct_pts=round(smart.drained_water_pct - 1.0, 2),
        differing_decision_days=6,
    )
    return BenchmarkResult(
        crop="domates", crop_name="Domates", stage="ciceklenme", stage_name="Çiçeklenme", area_da=5.0, days=14,
        climate_profile="kurak", smart=smart, fixed_calendar=cal, summary=summary, daily=[],
        fixed_schedule=FixedScheduleConfig.for_crop("domates", "ciceklenme"),
    )


def test_summary_rows_single_sign_convention_and_honest_direction():
    col_diff, col_comment = "Fark (Ajan - Takvim)", "Yön / Yorum"

    # Ajan FAZLA harcadığında: pozitif fark + dürüst yorum, olumsuz metrikler açıkça "olumsuz"
    more = {r["Metrik"]: r for r in _synthetic_result(agent_more=True).to_summary_rows()}
    water = more["Toplam Sulama Suyu (brüt mm)"]
    assert water[col_diff].startswith("+36.0 mm") and water[col_comment] == "Ajan daha fazla su kullandı"
    fert = more["Toplam Ticari Gübre (kg/da)"]
    assert fert[col_diff].startswith("+3.00 kg/da") and fert[col_comment] == "Ajan daha fazla gübre kullandı"
    assert more["Saf Besin Toplamı (N / P2O5 / K2O kg/da)"][col_diff] == "+1.0 / +0.0 / +0.0"
    stress = more["Kritik Su Stresi Günü"]
    assert stress[col_diff] == "+2 gün" and "olumsuz" in stress[col_comment]
    target = more["Hedef Nem Aralığında Kalınan Gün"]
    assert target[col_diff] == "-2 gün" and "olumsuz" in target[col_comment]
    assert "olumsuz" in more["Derine Sızma / Drenaj Kaybı (%)"][col_comment]

    # Ajan AZ harcadığında: negatif fark, aynı işaret kuralı
    less = {r["Metrik"]: r for r in _synthetic_result(agent_more=False).to_summary_rows()}
    water = less["Toplam Sulama Suyu (brüt mm)"]
    assert water[col_diff].startswith("-36.0 mm") and water[col_comment] == "Ajan daha az su kullandı"
    assert less["Kritik Su Stresi Günü"][col_diff] == "-1 gün" and "olumlu" in less["Kritik Su Stresi Günü"][col_comment]
    assert less["Hedef Nem Aralığında Kalınan Gün"][col_diff] == "+2 gün"
    assert "olumlu" in less["Hedef Nem Aralığında Kalınan Gün"][col_comment]

    # Eski "avantaj/tasarruf" dili tablolarda ve raporda kalmamalı
    for res in (_synthetic_result(True), _synthetic_result(False)):
        text = (res.to_markdown() + str(res.to_summary_rows())).lower()
        assert "avantaj" not in text and "tasarruf" not in text
        assert "fark (ajan - takvim)" in text and "yön / yorum" in text


def test_summary_diffs_equal_agent_minus_calendar_on_real_run():
    res = run_benchmark(crop="domates", stage="ciceklenme", days=14, area_da=4.0, climate_profile="kurak", seed=9)
    sm, a, c = res.summary, res.smart, res.fixed_calendar
    assert sm.water_diff_mm == pytest.approx(a.total_water_gross_mm - c.total_water_gross_mm, abs=0.01)
    assert sm.fertilizer_diff_kg_da == pytest.approx(
        a.total_commercial_fertilizer_kg_da - c.total_commercial_fertilizer_kg_da, abs=0.01
    )
    assert sm.critical_stress_days_diff == a.critical_stress_days - c.critical_stress_days
    assert sm.target_days_diff == a.in_target_range_days - c.in_target_range_days
    assert sm.drainage_diff_pct_pts == pytest.approx(a.drained_water_pct - c.drained_water_pct, abs=0.01)
    # Yorum sütunu işaretle çelişmemeli
    row = res.to_summary_rows()[0]
    if sm.water_diff_mm > 0.05:
        assert row["Yön / Yorum"] == "Ajan daha fazla su kullandı"
    elif sm.water_diff_mm < -0.05:
        assert row["Yön / Yorum"] == "Ajan daha az su kullandı"
    else:
        assert row["Yön / Yorum"] == "Fark yok"


def test_fixed_schedule_is_fao56_derived_with_references():
    fs = FixedScheduleConfig.for_crop("domates", "ciceklenme")
    # FAO-56: ETc = Kc x ET0 -> 3 gün x 1.15 x 5.5 mm/gün = 18.975 mm net -> /0.90 = 21.1 mm brüt
    assert fs.source == "fao56_derived"
    assert fs.irrigation_gross_mm == pytest.approx(21.1, abs=0.05)
    assert any("FAO" in r and "56" in r for r in fs.references)
    joined = " ".join(fs.assumptions)
    assert "ET0_ref" in joined and "VARSAYIM" in joined and "RAW" in joined and "kapsamı dışında" in joined
    # Gübre: evre toplamı (3, 3, 8) kg/da, 40 günlük evrede ceil(40/6)=7 uygulamaya bölünür
    assert fs.fertilizer_npk_kg_da == pytest.approx((3 / 7, 3 / 7, 8 / 7), abs=0.01)

    # Randıman düşünce brüt doz artar; ET0_ref ve aralık parametreleri türetimi değiştirir
    low_eff = FixedScheduleConfig.for_crop("domates", "ciceklenme", irrigation_efficiency=0.75)
    assert low_eff.irrigation_gross_mm > fs.irrigation_gross_mm
    hot = FixedScheduleConfig.for_crop("domates", "ciceklenme", reference_et0_mm_day=7.0)
    assert hot.irrigation_gross_mm == pytest.approx(3 * 1.15 * 7.0 / 0.9, abs=0.1)

    wheat = FixedScheduleConfig.for_crop("bugday", "ciceklenme")
    assert wheat.irrigation_interval_days == 5
    assert wheat.irrigation_gross_mm == pytest.approx(5 * 1.15 * 4.5 / 0.9, abs=0.1)

    with pytest.raises(ValueError):
        FixedScheduleConfig.for_crop("domates", "ciceklenme", irrigation_efficiency=0.1)
    with pytest.raises(ValueError):
        FixedScheduleConfig.for_crop("domates", "ciceklenme", reference_et0_mm_day=0)


def test_report_shows_schedule_assumptions_and_references():
    res = run_benchmark(crop="bugday", stage="ciceklenme", days=8, area_da=10.0, climate_profile="kurak", seed=3)
    assert res.fixed_schedule is not None and res.fixed_schedule.source == "fao56_derived"
    md = res.to_markdown()
    assert "Sabit Takvim Varsayımları ve Referans (FAO-56 tabanlı türetim)" in md
    assert "Allen" in md and "FAO Irrigation and Drainage Paper 56" in md
    assert "ET0_ref" in md and "**fark = ajan - takvim**" in md

    # Kullanıcı tanımlı takvim FAO-56'ya atfedilmez, bunu açıkça belirtir
    custom = FixedScheduleConfig(irrigation_interval_days=4, irrigation_gross_mm=22.0)
    assert custom.source == "user_defined" and custom.references == ()
    res2 = run_benchmark(crop="domates", stage="ciceklenme", days=6, fixed_schedule=custom, seed=3)
    md2 = res2.to_markdown()
    assert "kullanıcı tanımlı" in md2 and "FAO-56'dan türetilmemiştir" in md2
    assert "Allen" not in md2
    assert res2.fixed_calendar.total_water_gross_mm == pytest.approx(22.0 * res2.fixed_calendar.irrigation_count)


def test_water_per_target_day_metric_and_zero_division_safety():
    assert _water_per_target_day(100.0, 0) is None
    assert _water_per_target_day(100.0, -2) is None
    assert _water_per_target_day(100.0, 5) == 20.0
    assert _water_per_target_day(0.0, 4) == 0.0

    # Gerçek koşuda metrik ve fark (ajan - takvim) tutarlı olmalı
    res = run_benchmark(crop="domates", stage="ciceklenme", days=10, area_da=5.0, climate_profile="degisken", seed=7)
    if res.smart.in_target_range_days > 0:
        assert res.smart.water_per_target_day_mm == pytest.approx(
            res.smart.total_water_gross_mm / res.smart.in_target_range_days, abs=0.02
        )
    if res.smart.water_per_target_day_mm is not None and res.fixed_calendar.water_per_target_day_mm is not None:
        assert res.summary.water_per_target_day_diff_mm == pytest.approx(
            res.smart.water_per_target_day_mm - res.fixed_calendar.water_per_target_day_mm, abs=0.02
        )
    rows = {r["Metrik"]: r for r in res.to_summary_rows()}
    assert "Hedef Nem Günü Başına Su (mm/gün)" in rows

    # Sıfır hedef gün senaryosu: ZeroDivisionError oluşmamalı, None ve "-" dönmeli
    dry_day = [WeatherScenarioDay("Kavurucu", base_temp=34.0, amp=8.0, humidity=25.0, wind_ms=4.0, rain_3h_mm=0.0)]
    no_irr_cal = FixedScheduleConfig(irrigation_interval_days=5, irrigation_gross_mm=0.0)
    res_zero = run_benchmark(
        crop="domates", stage="ciceklenme", days=1, weather_sequence=dry_day,
        fixed_schedule=no_irr_cal, initial_moisture=12.0, seed=1,
    )
    assert res_zero.fixed_calendar.in_target_range_days == 0
    assert res_zero.fixed_calendar.water_per_target_day_mm is None
    assert res_zero.summary.water_per_target_day_diff_mm is None
    zero_row = {r["Metrik"]: r for r in res_zero.to_summary_rows()}["Hedef Nem Günü Başına Su (mm/gün)"]
    assert zero_row["Fark (Ajan - Takvim)"] == "-"


def test_partial_refill_reduces_per_irrigation_dose_and_validates_fraction():
    # Tek seferlik üst sınırın (35 mm brüt) altında doz üreten senaryo (domates/ekim)
    common = dict(crop="domates", stage="ekim", days=8, area_da=5.0, climate_profile="kurak", initial_moisture=34.5, seed=7)
    r_full = run_benchmark(**common)
    r_80 = run_benchmark(**common, partial_refill=True)
    r_75 = run_benchmark(**common, refill_fraction=0.75)

    assert r_full.agent_refill_fraction == pytest.approx(1.0)
    assert r_80.agent_refill_fraction == pytest.approx(0.80)
    assert r_75.agent_refill_fraction == pytest.approx(0.75)

    # Aynı başlangıç neminde ilk sulama gününde kısmi doldurma daha az brüt su uygular ve üst sınırın altındadır
    assert (
        0.0
        < r_75.daily[0].smart_irr_gross_mm
        < r_80.daily[0].smart_irr_gross_mm
        < r_full.daily[0].smart_irr_gross_mm
        < 35.0
    )
    assert "kısmi doldurma" in r_80.to_markdown()
    assert "tam doldurma" in r_full.to_markdown()

    # Aşırı kuru durumda kısmi doldurma da tek seferlik güvenli brüt üst sınıra (35 mm) uyar
    extreme = dict(crop="domates", stage="ciceklenme", days=3, area_da=5.0, climate_profile="kurak", initial_moisture=20.0, seed=7)
    r_ext_full = run_benchmark(**extreme)
    r_ext_80 = run_benchmark(**extreme, partial_refill=True)
    assert r_ext_full.daily[0].smart_irr_gross_mm == pytest.approx(35.0)
    assert r_ext_80.daily[0].smart_irr_gross_mm == pytest.approx(35.0)

    for bad in (0.0, -0.1, 1.2):
        with pytest.raises(ValueError):
            run_benchmark(**common, refill_fraction=bad)


def test_summary_12_runs_all_combinations_and_renders_honest_markdown():
    results = run_summary_12(days=7, area_da=5.0, seed=11)
    assert len(results) == 12
    expected_combos = {(c, s, cl) for c in SUMMARY_12_CROPS for s in SUMMARY_12_STAGES for cl in SUMMARY_12_CLIMATES}
    actual_combos = {(r.crop, r.stage, r.climate_profile) for r in results}
    assert actual_combos == expected_combos

    md = render_summary_12_markdown(results)
    assert "# 12 Koşul Karşılaştırma Özeti" in md
    assert "## Kısa Değerlendirme" in md
    assert "fark = ajan - takvim" in md.lower()
    assert "yön / yorum" in md.lower()
    assert "avantaj" not in md.lower() and "tasarruf" not in md.lower()
    # Tabloda tam 12 veri satırı (başlık ve ayırıcı hariç)
    table_lines = [ln for ln in md.splitlines() if ln.startswith("|")]
    assert len(table_lines) == 14  # 1 başlık + 1 ayırıcı + 12 koşul

    res_partial = run_summary_12(days=5, area_da=5.0, partial_refill=True, seed=11)
    assert len(res_partial) == 12
    assert all(r.agent_refill_fraction == pytest.approx(0.80) for r in res_partial)
    assert "kısmi doldurma" in render_summary_12_markdown(res_partial)


# ----------------------------------------------------------------------------
# 2. Arayüz Denetleyicisi (`DashboardController`) - HITL, Cooldown ve SQLite
# ----------------------------------------------------------------------------
def test_dashboard_controller_hitl_and_cooldown_lifecycle():
    ctrl = DashboardController(
        db_path=":memory:",
        vector_store=None,
        llm=None,
        start_time=datetime(2026, 7, 15, 8, 0),
    )
    try:
        # Gün üzerinden evre belirleme (70. gün domates -> çiçeklenme)
        cfg = ctrl.configure(
            crop="domates",
            days_since_sowing=70,
            area_da=3.0,
            require_approval=True,
            cooldown_config=CooldownConfig(
                irrigation_cooldown_hours=12.0,
                fertilization_cooldown_hours=72.0,
                moisture_drop_threshold_pct=4.0,
            ),
        )
        assert cfg.stage_obj.key == "ciceklenme"

        # Sensörü evre alt sınırının (%30) altına ama kritik sınırın (%22) üstüne çekip analizi çalıştır
        ctrl.override_sensor(moisture_pct=26.5, n_ppm=20.0, p_ppm=12.0, k_ppm=100.0)
        rep = ctrl.run_analysis(weather_mode="simulation", weather_scenario="sicak_dalga")
        pending = ctrl.pending_approvals()
        assert len(pending) == 2
        assert ctrl.current_sensor_state()["total_irrigation_mm"] == 0.0

        # 1) Sulama önerisini DOZ DÜZENLEYEREK (20 mm brüt -> 18 mm net) onayla
        irr_prop = next(p for p in pending if p.action_type == "sulama")
        resolved_irr = ctrl.resolve_hitl(
            approval_id=irr_prop.approval_id,
            status="modified",
            modified_amount=20.0,
            reason="Arayüzden 20 mm olarak düzenlendi",
            apply_actions=True,
        )
        assert resolved_irr.status == "modified"
        assert resolved_irr.final_amount == pytest.approx(20.0)
        assert ctrl.current_sensor_state()["total_irrigation_mm"] == pytest.approx(18.0)

        # Son rapordaki aksiyon da senkronize güncellenmiş olmalı
        irr_act = next(a for a in ctrl.last_report.actions if a.approval_id == irr_prop.approval_id)
        assert irr_act.approval_status == "modified" and irr_act.amount == pytest.approx(20.0)

        # 2) Gübreleme önerisini REDDET
        fert_prop = next(p for p in pending if p.action_type == "gubreleme")
        resolved_fert = ctrl.resolve_hitl(
            approval_id=fert_prop.approval_id,
            status="rejected",
            reason="Yaprak gübresi tercih edilecek",
            apply_actions=True,
        )
        assert resolved_fert.status == "rejected"
        assert ctrl.pending_approvals() == []

        # SQLite geçmiş tabloları kontrolü
        hist = ctrl.approval_history()
        assert {h["status"] for h in hist} == {"modified", "rejected"}
        assert len(ctrl.decision_history()) >= 2

        # Cooldown durumu: sulama onaylandığı için aktif, gübreleme reddedildiği için kayıt yok
        cards = {c["action_type"]: c for c in ctrl.cooldown_overview()}
        assert cards["sulama"]["memory"] is not None
        assert cards["gubreleme"]["memory"] is None

        # Nemi benzer seviyede (%26.5 -> ~%25.3, kritik %22 üstünde) tutarak tekrar analiz çalıştır -> sulama cooldown ile bastırılır
        ctrl.override_sensor(moisture_pct=26.5)
        rep2 = ctrl.run_analysis(weather_mode="simulation", weather_scenario="ilik_acik")
        cd_irr = rep2.cooldown_for("sulama")
        assert cd_irr is not None and cd_irr.suppressed is True

        # Cooldown hafızasını temizleyince hafıza sıfırlanır
        ctrl.clear_cooldown_memory("sulama")
        cards_after = {c["action_type"]: c for c in ctrl.cooldown_overview()}
        assert cards_after["sulama"]["memory"] is None
    finally:
        ctrl.close()


def test_dashboard_controller_crop_switch_live_weather_and_comparison():
    ctrl = DashboardController(db_path=":memory:", vector_store=None, llm=None)
    try:
        # Buğday + manuel evre seçimi + canlı veri modu (API anahtarı yoksa güvenli mock fallback)
        ctrl.configure(crop="bugday", stage="gelisim", area_da=10.0, require_approval=False)
        assert ctrl.config.crop == "bugday" and ctrl.config.stage_obj.key == "gelisim"

        live_svc = build_weather_service(mode="live")
        cur = live_svc.get_current()
        assert cur.temp_c is not None

        custom_rep = ctrl.run_analysis(
            weather_mode="simulation",
            weather_scenario="ozel",
            custom_weather={"base_temp": 29.0, "amp": 7.0, "humidity": 40.0, "wind": 3.0, "rain_mm": 0.0},
        )
        assert custom_rep.crop == "bugday"

        # Vektör deposu kapalıyken güvenli RAG yanıtı
        rag_out = ctrl.ask_knowledge_base("Buğday kardeşlenmede azot")
        assert "answer" in rag_out and isinstance(rag_out["citations"], list)

        # Karşılaştırma simülasyonu çağrısı
        bench = ctrl.run_schedule_comparison(days=8, climate_profile="degisken")
        assert bench.crop == "bugday" and len(bench.daily) == 8
    finally:
        ctrl.close()


def test_streamlit_app_syntax_is_valid():
    # streamlit kurulu olmasa bile app/streamlit_app.py dosyasının sözdizimi (AST) doğrulanır
    app_file = ROOT / "app" / "streamlit_app.py"
    source = app_file.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(app_file))
    func_names = {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
    assert "main" in func_names
