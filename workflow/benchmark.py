"""FAZ 5: Akıllı Ajan Sistemi vs. Klasik Sabit Takvim Karşılaştırma Simülasyonu.

Aynı tarla, aynı başlangıç toprak durumu ve aynı günlük hava durumu dizisi üzerinde iki yaklaşımı
gün gün paralel simüle eder ve karşılaştırır:
  1. Akıllı Ajan Yaklaşımı (`AgriPipeline`): İklim + Sensör + FAO-56 su/besin dengesi + Cooldown
     hafızası + yağışta erteleme kuralları ile dinamik karar verir.
  2. Sabit Takvim Yaklaşımı (`FixedScheduleConfig`): Toprak nemine, yağış tahminine veya EC sınırına
     bakmaksızın sabit gün aralıklarıyla sabit miktarda su ve gübre uygular.

İşaret kuralı (tüm karşılaştırmalarda tek): fark = ajan - takvim. Pozitif fark ajanın daha fazla
su/gübre/gün değeri ürettiği, negatif fark daha az ürettiği anlamına gelir; olumlu/olumsuz yorum
her metrik için ayrı "Yön / Yorum" sütununda dürüstçe belirtilir.

Çıktılar (`BenchmarkResult`):
  * Toplam su kullanımı (net/brüt mm ve toplam m³), sulama sayısı ve yüzde farkı
  * Toplam saf NPK ve ticari gübre kullanımı (kg/da ve toplam kg), gübreleme sayısı
  * Su stresi (kritik nem altı gün, hedef aralık dışı gün, entegre nem sapması, drenaj kaybı)
  * Günlük adım/karar farkları (`DayComparison`), özet tablo, grafik serileri, SVG grafik ve Markdown raporu.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime, time as dt_time, timedelta
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple

from data.crops import Crop, Stage, get_crop
from tools import calculator as calc
from tools.iot_mock import SensorConfig, SoilSensorSimulator
from tools.weather import MockWeatherProvider, WeatherService
from workflow.cooldown import CooldownConfig, SensorSnapshot
from workflow.pipeline import AgriPipeline, FieldConfig, SimulatedSensorSource

ClimateProfileKey = Literal["degisken", "kurak", "yagisli"]
DEFAULT_PARTIAL_REFILL_FRACTION = 0.80
SUMMARY_12_CROPS: Tuple[str, ...] = ("domates", "bugday")
SUMMARY_12_STAGES: Tuple[str, ...] = ("gelisim", "ciceklenme")
SUMMARY_12_CLIMATES: Tuple[str, ...] = ("degisken", "kurak", "yagisli")


@dataclass(frozen=True)
class WeatherScenarioDay:
    """Tek günlük hava durumu senaryo tanımı (`rain_3h_mm`: 3 saatlik tahmin dilimi başına yağış)."""
    label: str
    base_temp: float
    amp: float = 7.0
    humidity: float = 55.0
    wind_ms: float = 2.5
    rain_3h_mm: float = 0.0

    @property
    def daily_rain_mm(self) -> float:
        return round(self.rain_3h_mm * 8.0, 2)

    def to_weather_service(self) -> WeatherService:
        return WeatherService(
            providers=[
                MockWeatherProvider(
                    base_temp=self.base_temp,
                    amp=self.amp,
                    humidity=self.humidity,
                    wind=self.wind_ms,
                    rain_mm=self.rain_3h_mm,
                )
            ]
        )


# 7 günlük tekrarlanabilir ve gerçekçi iklim şablonları
SCENARIO_PRESETS: Dict[str, Tuple[WeatherScenarioDay, ...]] = {
    "degisken": (
        WeatherScenarioDay("Ilık ve açık", base_temp=24.0, amp=7.0, humidity=55.0, wind_ms=2.5, rain_3h_mm=0.0),
        WeatherScenarioDay("Sıcak ve açık", base_temp=27.0, amp=7.5, humidity=45.0, wind_ms=3.0, rain_3h_mm=0.0),
        WeatherScenarioDay("Sıcak hava dalgası", base_temp=31.0, amp=8.0, humidity=32.0, wind_ms=3.8, rain_3h_mm=0.0),
        WeatherScenarioDay("Sağanak yağış", base_temp=19.0, amp=4.0, humidity=86.0, wind_ms=4.5, rain_3h_mm=3.0),
        WeatherScenarioDay("Yağış sonrası serin", base_temp=20.0, amp=5.0, humidity=72.0, wind_ms=2.2, rain_3h_mm=0.5),
        WeatherScenarioDay("Açık ve rüzgarlı", base_temp=26.0, amp=7.0, humidity=48.0, wind_ms=6.0, rain_3h_mm=0.0),
        WeatherScenarioDay("Sıcak hava dalgası", base_temp=30.0, amp=8.0, humidity=35.0, wind_ms=3.2, rain_3h_mm=0.0),
    ),
    "kurak": (
        WeatherScenarioDay("Sıcak ve kuru", base_temp=28.0, amp=8.0, humidity=38.0, wind_ms=3.0, rain_3h_mm=0.0),
        WeatherScenarioDay("Çok sıcak", base_temp=31.5, amp=8.5, humidity=30.0, wind_ms=3.5, rain_3h_mm=0.0),
        WeatherScenarioDay("Kavurucu sıcak", base_temp=33.0, amp=8.5, humidity=28.0, wind_ms=4.2, rain_3h_mm=0.0),
        WeatherScenarioDay("Sıcak ve rüzgarlı", base_temp=29.5, amp=7.5, humidity=34.0, wind_ms=5.5, rain_3h_mm=0.0),
        WeatherScenarioDay("Sıcak ve açık", base_temp=28.5, amp=8.0, humidity=36.0, wind_ms=2.8, rain_3h_mm=0.0),
    ),
    "yagisli": (
        WeatherScenarioDay("Bulutlu", base_temp=20.0, amp=5.0, humidity=72.0, wind_ms=2.5, rain_3h_mm=0.0),
        WeatherScenarioDay("Sağanak yağış", base_temp=18.0, amp=3.5, humidity=88.0, wind_ms=4.0, rain_3h_mm=2.5),
        WeatherScenarioDay("Hafif yağmur", base_temp=19.0, amp=4.0, humidity=80.0, wind_ms=2.5, rain_3h_mm=1.0),
        WeatherScenarioDay("Parçalı bulutlu", base_temp=22.0, amp=6.0, humidity=65.0, wind_ms=2.0, rain_3h_mm=0.0),
        WeatherScenarioDay("Kuvvetli yağış", base_temp=17.5, amp=3.5, humidity=90.0, wind_ms=5.0, rain_3h_mm=3.5),
    ),
}


def build_weather_sequence(days: int, profile: str = "degisken") -> List[WeatherScenarioDay]:
    if days < 1:
        raise ValueError("days >= 1 olmalı")
    if profile not in SCENARIO_PRESETS:
        raise KeyError(f"Bilinmeyen iklim profili: '{profile}'. Geçerli: {list(SCENARIO_PRESETS)}")
    pattern = SCENARIO_PRESETS[profile]
    return [pattern[i % len(pattern)] for i in range(days)]


FAO56_CITATION = (
    "Allen, R.G., Pereira, L.S., Raes, D., Smith, M. (1998). Crop evapotranspiration - Guidelines for "
    "computing crop water requirements. FAO Irrigation and Drainage Paper 56, FAO, Roma."
)

# Takvim doz türetiminde kullanılan, mevsimlik ortalama referans ET0 varsayımı (mm/gün).
# Bu değerler FAO-56 tarafından önerilen sabitler DEĞİL; orta enlem yaz/ilkbahar için kaba, kullanıcı
# tarafından değiştirilebilir varsayımlardır (bkz. `reference_et0_mm_day`).
DEFAULT_REFERENCE_ET0_MM_DAY: Dict[str, float] = {"domates": 5.5, "bugday": 4.5}
DEFAULT_IRRIGATION_INTERVAL_DAYS: Dict[str, int] = {"domates": 3, "bugday": 5}
DEFAULT_FERTILIZATION_INTERVAL_DAYS: Dict[str, int] = {"domates": 6, "bugday": 8}


@dataclass(frozen=True)
class FixedScheduleConfig:
    """Klasik sabit takvim sulama ve gübreleme kuralları.

    `source="fao56_derived"` ise (`for_crop` ile üretilmişse) sulama dozu FAO-56 yaklaşımıyla
    türetilmiştir: net doz = aralık × Kc × ET0_ref, brüt doz = net / randıman. Sabit takvim, FAO-56'nın
    önerdiği bir çizelge DEĞİL; FAO-56 su ihtiyacına dayanan tipik bir "sabit aralık / sabit doz"
    çiftçi uygulamasıdır ve toprak nemi ya da yağışa göre uyarlanmaz. `source="user_defined"` ise
    değerler kullanıcıya aittir ve FAO-56 ile ilişkilendirilmez.
    """
    irrigation_interval_days: int = 3
    irrigation_gross_mm: float = 28.0
    fertilization_interval_days: int = 7
    fertilizer_npk_kg_da: Tuple[float, float, float] = (2.5, 1.5, 4.0)  # saf N, P2O5, K2O (kg/da)
    start_with_irrigation: bool = True
    start_with_fertilization: bool = True
    source: Literal["fao56_derived", "user_defined"] = "user_defined"
    references: Tuple[str, ...] = ()
    assumptions: Tuple[str, ...] = (
        "Kullanıcı tanımlı sabit takvim: dozlar FAO-56'dan türetilmemiştir; referans/gerekçe kullanıcıya aittir.",
    )

    def __post_init__(self) -> None:
        if self.irrigation_interval_days < 1 or self.fertilization_interval_days < 1:
            raise ValueError("Sulama ve gübreleme aralıkları >= 1 gün olmalı")
        if self.irrigation_gross_mm < 0 or min(self.fertilizer_npk_kg_da) < 0:
            raise ValueError("Sabit takvim dozları negatif olamaz")

    def describe(self) -> List[str]:
        """Rapora basılacak varsayım/gerekçe/referans satırları."""
        lines = [
            f"Sulama: her {self.irrigation_interval_days} günde bir, {self.irrigation_gross_mm:g} mm brüt (sabit).",
            f"Gübreleme: her {self.fertilization_interval_days} günde bir, saf besin "
            f"N/P2O5/K2O = {self.fertilizer_npk_kg_da[0]:g}/{self.fertilizer_npk_kg_da[1]:g}/"
            f"{self.fertilizer_npk_kg_da[2]:g} kg/da (sabit).",
        ]
        lines.extend(self.assumptions)
        return lines

    @classmethod
    def for_crop(
        cls,
        crop: str,
        stage: Optional[str] = None,
        irrigation_efficiency: float = 0.90,
        reference_et0_mm_day: Optional[float] = None,
        irrigation_interval_days: Optional[int] = None,
        fertilization_interval_days: Optional[int] = None,
    ) -> "FixedScheduleConfig":
        """Ürün/evre için FAO-56 tabanlı sabit takvim türetir.

        * Sulama (FAO-56, ETc = Kc × ET0): net doz = aralık × Kc(evre) × ET0_ref;
          brüt doz = net / randıman. Kc değerleri `data/crops.py` içindeki evre tablosundan gelir.
        * Net doz, kök bölgesi RAW değeriyle (RAW = p × TAW) karşılaştırılıp rapora not düşülür.
        * Gübreleme FAO-56 kapsamı dışındadır: evre toplam NPK ihtiyacı (`data/crops.py`, MVP değerleri),
          evre süresince uygulama sayısına eşit bölünür.
        """
        c = get_crop(crop)
        st = c.stage(stage) if stage else c.stages[2]
        eff = float(irrigation_efficiency)
        if not 0.3 <= eff <= 1.0:
            raise ValueError("irrigation_efficiency 0.3-1.0 aralığında olmalı")
        et0_ref = float(reference_et0_mm_day) if reference_et0_mm_day is not None else DEFAULT_REFERENCE_ET0_MM_DAY[c.key]
        if et0_ref <= 0:
            raise ValueError("reference_et0_mm_day > 0 olmalı")
        irr_int = int(irrigation_interval_days or DEFAULT_IRRIGATION_INTERVAL_DAYS[c.key])
        fert_int = int(fertilization_interval_days or DEFAULT_FERTILIZATION_INTERVAL_DAYS[c.key])
        if irr_int < 1 or fert_int < 1:
            raise ValueError("Sulama ve gübreleme aralıkları >= 1 gün olmalı")

        etc_daily = st.kc * et0_ref
        net_mm = irr_int * etc_daily
        gross_mm = round(net_mm / eff, 1)

        zr = calc.root_depth(c, st.key)
        taw = calc.total_available_water(calc.SoilProperties(), zr)
        raw = calc.readily_available_water(taw, calc.DEPLETION_P[c.key])
        raw_note = (
            f"Net doz {net_mm:.1f} mm ≤ RAW {raw:.1f} mm (RAW = p × TAW, Zr = {zr:g} m, p = {calc.DEPLETION_P[c.key]:g}): "
            "bir aralıkta tüketilen su stres eşiğini aşmaz."
            if net_mm <= raw
            else f"UYARI: Net doz {net_mm:.1f} mm > RAW {raw:.1f} mm; bu aralık/doz stres eşiğini aşabilir."
        )

        n_apps = max(1, math.ceil(st.duration_days / fert_int))
        npk = tuple(round(v / n_apps, 2) for v in st.npk_kg_da)

        assumptions = (
            f"Sulama dozu (FAO-56 ETc = Kc × ET0): {irr_int} gün × Kc {st.kc:g} ({st.name}) × ET0_ref "
            f"{et0_ref:g} mm/gün = {net_mm:.1f} mm net; randıman %{eff * 100:.0f} -> {gross_mm:g} mm brüt.",
            f"ET0_ref = {et0_ref:g} mm/gün sabit bir MEVSİMLİK VARSAYIMDIR (FAO-56'nın önerdiği bir değer değildir); "
            "gerçek günlük ET0 değişir, sabit takvim buna uyum sağlamaz.",
            raw_note,
            f"Sulama aralığı ({irr_int} gün) ve gübre aralığı ({fert_int} gün) tipik çiftçi uygulaması varsayımıdır; "
            "FAO-56 sabit bir sulama çizelgesi önermez.",
            f"Gübreleme FAO-56 kapsamı dışındadır: evre toplam saf NPK ihtiyacı {tuple(st.npk_kg_da)} kg/da "
            f"(data/crops.py, MVP yaklaşık değerleri), {st.duration_days} günlük evrede {n_apps} uygulamaya eşit bölündü.",
        )
        return cls(
            irrigation_interval_days=irr_int,
            irrigation_gross_mm=gross_mm,
            fertilization_interval_days=fert_int,
            fertilizer_npk_kg_da=npk,  # type: ignore[arg-type]
            source="fao56_derived",
            references=(
                FAO56_CITATION,
                "FAO-56 Kc (bitki katsayısı) kavramı ve ETc = Kc × ET0; RAW/TAW kök bölgesi su dengesi (Bölüm 8).",
            ),
            assumptions=assumptions,
        )


def _commercial_kg_from_npk(
    npk_kg_da: Tuple[float, float, float],
    ph: float = 6.5,
    crop: Optional[str | Crop] = None,
) -> float:
    """Saf (N, P2O5, K2O) değerinden eşdeğer toplam ticari gübre (kg/da) hesaplar."""
    n_need, p_need, k_need = npk_kg_da
    total = 0.0
    n_sup = 0.0
    if p_need > 0:
        dap = p_need / calc.FERTILIZERS["DAP (18-46-0)"][1]
        total += dap
        n_sup = dap * calc.FERTILIZERS["DAP (18-46-0)"][0]
    if k_need > 0:
        total += k_need / calc.FERTILIZERS["Potasyum Sülfat (0-0-50)"][2]
    n_rest = n_need - n_sup
    if n_rest > 0:
        src = calc.nitrogen_source_for_ph(crop, ph) if crop is not None else (
            "Amonyum Sülfat (21-0-0)" if ph > 7.5 else "Üre (46-0-0)"
        )
        total += n_rest / calc.FERTILIZERS[src][0]
    return round(total, 2)


@dataclass
class StrategyMetrics:
    name: str
    total_water_net_mm: float = 0.0
    total_water_gross_mm: float = 0.0
    total_water_m3: float = 0.0
    irrigation_count: int = 0
    total_nutrients_kg_da: Dict[str, float] = field(default_factory=lambda: {"N": 0.0, "P2O5": 0.0, "K2O": 0.0})
    total_commercial_fertilizer_kg_da: float = 0.0
    total_commercial_fertilizer_kg: float = 0.0
    fertilization_count: int = 0
    avg_moisture_pct: float = 0.0
    min_moisture_pct: float = 0.0
    max_moisture_pct: float = 0.0
    in_target_range_days: int = 0
    below_min_days: int = 0
    critical_stress_days: int = 0
    above_max_days: int = 0
    moisture_deviation_pct_days: float = 0.0
    drained_water_pct: float = 0.0
    ec_exceed_days: int = 0
    water_per_target_day_mm: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class DayComparison:
    day: int
    sim_date: date
    weather_label: str
    rain_mm: float
    et0_mm: float
    target_min_pct: float
    target_max_pct: float
    critical_pct: float
    smart_moisture_pct: float
    calendar_moisture_pct: float
    smart_irr_gross_mm: float
    calendar_irr_gross_mm: float
    smart_fert_kg_da: float
    calendar_fert_kg_da: float
    smart_ec: float
    calendar_ec: float
    smart_note: str
    calendar_note: str
    decision_diff: str

    @property
    def has_decision_diff(self) -> bool:
        irr_diff = (self.smart_irr_gross_mm > 0) != (self.calendar_irr_gross_mm > 0) or (
            abs(self.smart_irr_gross_mm - self.calendar_irr_gross_mm) >= 3.0
        )
        fert_diff = (self.smart_fert_kg_da > 0) != (self.calendar_fert_kg_da > 0) or (
            abs(self.smart_fert_kg_da - self.calendar_fert_kg_da) >= 1.0
        )
        return irr_diff or fert_diff

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["sim_date"] = self.sim_date.isoformat()
        d["has_decision_diff"] = self.has_decision_diff
        return d


@dataclass(frozen=True)
class ComparisonSummary:
    """Tüm alanlar tek işaret kuralına uyar: fark = ajan - takvim.

    Pozitif -> ajan daha fazla; negatif -> ajan daha az. Yüzde farkları takvim değerine göredir
    (takvim 0 ise 0.0). Olumlu/olumsuz yorum burada değil, `BenchmarkResult.to_summary_rows` içindeki
    "Yön / Yorum" sütunundadır.
    """
    water_diff_mm: float
    water_diff_m3: float
    water_diff_pct: float
    fertilizer_diff_kg_da: float
    fertilizer_diff_kg: float
    fertilizer_diff_pct: float
    critical_stress_days_diff: int
    target_days_diff: int
    deviation_diff_pct_days: float
    drainage_diff_pct_pts: float
    differing_decision_days: int
    water_per_target_day_diff_mm: Optional[float] = None

    # --- Kullanımdan kalkan eski adlar (işaret = takvim - ajan). Yeni kod `*_diff_*` alanlarını kullanmalı;
    # yalnızca bu adları okuyan arayüz/eski testlerin kırılmaması için tutulur. ---
    @property
    def water_saved_mm(self) -> float:
        return round(-self.water_diff_mm, 2)

    @property
    def water_saved_m3(self) -> float:
        return round(-self.water_diff_m3, 2)

    @property
    def water_saved_pct(self) -> float:
        return round(-self.water_diff_pct, 1)

    @property
    def fertilizer_saved_kg_da(self) -> float:
        return round(-self.fertilizer_diff_kg_da, 2)

    @property
    def fertilizer_saved_kg(self) -> float:
        return round(-self.fertilizer_diff_kg, 2)

    @property
    def fertilizer_saved_pct(self) -> float:
        return round(-self.fertilizer_diff_pct, 1)

    @property
    def stress_days_reduced(self) -> int:
        return -self.critical_stress_days_diff

    @property
    def target_days_gained(self) -> int:
        return self.target_days_diff

    @property
    def deviation_reduced_pct_days(self) -> float:
        return round(-self.deviation_diff_pct_days, 2)

    @property
    def drainage_reduced_pct_pts(self) -> float:
        return round(-self.drainage_diff_pct_pts, 2)


def _direction(diff: float, *, more: str, less: str, same: str = "Fark yok", tol: float = 1e-9) -> str:
    """Farkın işaretine göre dürüst yön/yorum metni (diff = ajan - takvim)."""
    if abs(diff) <= tol:
        return same
    return more if diff > 0 else less


def _pct_of(diff: float, base: float) -> float:
    return round(diff / base * 100.0, 1) if base > 0 else 0.0


def _water_per_target_day(total_water_gross_mm: float, in_target_range_days: int) -> Optional[float]:
    """Hedef nem aralığında kalınan gün başına brüt su (mm/gün); sıfıra bölünme güvenli."""
    if in_target_range_days <= 0:
        return None
    return round(total_water_gross_mm / in_target_range_days, 2)


def _fmt_eff(val: Optional[float]) -> str:
    return f"{val:.2f} mm/gün" if val is not None else "- (0 hedef gün)"


@dataclass
class BenchmarkResult:
    crop: str
    crop_name: str
    stage: str
    stage_name: str
    area_da: float
    days: int
    climate_profile: str
    smart: StrategyMetrics
    fixed_calendar: StrategyMetrics
    summary: ComparisonSummary
    daily: List[DayComparison]
    fixed_schedule: Optional[FixedScheduleConfig] = None
    agent_refill_fraction: float = 1.0

    COLUMNS = ("Metrik", "Akıllı Ajan", "Sabit Takvim", "Fark (Ajan - Takvim)", "Yön / Yorum")

    def to_summary_rows(self) -> List[Dict[str, Any]]:
        """Karşılaştırma satırları. Tüm farklar `ajan - takvim`; yorum sütunu yönü dürüstçe söyler."""
        s, f, sm = self.smart, self.fixed_calendar, self.summary

        def row(metric: str, a: str, c: str, diff: str, comment: str) -> Dict[str, Any]:
            return dict(zip(self.COLUMNS, (metric, a, c, diff, comment)))

        n_diff = {k: round(s.total_nutrients_kg_da[k] - f.total_nutrients_kg_da[k], 2) for k in ("N", "P2O5", "K2O")}
        n_total_diff = sum(n_diff.values())
        fert_cnt_diff = s.fertilization_count - f.fertilization_count

        return [
            row(
                "Toplam Sulama Suyu (brüt mm)",
                f"{s.total_water_gross_mm:.1f} mm", f"{f.total_water_gross_mm:.1f} mm",
                f"{sm.water_diff_mm:+.1f} mm ({sm.water_diff_pct:+.1f}%)",
                _direction(sm.water_diff_mm, more="Ajan daha fazla su kullandı", less="Ajan daha az su kullandı", tol=0.05),
            ),
            row(
                f"Toplam Su Hacmi ({self.area_da:g} da)",
                f"{s.total_water_m3:.1f} m³", f"{f.total_water_m3:.1f} m³",
                f"{sm.water_diff_m3:+.1f} m³",
                _direction(sm.water_diff_m3, more="Ajan daha fazla su kullandı", less="Ajan daha az su kullandı", tol=0.05),
            ),
            row(
                "Sulama Uygulama Sayısı",
                f"{s.irrigation_count} kez", f"{f.irrigation_count} kez",
                f"{s.irrigation_count - f.irrigation_count:+d} işlem",
                _direction(s.irrigation_count - f.irrigation_count,
                           more="Ajan daha sık sulama yaptı", less="Ajan daha az sulama yaptı"),
            ),
            row(
                "Toplam Ticari Gübre (kg/da)",
                f"{s.total_commercial_fertilizer_kg_da:.2f} kg/da", f"{f.total_commercial_fertilizer_kg_da:.2f} kg/da",
                f"{sm.fertilizer_diff_kg_da:+.2f} kg/da ({sm.fertilizer_diff_pct:+.1f}%)",
                _direction(sm.fertilizer_diff_kg_da, more="Ajan daha fazla gübre kullandı",
                           less="Ajan daha az gübre kullandı", tol=0.005),
            ),
            row(
                f"Toplam Ticari Gübre ({self.area_da:g} da)",
                f"{s.total_commercial_fertilizer_kg:.1f} kg", f"{f.total_commercial_fertilizer_kg:.1f} kg",
                f"{sm.fertilizer_diff_kg:+.1f} kg",
                _direction(sm.fertilizer_diff_kg, more="Ajan daha fazla gübre kullandı",
                           less="Ajan daha az gübre kullandı", tol=0.05),
            ),
            row(
                "Saf Besin Toplamı (N / P2O5 / K2O kg/da)",
                f"{s.total_nutrients_kg_da['N']:.1f} / {s.total_nutrients_kg_da['P2O5']:.1f} / {s.total_nutrients_kg_da['K2O']:.1f}",
                f"{f.total_nutrients_kg_da['N']:.1f} / {f.total_nutrients_kg_da['P2O5']:.1f} / {f.total_nutrients_kg_da['K2O']:.1f}",
                f"{n_diff['N']:+.1f} / {n_diff['P2O5']:+.1f} / {n_diff['K2O']:+.1f}",
                _direction(n_total_diff, more="Ajan toplamda daha fazla saf besin verdi",
                           less="Ajan toplamda daha az saf besin verdi", tol=0.05),
            ),
            row(
                "Gübreleme Uygulama Sayısı",
                f"{s.fertilization_count} kez", f"{f.fertilization_count} kez",
                f"{fert_cnt_diff:+d} işlem",
                _direction(fert_cnt_diff, more="Ajan daha sık gübreledi", less="Ajan daha az gübreledi"),
            ),
            row(
                "Hedef Nem Aralığında Kalınan Gün",
                f"{s.in_target_range_days} / {self.days} gün", f"{f.in_target_range_days} / {self.days} gün",
                f"{sm.target_days_diff:+d} gün",
                _direction(sm.target_days_diff,
                           more="Ajan hedef aralıkta daha uzun kaldı (olumlu)",
                           less="Ajan hedef aralıkta daha kısa kaldı (olumsuz)"),
            ),
            row(
                "Hedef Nem Günü Başına Su (mm/gün)",
                _fmt_eff(s.water_per_target_day_mm), _fmt_eff(f.water_per_target_day_mm),
                f"{sm.water_per_target_day_diff_mm:+.2f} mm/gün" if sm.water_per_target_day_diff_mm is not None else "-",
                (
                    _direction(
                        sm.water_per_target_day_diff_mm,
                        more="Ajan hedef gün başına daha fazla su harcadı (daha düşük verim)",
                        less="Ajan hedef gün başına daha az su harcadı (daha yüksek verim)",
                        tol=0.005,
                    )
                    if sm.water_per_target_day_diff_mm is not None
                    else "Hedef günde kalmayan taraf olduğu için oran hesaplanamadı"
                ),
            ),
            row(
                "Kritik Su Stresi Günü",
                f"{s.critical_stress_days} gün", f"{f.critical_stress_days} gün",
                f"{sm.critical_stress_days_diff:+d} gün",
                _direction(sm.critical_stress_days_diff,
                           more="Ajan daha fazla kritik stres günü yaşadı (olumsuz)",
                           less="Ajan daha az kritik stres günü yaşadı (olumlu)"),
            ),
            row(
                "Toplam Eşik Sapması (%.gün)",
                f"{s.moisture_deviation_pct_days:.1f}", f"{f.moisture_deviation_pct_days:.1f}",
                f"{sm.deviation_diff_pct_days:+.1f}",
                _direction(sm.deviation_diff_pct_days,
                           more="Ajan hedef nem aralığından daha fazla saptı (olumsuz)",
                           less="Ajan hedef nem aralığından daha az saptı (olumlu)", tol=0.05),
            ),
            row(
                "Derine Sızma / Drenaj Kaybı (%)",
                f"%{s.drained_water_pct:.2f}", f"%{f.drained_water_pct:.2f}",
                f"{sm.drainage_diff_pct_pts:+.2f} puan",
                _direction(sm.drainage_diff_pct_pts,
                           more="Ajan daha fazla drenaj kaybı yaşadı (olumsuz)",
                           less="Ajan daha az drenaj kaybı yaşadı (olumlu)", tol=0.005),
            ),
            row(
                "EC Tuzluluk Sınırı Aşımı",
                f"{s.ec_exceed_days} gün", f"{f.ec_exceed_days} gün",
                f"{s.ec_exceed_days - f.ec_exceed_days:+d} gün",
                _direction(s.ec_exceed_days - f.ec_exceed_days,
                           more="Ajan EC sınırını daha çok gün aştı (olumsuz)",
                           less="Ajan EC sınırını daha az gün aştı (olumlu)"),
            ),
            row(
                "Farklı Karar Verilen Gün Sayısı",
                "-", "-",
                f"{sm.differing_decision_days} / {self.days} gün",
                "Kararların ayrıştığı gün sayısı (yön içermez)",
            ),
        ]

    def to_daily_rows(self) -> List[Dict[str, Any]]:
        return [
            {
                "Gün": d.day,
                "Tarih": d.sim_date.isoformat(),
                "İklim": d.weather_label,
                "Yağış (mm)": d.rain_mm,
                "ET0": d.et0_mm,
                "Ajan Nem (%)": d.smart_moisture_pct,
                "Takvim Nem (%)": d.calendar_moisture_pct,
                "Ajan Sulama (mm)": d.smart_irr_gross_mm,
                "Takvim Sulama (mm)": d.calendar_irr_gross_mm,
                "Ajan Gübre (kg/da)": d.smart_fert_kg_da,
                "Takvim Gübre (kg/da)": d.calendar_fert_kg_da,
                "Karar Farkı": d.decision_diff,
            }
            for d in self.daily
        ]

    def to_chart_series(self) -> Dict[str, List[Dict[str, Any]]]:
        moisture_series: List[Dict[str, Any]] = []
        cum_water_series: List[Dict[str, Any]] = []
        cum_fert_series: List[Dict[str, Any]] = []
        daily_water_bars: List[Dict[str, Any]] = []

        cum_s_w = cum_f_w = 0.0
        cum_s_g = cum_f_g = 0.0
        for d in self.daily:
            cum_s_w += d.smart_irr_gross_mm * self.area_da
            cum_f_w += d.calendar_irr_gross_mm * self.area_da
            cum_s_g += d.smart_fert_kg_da
            cum_f_g += d.calendar_fert_kg_da

            moisture_series.append({
                "Gün": d.day,
                "Akıllı Ajan Nem (%)": d.smart_moisture_pct,
                "Sabit Takvim Nem (%)": d.calendar_moisture_pct,
                "Hedef Alt Sınır (%)": d.target_min_pct,
                "Hedef Üst Sınır (%)": d.target_max_pct,
                "Kritik Stres Sınırı (%)": d.critical_pct,
            })
            cum_water_series.append({
                "Gün": d.day,
                "Akıllı Ajan Kümülatif Su (m³)": round(cum_s_w, 2),
                "Sabit Takvim Kümülatif Su (m³)": round(cum_f_w, 2),
            })
            cum_fert_series.append({
                "Gün": d.day,
                "Akıllı Ajan Kümülatif Gübre (kg/da)": round(cum_s_g, 2),
                "Sabit Takvim Kümülatif Gübre (kg/da)": round(cum_f_g, 2),
            })
            daily_water_bars.append({
                "Gün": d.day,
                "Akıllı Ajan (mm)": d.smart_irr_gross_mm,
                "Sabit Takvim (mm)": d.calendar_irr_gross_mm,
                "Yağış (mm)": d.rain_mm,
            })
        return {
            "moisture": moisture_series,
            "cumulative_water": cum_water_series,
            "cumulative_fertilizer": cum_fert_series,
            "daily_water": daily_water_bars,
        }

    def to_svg_moisture_chart(self, width: int = 820, height: int = 300) -> str:
        """Harici çizim kütüphanesi gerektirmeyen, hedef nem bandı ve yağışlı SVG karşılaştırma grafiği."""
        if not self.daily:
            return ""
        pad_l, pad_r, pad_t, pad_b = 52, 24, 28, 42
        pw = width - pad_l - pad_r
        ph = height - pad_t - pad_b
        y_min, y_max = 5.0, 45.0

        def x_of(idx: int) -> float:
            if len(self.daily) == 1:
                return pad_l + pw / 2
            return pad_l + (idx / (len(self.daily) - 1)) * pw

        def y_of(val: float) -> float:
            clamped = max(y_min, min(y_max, val))
            return pad_t + ph - ((clamped - y_min) / (y_max - y_min)) * ph

        d0 = self.daily[0]
        band_top = y_of(d0.target_max_pct)
        band_bot = y_of(d0.target_min_pct)
        crit_y = y_of(d0.critical_pct)

        smart_pts = " ".join(f"{x_of(i):.1f},{y_of(d.smart_moisture_pct):.1f}" for i, d in enumerate(self.daily))
        cal_pts = " ".join(f"{x_of(i):.1f},{y_of(d.calendar_moisture_pct):.1f}" for i, d in enumerate(self.daily))

        grid_lines = []
        for tick in (10, 20, 30, 40):
            gy = y_of(tick)
            grid_lines.append(
                f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{width - pad_r}" y2="{gy:.1f}" stroke="#e5e7eb" stroke-width="1"/>'
                f'<text x="{pad_l - 8}" y="{gy + 4:.1f}" text-anchor="end" font-size="11" fill="#6b7280">%{tick}</text>'
            )

        rain_bars = []
        bar_w = max(6.0, min(18.0, pw / max(len(self.daily) * 2, 1)))
        for i, d in enumerate(self.daily):
            if d.rain_mm > 0:
                bh = min(ph * 0.45, (d.rain_mm / 30.0) * (ph * 0.45))
                bx = x_of(i) - bar_w / 2
                by = pad_t + ph - bh
                rain_bars.append(
                    f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" '
                    f'fill="#60a5fa" opacity="0.35"><title>Gün {d.day}: {d.rain_mm} mm yağış</title></rect>'
                )

        x_labels = []
        step = max(1, len(self.daily) // 10)
        for i, d in enumerate(self.daily):
            if i % step == 0 or i == len(self.daily) - 1:
                x_labels.append(
                    f'<text x="{x_of(i):.1f}" y="{height - 14}" text-anchor="middle" font-size="11" fill="#4b5563">G{d.day}</text>'
                )

        return (
            f'<svg viewBox="0 0 {width} {height}" width="100%" xmlns="http://www.w3.org/2000/svg" '
            f'style="background:#ffffff;border:1px solid #e5e7eb;border-radius:8px;font-family:sans-serif">'
            f'<rect x="{pad_l}" y="{band_top:.1f}" width="{pw}" height="{max(1.0, band_bot - band_top):.1f}" '
            f'fill="#dcfce7" opacity="0.7"/>'
            + "".join(grid_lines)
            + "".join(rain_bars)
            + f'<line x1="{pad_l}" y1="{crit_y:.1f}" x2="{width - pad_r}" y2="{crit_y:.1f}" '
            f'stroke="#ef4444" stroke-width="1.5" stroke-dasharray="5,4"/>'
            f'<polyline fill="none" stroke="#f59e0b" stroke-width="2.4" stroke-dasharray="6,3" points="{cal_pts}"/>'
            f'<polyline fill="none" stroke="#16a34a" stroke-width="2.8" points="{smart_pts}"/>'
            + "".join(x_labels)
            + f'<text x="{pad_l + 6}" y="{pad_t - 9}" font-size="12" font-weight="bold" fill="#111827">'
            f'Toprak Nemi Seyri: Akıllı Ajan (yeşil düz) vs Sabit Takvim (turuncu kesikli) | '
            f'Yeşil bant: hedef aralık, Kırmızı: kritik sınır, Mavi çubuk: yağış</text>'
            f'</svg>'
        )

    def to_markdown(self) -> str:
        lines: List[str] = []
        lines.append(
            f"# Akıllı Ajan vs Sabit Takvim Karşılaştırma Raporu ({self.crop_name} - {self.stage_name}, {self.days} Gün)"
        )
        refill_lbl = (
            f"%{self.agent_refill_fraction * 100:.0f} (kısmi doldurma)"
            if self.agent_refill_fraction < 1.0
            else "%100 (tam doldurma)"
        )
        lines.append(
            f"**Alan:** {self.area_da:g} da | **İklim Profili:** `{self.climate_profile}` | "
            f"**Ajan Doldurma:** {refill_lbl}\n"
        )
        lines.append("## Özet Kıyaslama Tablosu")
        lines.append("_İşaret kuralı: **fark = ajan - takvim**. Pozitif = ajan daha fazla, negatif = ajan daha az._\n")
        lines.append("| " + " | ".join(self.COLUMNS) + " |")
        lines.append("|" + "---|" * len(self.COLUMNS))
        for row in self.to_summary_rows():
            lines.append("| " + " | ".join(str(row[c]) for c in self.COLUMNS) + " |")

        if self.fixed_schedule is not None:
            fs = self.fixed_schedule
            origin = "FAO-56 tabanlı türetim" if fs.source == "fao56_derived" else "kullanıcı tanımlı"
            lines.append(f"\n## Sabit Takvim Varsayımları ve Referans ({origin})")
            lines.extend(f"- {a}" for a in fs.describe())
            if fs.references:
                lines.append("\n**Referanslar:**")
                lines.extend(f"- {r}" for r in fs.references)

        lines.append("\n## Günlük Toprak Nemi ve Karar Karşılaştırması")
        lines.append(
            "| Gün | İklim | Yağış | Ajan Nem | Takvim Nem | Ajan Su (mm) | Takvim Su (mm) | Ajan Gübre | Takvim Gübre | Karar Farkı |"
        )
        lines.append("|---|---|---|---|---|---|---|---|---|---|")
        for d in self.daily:
            lines.append(
                f"| {d.day} | {d.weather_label} | {d.rain_mm:g} | %{d.smart_moisture_pct:.1f} | "
                f"%{d.calendar_moisture_pct:.1f} | {d.smart_irr_gross_mm:g} | {d.calendar_irr_gross_mm:g} | "
                f"{d.smart_fert_kg_da:g} | {d.calendar_fert_kg_da:g} | {d.decision_diff} |"
            )
        return "\n".join(lines) + "\n"


def _describe_diff(
    rain_mm: float,
    smart_irr: float,
    cal_irr: float,
    smart_fert: float,
    cal_fert: float,
    smart_note: str,
) -> str:
    diffs: List[str] = []
    if smart_irr == 0 and cal_irr > 0:
        if rain_mm >= 5.0:
            diffs.append("Yağış nedeniyle ajan sulamayı atladı, sabit takvim suladı")
        else:
            diffs.append("Toprak nemi yeterli/cooldown; ajan sulamadı, takvim suladı")
    elif smart_irr > 0 and cal_irr == 0:
        diffs.append("Nem düştüğü için ajan suladı, sabit takvim gününü bekledi")
    elif smart_irr > 0 and cal_irr > 0 and abs(smart_irr - cal_irr) >= 3.0:
        diffs.append(f"Doz farkı: ajan {smart_irr:g} mm, takvim {cal_irr:g} mm")

    if smart_fert == 0 and cal_fert > 0:
        if "ertelendi" in smart_note:
            diffs.append("Yoğun yağışta ajan gübreyi erteledi (yıkanma önlendi)")
        elif "bastırıldı" in smart_note:
            diffs.append("Cooldown/yeterli NPK nedeniyle ajan gübreyi bastırdı")
        else:
            diffs.append("Ajan gübre vermedi, takvim gübreledi")
    elif smart_fert > 0 and cal_fert == 0:
        diffs.append("Ajan besin ihtiyacına göre gübreledi")

    return "; ".join(diffs) if diffs else "Uyumlu karar"


def _deviation(moisture: float, stage: Stage) -> float:
    if moisture < stage.moisture_min:
        return stage.moisture_min - moisture
    if moisture > stage.moisture_max:
        return moisture - stage.moisture_max
    return 0.0


def _resolve_refill_fraction(partial_refill: bool, refill_fraction: Optional[float]) -> float:
    if refill_fraction is not None:
        val = float(refill_fraction)
        if not 0.0 < val <= 1.0:
            raise ValueError("refill_fraction (0, 1] aralığında olmalı")
        return val
    return DEFAULT_PARTIAL_REFILL_FRACTION if partial_refill else 1.0


def run_benchmark(
    crop: str = "domates",
    stage: str = "ciceklenme",
    days: int = 21,
    area_da: float = 5.0,
    climate_profile: str = "degisken",
    weather_sequence: Optional[Sequence[WeatherScenarioDay]] = None,
    fixed_schedule: Optional[FixedScheduleConfig] = None,
    cooldown_config: Optional[CooldownConfig] = None,
    irrigation_efficiency: float = 0.90,
    initial_moisture: Optional[float] = None,
    initial_npk: Optional[Tuple[float, float, float]] = None,
    initial_ec: float = 1.3,
    initial_ph: float = 6.5,
    start_date: Optional[date] = None,
    seed: int = 42,
    partial_refill: bool = False,
    refill_fraction: Optional[float] = None,
) -> BenchmarkResult:
    """Akıllı ajan iş akışı ile sabit takvim yaklaşımını ikiz simülatörler üzerinde kıyaslar.

    `partial_refill=True` (veya `refill_fraction` < 1.0, ör. 0.75-0.80) verildiğinde ajan sulamada
    toprağı hedef üst sınırına (%100) değil, hedef aralığın belirlenen oranına kadar doldurur:
    hedef_nem = nem_min + refill_fraction × (hedef_ust - nem_min).
    """
    if days < 1:
        raise ValueError("days >= 1 olmalı")
    if area_da <= 0:
        raise ValueError("area_da > 0 olmalı")
    eff_refill = _resolve_refill_fraction(partial_refill, refill_fraction)

    crop_obj: Crop = get_crop(crop)
    stage_obj: Stage = crop_obj.stage(stage)
    seq = list(weather_sequence) if weather_sequence is not None else build_weather_sequence(days, climate_profile)
    if len(seq) < days:
        seq = [seq[i % len(seq)] for i in range(days)]

    sched = fixed_schedule or FixedScheduleConfig.for_crop(
        crop_obj.key, stage_obj.key, irrigation_efficiency=irrigation_efficiency
    )
    cd_cfg = cooldown_config or CooldownConfig(
        irrigation_cooldown_hours=24.0,
        fertilization_cooldown_hours=120.0,
    )
    s_date = start_date or date(2026, 7, 1)
    start_dt = datetime.combine(s_date, datetime.min.time())

    init_m = initial_moisture if initial_moisture is not None else (stage_obj.moisture_min + 1.0)
    opt_n, opt_p, opt_k = crop_obj.npk_optimal_ppm
    init_npk = initial_npk if initial_npk is not None else (opt_n * 0.75, opt_p * 0.75, opt_k * 0.75)

    # İkiz simülatörler: aynı fizik parametreleri ve aynı rastgele tohum
    root_depth_m = calc.root_depth(crop_obj, stage_obj.key)
    sensor_cfg = SensorConfig(field_capacity=38.0, wilting_point=8.0, root_depth_m=root_depth_m)
    smart_sim = SoilSensorSimulator(
        initial_moisture=init_m, npk=init_npk, ec=initial_ec, ph=initial_ph,
        start=start_dt, config=sensor_cfg, seed=seed,
    )
    cal_sim = SoilSensorSimulator(
        initial_moisture=init_m, npk=init_npk, ec=initial_ec, ph=initial_ph,
        start=start_dt, config=replace(sensor_cfg), seed=seed,
    )

    field_cfg = FieldConfig(
        crop=crop_obj.key,
        stage=stage_obj.key,
        area_da=area_da,
        irrigation_efficiency=irrigation_efficiency,
    )
    pipe = AgriPipeline(
        field_cfg,
        sensor_source=SimulatedSensorSource(smart_sim, hours=24, step_minutes=60),
        vector_store=None,
        llm=None,
        log_store=None,
        require_approval=False,
        cooldown_config=cd_cfg,
    )

    smart_m = StrategyMetrics(name="Akıllı Ajan")
    cal_m = StrategyMetrics(name="Sabit Takvim")
    daily_records: List[DayComparison] = []
    smart_moist_list: List[float] = []
    cal_moist_list: List[float] = []

    cal_comm_per_app = _commercial_kg_from_npk(sched.fertilizer_npk_kg_da, initial_ph, crop=crop_obj)

    for idx in range(days):
        cur_date = s_date + timedelta(days=idx)
        w_day = seq[idx]
        # Her iki simülatörün günlük sıcaklık ortalamasını senaryoyla eşitle
        smart_sim.cfg = replace(smart_sim.cfg, temp_mean=w_day.base_temp, temp_amp=w_day.amp)
        cal_sim.cfg = replace(cal_sim.cfg, temp_mean=w_day.base_temp, temp_amp=w_day.amp)

        # 1) Akıllı Ajan Günü (24 saat sensör okuması + karar + uygulama)
        pipe.weather = w_day.to_weather_service()
        use_partial = eff_refill < 1.0
        rep = pipe.run(report_date=cur_date, apply_actions=not use_partial)

        s_moist = rep.sensor.moisture_pct if rep.sensor else round(smart_sim.moisture, 2)
        s_ec = rep.sensor.ec_ds_m if rep.sensor else round(smart_sim.ec, 3)

        # Ajanın gerçekten uyguladığı sulama ve gübre miktarını belirle
        cd_irr = rep.cooldown_for("sulama")
        irr_applied = bool(rep.irrigation and rep.irrigation["irrigate"] and not (cd_irr and cd_irr.suppressed))
        if irr_applied and rep.irrigation:
            if use_partial:
                predicted = float(rep.irrigation["predicted_moisture_pct"])
                target_full = float(rep.irrigation["target_moisture_pct"])
                target_partial = stage_obj.moisture_min + eff_refill * max(0.0, target_full - stage_obj.moisture_min)
                raw_net = max(0.0, (target_partial - predicted) * (10.0 * root_depth_m))
                raw_gross = raw_net / irrigation_efficiency
                max_gross = calc.max_single_irrigation_gross_mm(crop_obj, field_cfg.soil)
                if raw_gross > max_gross + 1e-6:
                    s_irr_gross = round(max_gross, 2)
                    s_irr_net = round(max_gross * irrigation_efficiency, 2)
                else:
                    s_irr_net = round(raw_net, 2)
                    s_irr_gross = round(raw_gross, 2)
                if s_irr_net > 0:
                    smart_sim.irrigate(s_irr_net)
                    if rep.sensor is not None:
                        pipe.cooldown.record_applied(
                            crop=crop_obj.key,
                            action_type="sulama",
                            applied_amount=s_irr_gross,
                            unit="mm (brüt)",
                            sensor_snapshot=SensorSnapshot.from_assessment(rep.sensor),
                            ts=datetime.combine(cur_date, dt_time(12, 0)),
                            stage=stage_obj.key,
                            decision_status="auto",
                            details={"net_mm": s_irr_net, "gross_mm": s_irr_gross, "refill_fraction": eff_refill},
                        )
            else:
                s_irr_gross = float(rep.irrigation["gross_mm"])
                s_irr_net = float(rep.irrigation["net_mm"])
        else:
            s_irr_gross = 0.0
            s_irr_net = 0.0

        postponed = bool(rep.climate and rep.climate.postpone_fertilization)
        cd_fert = rep.cooldown_for("gubreleme")
        fert_has_prod = bool(rep.fertilization and rep.fertilization["products_kg_da"])
        fert_applied = fert_has_prod and not postponed and not (cd_fert and cd_fert.suppressed)
        if fert_applied and rep.fertilization:
            s_fert_comm = round(sum(rep.fertilization["products_kg_da"].values()), 2)
            s_nuts = rep.fertilization["nutrients_kg_da"]
            if use_partial:
                smart_sim.fertilize(float(s_nuts["N"]), float(s_nuts["P2O5"]), float(s_nuts["K2O"]))
                if rep.sensor is not None:
                    pipe.cooldown.record_applied(
                        crop=crop_obj.key,
                        action_type="gubreleme",
                        applied_amount=s_fert_comm,
                        unit="kg/da",
                        sensor_snapshot=SensorSnapshot.from_assessment(rep.sensor),
                        ts=datetime.combine(cur_date, dt_time(12, 0)),
                        stage=stage_obj.key,
                        decision_status="auto",
                        details=rep.fertilization,
                    )
        else:
            s_fert_comm = 0.0
            s_nuts = {"N": 0.0, "P2O5": 0.0, "K2O": 0.0}

        s_notes: List[str] = []
        if s_irr_gross > 0:
            s_notes.append(f"sulama {s_irr_gross:g} mm")
        elif cd_irr and cd_irr.suppressed:
            s_notes.append("sulama bastırıldı(cooldown)")
        if s_fert_comm > 0:
            s_notes.append(f"gübre {s_fert_comm:g} kg/da")
        elif postponed and fert_has_prod:
            s_notes.append("gübre ertelendi(yağış)")
        elif cd_fert and cd_fert.suppressed:
            s_notes.append("gübre bastırıldı(cooldown)")
        smart_note = ", ".join(s_notes) or "beklemede"

        # 2) Sabit Takvim Günü (aynı 24 saat sensör adımı + takvim kuralı)
        cal_readings = list(cal_sim.run(24, 60))
        c_moist = round(cal_readings[-1]["moisture"], 2)
        c_ec = round(cal_readings[-1]["ec"], 3)

        do_cal_irr = (idx % sched.irrigation_interval_days == 0) if sched.start_with_irrigation else (
            (idx + 1) % sched.irrigation_interval_days == 0
        )
        do_cal_fert = (idx % sched.fertilization_interval_days == 0) if sched.start_with_fertilization else (
            (idx + 1) % sched.fertilization_interval_days == 0
        )

        c_irr_gross = sched.irrigation_gross_mm if do_cal_irr else 0.0
        c_irr_net = round(c_irr_gross * irrigation_efficiency, 2)
        if c_irr_net > 0:
            cal_sim.irrigate(c_irr_net)

        if do_cal_fert and sum(sched.fertilizer_npk_kg_da) > 0:
            fn, fp_v, fk = sched.fertilizer_npk_kg_da
            cal_sim.fertilize(fn, fp_v, fk)
            c_fert_comm = cal_comm_per_app
            c_nuts = {"N": fn, "P2O5": fp_v, "K2O": fk}
        else:
            c_fert_comm = 0.0
            c_nuts = {"N": 0.0, "P2O5": 0.0, "K2O": 0.0}

        c_notes: List[str] = []
        if c_irr_gross > 0:
            c_notes.append(f"takvim sulama {c_irr_gross:g} mm")
        if c_fert_comm > 0:
            c_notes.append(f"takvim gübre {c_fert_comm:g} kg/da")
        cal_note = ", ".join(c_notes) or "takvim dışı gün"

        # 3) Doğal yağış her iki tarlaya da eşit sızar (pompalanan sulama suyuna eklenmez)
        rain_mm = w_day.daily_rain_mm
        if rain_mm > 0:
            peff = calc.effective_rainfall(rain_mm)
            smart_sim.pending_mm += peff
            cal_sim.pending_mm += peff

        # 4) Metrik biriktirme
        smart_moist_list.append(s_moist)
        cal_moist_list.append(c_moist)

        smart_m.total_water_net_mm += s_irr_net
        smart_m.total_water_gross_mm += s_irr_gross
        smart_m.irrigation_count += int(s_irr_gross > 0)
        for k_nut in ("N", "P2O5", "K2O"):
            smart_m.total_nutrients_kg_da[k_nut] = round(smart_m.total_nutrients_kg_da[k_nut] + float(s_nuts[k_nut]), 2)
        smart_m.total_commercial_fertilizer_kg_da += s_fert_comm
        smart_m.fertilization_count += int(s_fert_comm > 0)

        cal_m.total_water_net_mm += c_irr_net
        cal_m.total_water_gross_mm += c_irr_gross
        cal_m.irrigation_count += int(c_irr_gross > 0)
        for k_nut in ("N", "P2O5", "K2O"):
            cal_m.total_nutrients_kg_da[k_nut] = round(cal_m.total_nutrients_kg_da[k_nut] + float(c_nuts[k_nut]), 2)
        cal_m.total_commercial_fertilizer_kg_da += c_fert_comm
        cal_m.fertilization_count += int(c_fert_comm > 0)

        for m_val, ec_val, metrics in ((s_moist, s_ec, smart_m), (c_moist, c_ec, cal_m)):
            if stage_obj.moisture_min <= m_val <= stage_obj.moisture_max:
                metrics.in_target_range_days += 1
            if m_val < stage_obj.moisture_min:
                metrics.below_min_days += 1
            if m_val < crop_obj.critical_moisture:
                metrics.critical_stress_days += 1
            if m_val > stage_obj.moisture_max:
                metrics.above_max_days += 1
            metrics.moisture_deviation_pct_days += _deviation(m_val, stage_obj)
            if ec_val >= crop_obj.ec_max:
                metrics.ec_exceed_days += 1

        et0_val = rep.climate.et0_mm if rep.climate else 0.0
        daily_records.append(
            DayComparison(
                day=idx + 1,
                sim_date=cur_date,
                weather_label=w_day.label,
                rain_mm=rain_mm,
                et0_mm=et0_val,
                target_min_pct=stage_obj.moisture_min,
                target_max_pct=stage_obj.moisture_max,
                critical_pct=crop_obj.critical_moisture,
                smart_moisture_pct=round(s_moist, 2),
                calendar_moisture_pct=round(c_moist, 2),
                smart_irr_gross_mm=round(s_irr_gross, 2),
                calendar_irr_gross_mm=round(c_irr_gross, 2),
                smart_fert_kg_da=round(s_fert_comm, 2),
                calendar_fert_kg_da=round(c_fert_comm, 2),
                smart_ec=round(s_ec, 3),
                calendar_ec=round(c_ec, 3),
                smart_note=smart_note,
                calendar_note=cal_note,
                decision_diff=_describe_diff(rain_mm, s_irr_gross, c_irr_gross, s_fert_comm, c_fert_comm, smart_note),
            )
        )

    # Son yuvarlamalar ve özet farklar
    for metrics, m_list, sim_obj in ((smart_m, smart_moist_list, smart_sim), (cal_m, cal_moist_list, cal_sim)):
        metrics.total_water_net_mm = round(metrics.total_water_net_mm, 2)
        metrics.total_water_gross_mm = round(metrics.total_water_gross_mm, 2)
        metrics.total_water_m3 = round(metrics.total_water_gross_mm * area_da, 2)
        metrics.total_commercial_fertilizer_kg_da = round(metrics.total_commercial_fertilizer_kg_da, 2)
        metrics.total_commercial_fertilizer_kg = round(metrics.total_commercial_fertilizer_kg_da * area_da, 2)
        metrics.avg_moisture_pct = round(sum(m_list) / len(m_list), 2)
        metrics.min_moisture_pct = round(min(m_list), 2)
        metrics.max_moisture_pct = round(max(m_list), 2)
        metrics.moisture_deviation_pct_days = round(metrics.moisture_deviation_pct_days, 2)
        metrics.drained_water_pct = round(sim_obj.total_drained_pct, 2)
        metrics.water_per_target_day_mm = _water_per_target_day(
            metrics.total_water_gross_mm, metrics.in_target_range_days
        )

    # Tek işaret kuralı: fark = ajan - takvim
    w_diff_mm = round(smart_m.total_water_gross_mm - cal_m.total_water_gross_mm, 2)
    w_diff_m3 = round(smart_m.total_water_m3 - cal_m.total_water_m3, 2)
    f_diff_da = round(smart_m.total_commercial_fertilizer_kg_da - cal_m.total_commercial_fertilizer_kg_da, 2)
    f_diff_kg = round(smart_m.total_commercial_fertilizer_kg - cal_m.total_commercial_fertilizer_kg, 2)
    eff_diff = (
        round(smart_m.water_per_target_day_mm - cal_m.water_per_target_day_mm, 2)
        if smart_m.water_per_target_day_mm is not None and cal_m.water_per_target_day_mm is not None
        else None
    )

    summary = ComparisonSummary(
        water_diff_mm=w_diff_mm,
        water_diff_m3=w_diff_m3,
        water_diff_pct=_pct_of(w_diff_mm, cal_m.total_water_gross_mm),
        fertilizer_diff_kg_da=f_diff_da,
        fertilizer_diff_kg=f_diff_kg,
        fertilizer_diff_pct=_pct_of(f_diff_da, cal_m.total_commercial_fertilizer_kg_da),
        critical_stress_days_diff=smart_m.critical_stress_days - cal_m.critical_stress_days,
        target_days_diff=smart_m.in_target_range_days - cal_m.in_target_range_days,
        deviation_diff_pct_days=round(smart_m.moisture_deviation_pct_days - cal_m.moisture_deviation_pct_days, 2),
        drainage_diff_pct_pts=round(smart_m.drained_water_pct - cal_m.drained_water_pct, 2),
        differing_decision_days=sum(1 for d in daily_records if d.has_decision_diff),
        water_per_target_day_diff_mm=eff_diff,
    )

    return BenchmarkResult(
        crop=crop_obj.key,
        crop_name=crop_obj.name,
        stage=stage_obj.key,
        stage_name=stage_obj.name,
        area_da=area_da,
        days=days,
        climate_profile=climate_profile,
        smart=smart_m,
        fixed_calendar=cal_m,
        summary=summary,
        daily=daily_records,
        fixed_schedule=sched,
        agent_refill_fraction=eff_refill,
    )


def run_summary_12(
    days: int = 21,
    area_da: float = 5.0,
    irrigation_efficiency: float = 0.90,
    partial_refill: bool = False,
    refill_fraction: Optional[float] = None,
    seed: int = 42,
) -> List[BenchmarkResult]:
    """2 ürün (domates, bugday) × 2 evre (gelisim, ciceklenme) × 3 iklim (degisken, kurak, yagisli)
    için 12 koşulun tamamını çalıştırır."""
    eff_refill = _resolve_refill_fraction(partial_refill, refill_fraction)
    results: List[BenchmarkResult] = []
    for crop in SUMMARY_12_CROPS:
        for stage in SUMMARY_12_STAGES:
            for climate in SUMMARY_12_CLIMATES:
                results.append(
                    run_benchmark(
                        crop=crop,
                        stage=stage,
                        days=days,
                        area_da=area_da,
                        climate_profile=climate,
                        irrigation_efficiency=irrigation_efficiency,
                        refill_fraction=eff_refill,
                        seed=seed,
                    )
                )
    return results


def render_summary_12_markdown(results: Sequence[BenchmarkResult]) -> str:
    """12 koşulun sonuçlarını tek Markdown özet tablosu ve kısa dürüst yorumla biçimlendirir."""
    if not results:
        return "# 12 Koşul Özeti\n\nSonuç bulunamadı.\n"

    r0 = results[0]
    refill_lbl = (
        f"%{r0.agent_refill_fraction * 100:.0f} (kısmi doldurma)"
        if r0.agent_refill_fraction < 1.0
        else "%100 (tam doldurma)"
    )
    lines: List[str] = [
        f"# 12 Koşul Karşılaştırma Özeti ({len(results)} Senaryo, {r0.days} Gün)",
        f"**Alan:** {r0.area_da:g} da | **Ajan Doldurma:** {refill_lbl} | "
        "_İşaret kuralı: **fark = ajan - takvim** (pozitif = ajan daha fazla, negatif = ajan daha az)._\n",
        "| Ürün | Evre | İklim | Ajan Su (mm) | Takvim Su (mm) | Fark (Ajan - Takvim) | "
        "Hedef Gün (A / T) | Ajan Su/Hedef Gün | Takvim Su/Hedef Gün | Verim Farkı (A - T) | Yön / Yorum |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]

    less_water = more_water = same_water = 0
    more_target = less_target = 0
    better_eff = worse_eff = na_eff = 0

    for res in results:
        sm, s, f = res.summary, res.smart, res.fixed_calendar
        if sm.water_diff_mm < -0.05:
            less_water += 1
            w_dir = "Ajan daha az su kullandı"
        elif sm.water_diff_mm > 0.05:
            more_water += 1
            w_dir = "Ajan daha fazla su kullandı"
        else:
            same_water += 1
            w_dir = "Su kullanımı eşit"

        if sm.target_days_diff > 0:
            more_target += 1
        elif sm.target_days_diff < 0:
            less_target += 1

        if sm.water_per_target_day_diff_mm is None:
            na_eff += 1
            eff_diff_str = "-"
            eff_note = "verim karşılaştırılamadı"
        else:
            eff_diff_str = f"{sm.water_per_target_day_diff_mm:+.2f} mm/gün"
            if sm.water_per_target_day_diff_mm < -0.005:
                better_eff += 1
                eff_note = "daha verimli"
            elif sm.water_per_target_day_diff_mm > 0.005:
                worse_eff += 1
                eff_note = "daha düşük verim"
            else:
                eff_note = "eşit verim"

        lines.append(
            f"| {res.crop_name} | {res.stage} | {res.climate_profile} | "
            f"{s.total_water_gross_mm:.1f} | {f.total_water_gross_mm:.1f} | "
            f"{sm.water_diff_mm:+.1f} mm ({sm.water_diff_pct:+.1f}%) | "
            f"{s.in_target_range_days} / {f.in_target_range_days} | "
            f"{_fmt_eff(s.water_per_target_day_mm)} | {_fmt_eff(f.water_per_target_day_mm)} | "
            f"{eff_diff_str} | {w_dir}; {eff_note} |"
        )

    n = len(results)
    lines.append("\n## Kısa Değerlendirme")
    lines.append(
        f"- **Toplam su kullanımı:** {n} koşulun {less_water} tanesinde ajan daha az su, "
        f"{more_water} tanesinde daha fazla su kullandı ({same_water} koşulda eşit)."
    )
    lines.append(
        f"- **Hedef nem aralığı:** {more_target} koşulda ajan hedef aralıkta daha uzun kaldı, "
        f"{less_target} koşulda sabit takvim daha uzun kaldı."
    )
    lines.append(
        f"- **Hedef gün başına su (mm/gün):** {better_eff} koşulda ajan daha az su/hedef gün "
        f"(yüksek verim), {worse_eff} koşulda daha fazla su/hedef gün (düşük verim) üretti"
        + (f"; {na_eff} koşulda en az bir tarafta 0 hedef gün olduğu için oran hesaplanamadı." if na_eff else ".")
    )
    if more_water > 0:
        lines.append(
            "- **Dürüst not:** Ajan tüm koşullarda sabit takvimden daha az su harcamamıştır; "
            "özellikle yüksek buharlaşmalı/kurak koşullarda hedef nemi korumak için takvimden daha fazla "
            "su uygulayabilmektedir."
        )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    import argparse
    import sys

    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass

    ap = argparse.ArgumentParser(description="Akıllı Ajan vs Sabit Takvim Karşılaştırma Simülasyonu")
    ap.add_argument("--crop", default="domates", choices=["domates", "bugday"])
    ap.add_argument("--stage", default="ciceklenme", choices=["ekim", "gelisim", "ciceklenme", "hasat"])
    ap.add_argument("--days", type=int, default=21)
    ap.add_argument("--area", type=float, default=5.0)
    ap.add_argument("--profile", default="degisken", choices=list(SCENARIO_PRESETS))
    ap.add_argument("--summary-12", action="store_true",
                    help="2 ürün × 2 evre × 3 iklim (12 koşul) özet tablosu üret")
    ap.add_argument("--partial-refill", action="store_true",
                    help="Ajan sulamada toprağı hedef aralığın %80'ine doldurur")
    ap.add_argument("--refill-fraction", type=float, default=None,
                    help="Özel kısmi doldurma oranı (0, 1], ör. 0.75 veya 0.80")
    args = ap.parse_args()

    if args.summary_12:
        all_res = run_summary_12(
            days=args.days,
            area_da=args.area,
            partial_refill=args.partial_refill,
            refill_fraction=args.refill_fraction,
        )
        print(render_summary_12_markdown(all_res))
    else:
        res = run_benchmark(
            crop=args.crop,
            stage=args.stage,
            days=args.days,
            area_da=args.area,
            climate_profile=args.profile,
            partial_refill=args.partial_refill,
            refill_fraction=args.refill_fraction,
        )
        print(res.to_markdown())
