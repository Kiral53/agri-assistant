"""FAZ 5: Streamlit arayüzü için durum ve iş mantığı denetleyicisi (`DashboardController`).

Arayüz (UI) bileşenlerinden bağımsız saf Python katmanıdır:
  * Tarla/ürün/evre/gün yapılandırması ve simülasyon vs. canlı hava durumu seçimi
  * `AgriPipeline` çalıştırma, sensör geçmişi ve manuel sensör müdahalesi
  * Bekleyen HITL onaylarını (`Onayla` / `Reddet` / `Doz Düzenle` + gerekçe) SQLite'a kaydetme
    ve simülatöre uygulama (`resolve_hitl`)
  * Cooldown ve durum hafızası izleme, zaman ilerletme ve sıfırlama
  * RAG bilgi tabanına doğrudan kaynaklı soru-cevap ve Sabit Takvim karşılaştırma simülasyonu.
"""
from __future__ import annotations

import logging
import math
import os
from collections import OrderedDict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple

from agents.llm import get_llm
from data.crops import CROPS, Crop, get_crop
from data.logger import DEFAULT_DB, LogStore
from tools import calculator as calc
from tools.iot_mock import SensorConfig, SoilSensorSimulator
from tools.weather import (
    MockWeatherProvider,
    WeatherData,
    WeatherService,
    load_project_env,
    resolve_city_coordinates,
)
from workflow.benchmark import BenchmarkResult, FixedScheduleConfig, run_benchmark
from workflow.cooldown import ActionType, CooldownConfig, CooldownManager, SensorSnapshot
from workflow.hitl import ApprovalRecord, HITLManager, UserDecision
from workflow.pipeline import AUTO, AgriPipeline, FieldConfig, _is_auto
from workflow.report import ActionItem, DailyReport, format_weather_source

load_project_env()
logger = logging.getLogger(__name__)

_TR_WEEKDAYS = ("Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz")
_TR_MONTHS = ("", "Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara")

WEATHER_SCENARIOS: Dict[str, Tuple[str, Dict[str, float]]] = {
    "ilik_acik": ("Ilık ve Açık", {"base_temp": 24.0, "amp": 7.0, "humidity": 55.0, "wind": 2.5, "rain_mm": 0.0}),
    "sicak_dalga": ("Sıcak Hava Dalgası", {"base_temp": 31.0, "amp": 8.0, "humidity": 32.0, "wind": 3.5, "rain_mm": 0.0}),
    "saganak_yagis": ("Sağanak Yağış", {"base_temp": 19.0, "amp": 4.0, "humidity": 86.0, "wind": 4.5, "rain_mm": 3.0}),
    "serin_bulutlu": ("Serin ve Bulutlu", {"base_temp": 18.0, "amp": 5.0, "humidity": 72.0, "wind": 2.0, "rain_mm": 0.0}),
    "sicak_ruzgarli": ("Sıcak ve Rüzgarlı", {"base_temp": 28.5, "amp": 8.0, "humidity": 38.0, "wind": 7.5, "rain_mm": 0.0}),
}


def build_weather_service(
    mode: Literal["simulation", "live"] = "simulation",
    scenario_key: str = "ilik_acik",
    custom_params: Optional[Dict[str, float]] = None,
    use_live: Optional[bool] = None,
) -> WeatherService:
    """Seçilen moda göre canlı (OpenWeather + fallback) veya simüle hava durumu servisi döndürür."""
    live = bool(use_live) if use_live is not None else (mode == "live")
    if live:
        return WeatherService()
    if scenario_key == "ozel" and custom_params is not None:
        return WeatherService(
            providers=[
                MockWeatherProvider(
                    base_temp=float(custom_params.get("base_temp", 24.0)),
                    amp=float(custom_params.get("amp", 7.0)),
                    humidity=float(custom_params.get("humidity", 55.0)),
                    wind=float(custom_params.get("wind", 2.5)),
                    rain_mm=float(custom_params.get("rain_mm", 0.0)),
                )
            ]
        )
    if scenario_key not in WEATHER_SCENARIOS:
        raise KeyError(f"Bilinmeyen hava senaryosu: '{scenario_key}'")
    return WeatherService(providers=[MockWeatherProvider(**WEATHER_SCENARIOS[scenario_key][1])])


class RecordingSensorSource:
    """Simülatörden okuma üretir ve son okumaları grafik gösterimi için saklar."""

    def __init__(self, simulator: SoilSensorSimulator, hours: float = 6.0, step_minutes: float = 60.0):
        self.sim = simulator
        self.hours = hours
        self.step_minutes = step_minutes
        self.history: List[Dict[str, Any]] = []

    def get_readings(self) -> List[Dict[str, Any]]:
        if self.hours <= 0:
            if len(self.history) >= 6:
                return list(self.history[-6:])
            if self.history:
                return list(self.history)
            return [self.sim.read()]
        total_min = self.hours * 60.0
        n_steps = max(6, int(math.ceil(total_min / float(self.step_minutes))))
        dt_min = total_min / n_steps
        batch = [self.sim.step(dt_min) for _ in range(n_steps)]
        self.history.extend(batch)
        if len(self.history) > 240:
            self.history = self.history[-240:]
        return batch

    def apply_irrigation(self, net_mm: float) -> None:
        self.sim.irrigate(net_mm)

    def apply_fertilizer(self, n: float, p2o5: float, k2o: float) -> None:
        self.sim.fertilize(n, p2o5, k2o)


def _default_sim_for_crop(
    crop_key: str,
    start: datetime,
    seed: int = 7,
    stage: Optional[str] = None,
) -> SoilSensorSimulator:
    c: Crop = get_crop(crop_key)
    stage_key = stage or "ciceklenme"
    root_d = calc.root_depth(c, stage_key)
    opt_n, opt_p, opt_k = c.npk_optimal_ppm
    # Başlangıçta hafif nem ve besin ihtiyacı oluşacak gerçekçi değerler
    init_m = 25.0 if c.key == "domates" else 18.5
    return SoilSensorSimulator(
        initial_moisture=init_m,
        npk=(round(opt_n * 0.60, 1), round(opt_p * 0.65, 1), round(opt_k * 0.65, 1)),
        ec=1.3 if c.key == "domates" else 1.8,
        ph=6.5 if c.key == "domates" else 7.1,
        start=start,
        config=SensorConfig(root_depth_m=root_d),
        seed=seed,
    )


def _latest_persisted_ts(log_store: LogStore) -> Optional[datetime]:
    candidates: List[datetime] = []
    queries = (
        "SELECT MAX(last_ts) FROM action_state_memory",
        "SELECT MAX(COALESCE(decided_ts, created_ts)) FROM approval_logs",
        "SELECT MAX(ts) FROM decision_logs",
        "SELECT MAX(ts) FROM sensor_logs",
    )
    for q in queries:
        try:
            row = log_store.conn.execute(q).fetchone()
            val = row[0] if row else None
            if val:
                candidates.append(datetime.fromisoformat(str(val)))
        except Exception:
            continue
    return max(candidates) if candidates else None


class DashboardController:
    """Streamlit oturumu boyunca tarla, simülatör, HITL, Cooldown ve SQLite durumunu yönetir."""

    def __init__(
        self,
        db_path: str | Path = DEFAULT_DB,
        vector_store: Any = AUTO,
        llm: Any = None,
        reports_dir: Optional[str | Path] = None,
        start_time: Optional[datetime] = None,
    ):
        self.log_store = LogStore(db_path)
        default_start = datetime(2026, 7, 15, 8, 0)
        if start_time is not None:
            self.current_time = start_time
        else:
            latest_ts = _latest_persisted_ts(self.log_store)
            self.current_time = latest_ts if (latest_ts is not None and latest_ts > default_start) else default_start
        self.config = FieldConfig(crop="domates", days_since_sowing=70, area_da=5.0, irrigation_efficiency=0.90)
        self.cooldown_config = CooldownConfig(irrigation_cooldown_hours=12.0, fertilization_cooldown_hours=72.0)
        self.require_approval = True
        self._custom_llm = None if (_is_auto(llm) or llm is None) else llm
        self._pending_time_sync = False

        self.sim = _default_sim_for_crop(
            self.config.crop,
            self.current_time - timedelta(hours=6),
            stage=self.config.stage_obj.key,
        )
        self.sensor_source = RecordingSensorSource(self.sim, hours=6.0, step_minutes=60.0)
        self.cooldown = CooldownManager(config=self.cooldown_config, log_store=self.log_store)
        self.hitl = HITLManager(log_store=self.log_store, handler=None)

        self.pipeline = AgriPipeline(
            config=self.config,
            sensor_source=self.sensor_source,
            vector_store=vector_store,
            llm=llm,
            log_store=self.log_store,
            reports_dir=reports_dir,
            require_approval=self.require_approval,
            cooldown_manager=self.cooldown,
            hitl_manager=self.hitl,
        )
        self.last_report: Optional[DailyReport] = None
        self.last_benchmark: Optional[BenchmarkResult] = None
        self._preexisting_pending_ids: set[int] = {
            int(r["id"])
            for r in self.log_store.recent_approvals(limit=500, status="pending")
            if r.get("id") is not None
        }
        self._session_approval_ids: set[int] = set()
        self._forecast_cache_key: Optional[Tuple[Any, ...]] = None
        self._forecast_cache: List[WeatherData] = []
        self.city: str = "Bursa"
        self.country: str = "TR"
        self.last_weather_mode: Literal["simulation", "live"] = "simulation"
        self.last_weather_fallback_reason: Optional[str] = None
        self._forecast_fallback_reason: Optional[str] = None
        self._geo_cache: Dict[Tuple[str, str, bool, bool], Dict[str, Any]] = {}

    @property
    def llm_enabled(self) -> bool:
        return self.pipeline.llm is not None

    def llm_status(self) -> Dict[str, Any]:
        provider = (os.getenv("LLM_PROVIDER", "auto") or "auto").strip().lower()
        has_google = bool((os.getenv("GOOGLE_API_KEY") or "").strip())
        has_openai = bool((os.getenv("OPENAI_API_KEY") or "").strip())
        has_api_key = (
            (has_google and provider in ("auto", "google", "gemini"))
            or (has_openai and provider in ("auto", "openai"))
            or (self._custom_llm is not None)
        )
        model_hint = (os.getenv("LLM_MODEL") or "").strip() or (
            "gemini-2.5-flash" if has_google else ("gpt-4o-mini" if has_openai else None)
        )
        return {
            "enabled": self.llm_enabled,
            "configured_provider": provider,
            "has_api_key": has_api_key,
            "has_google_key": has_google,
            "has_openai_key": has_openai,
            "model_hint": model_hint,
            "last_report_used": bool(self.last_report.llm_used) if self.last_report is not None else False,
        }

    def api_key_status(self) -> Dict[str, Any]:
        """Eksik veya boş API anahtarlarını ve yedek/simüle mod etkilerini döndürür."""
        has_openweather = bool((os.getenv("OPENWEATHER_API_KEY") or "").strip())
        llm_info = self.llm_status()
        has_llm = bool(llm_info["has_api_key"])
        provider = llm_info["configured_provider"]
        if provider in ("google", "gemini"):
            llm_key_label = "GOOGLE_API_KEY"
        elif provider == "openai":
            llm_key_label = "OPENAI_API_KEY"
        else:
            llm_key_label = "GOOGLE_API_KEY veya OPENAI_API_KEY"

        missing: List[Dict[str, str]] = []
        if not has_openweather:
            missing.append({
                "service": "OpenWeatherMap",
                "env_var": "OPENWEATHER_API_KEY",
                "impact": "Canlı hava durumu ve Geocoding yedek/simüle (Mock) modda çalışır.",
            })
        if not has_llm:
            missing.append({
                "service": "LLM Zenginleştirme",
                "env_var": llm_key_label,
                "impact": "Ajan özet ve açıklamaları kural tabanlı modda çalışır.",
            })
        return {
            "has_openweather_key": has_openweather,
            "has_llm_key": has_llm,
            "missing": missing,
            "any_missing": bool(missing),
        }

    def resolve_location(
        self,
        city: str,
        country: str = "TR",
        use_live: bool = False,
    ) -> Dict[str, Any]:
        """Şehir/ülke girişini enlem/boylama çevirir ve oturum içinde önbellekler."""
        city_clean = (city or "").strip()
        country_clean = (country or "").strip()
        has_ow_key = bool((os.getenv("OPENWEATHER_API_KEY") or "").strip())
        cache_key = (city_clean.lower(), country_clean.upper(), bool(use_live), has_ow_key)
        cached = self._geo_cache.get(cache_key)
        if cached is not None:
            return dict(cached)

        res = resolve_city_coordinates(city_clean, country_clean, use_live=use_live)
        if not res.get("resolved"):
            res = {
                **res,
                "latitude": float(self.config.latitude),
                "longitude": float(self.config.longitude),
            }
        self._geo_cache[cache_key] = dict(res)
        return res

    def set_llm_enabled(
        self,
        enabled: bool,
        provider: Optional[str] = None,
        model: Optional[str] = None,
    ) -> bool:
        if not enabled:
            self.pipeline.set_llm(None)
            return False
        if provider is None and model is None and self._custom_llm is not None:
            self.pipeline.set_llm(self._custom_llm)
        else:
            self.pipeline.set_llm(get_llm(provider=provider, model=model))
        return self.llm_enabled

    # ---- Yapılandırma ve Sensör Kontrolü ----
    def configure(
        self,
        crop: str,
        stage: Optional[str] = None,
        days_since_sowing: Optional[int] = None,
        area_da: float = 5.0,
        irrigation_efficiency: float = 0.90,
        fertilizer_splits: int = 1,
        latitude: float = 40.19,
        longitude: float = 29.06,
        require_approval: bool = True,
        cooldown_config: Optional[CooldownConfig] = None,
        reset_on_crop_change: bool = True,
        city: Optional[str] = None,
        country: Optional[str] = None,
    ) -> FieldConfig:
        prev_crop = self.config.crop
        new_cfg = FieldConfig(
            crop=crop,
            stage=stage,
            days_since_sowing=days_since_sowing,
            area_da=area_da,
            latitude=latitude,
            longitude=longitude,
            irrigation_efficiency=irrigation_efficiency,
            fertilizer_splits=fertilizer_splits,
        )
        self.config = new_cfg
        if city is not None and city.strip():
            self.city = city.strip()
        if country is not None and country.strip():
            self.country = country.strip().upper()
        self.require_approval = bool(require_approval)
        if cooldown_config is not None:
            self.cooldown_config = cooldown_config
            self.cooldown.cfg = cooldown_config

        if reset_on_crop_change and new_cfg.crop != prev_crop:
            self.reset_simulator()
        else:
            self.sim.set_root_depth(calc.root_depth(new_cfg.crop_obj, new_cfg.stage_obj.key))

        self.pipeline.config = self.config
        self.pipeline.require_approval = self.require_approval
        return self.config

    def reset_simulator(self, seed: int = 7) -> None:
        self.sim = _default_sim_for_crop(
            self.config.crop,
            self.current_time - timedelta(hours=6),
            seed=seed,
            stage=self.config.stage_obj.key,
        )
        self.sensor_source = RecordingSensorSource(self.sim, hours=6.0, step_minutes=60.0)
        self.pipeline.sensor_source = self.sensor_source
        self._pending_time_sync = False

    def override_sensor(
        self,
        moisture_pct: Optional[float] = None,
        n_ppm: Optional[float] = None,
        p_ppm: Optional[float] = None,
        k_ppm: Optional[float] = None,
        ec_ds_m: Optional[float] = None,
        ph: Optional[float] = None,
    ) -> Dict[str, float]:
        """Simülatörün anlık toprak durumunu manuel günceller (eşik ve stres testleri için)."""
        if moisture_pct is not None:
            self.sim.moisture = max(0.0, min(100.0, float(moisture_pct)))
            self.sim.pending_mm = 0.0
        if n_ppm is not None:
            self.sim.n = max(0.0, float(n_ppm))
        if p_ppm is not None:
            self.sim.p = max(0.0, float(p_ppm))
        if k_ppm is not None:
            self.sim.k = max(0.0, float(k_ppm))
        if ec_ds_m is not None:
            self.sim.ec = max(0.0, float(ec_ds_m))
        if ph is not None:
            self.sim.ph = max(4.0, min(9.0, float(ph)))
        self._pending_time_sync = False
        return self.current_sensor_state()

    def current_sensor_state(self) -> Dict[str, float]:
        return {
            "moisture_pct": round(self.sim.moisture, 2),
            "n_ppm": round(self.sim.n, 2),
            "p_ppm": round(self.sim.p, 2),
            "k_ppm": round(self.sim.k, 2),
            "ec_ds_m": round(self.sim.ec, 3),
            "ph": round(self.sim.ph, 2),
            "pending_irrigation_mm": round(self.sim.pending_mm, 2),
            "total_irrigation_mm": round(self.sim.total_irrigation_mm, 2),
        }

    def advance_time(self, hours: float, simulate_soil: bool = True) -> datetime:
        if hours <= 0:
            raise ValueError("hours > 0 olmalı")
        if simulate_soil:
            n_steps = max(1, int(math.ceil(hours)))
            dt_min = (hours * 60.0) / n_steps
            batch = [self.sim.step(dt_min) for _ in range(n_steps)]
            self.sensor_source.history.extend(batch)
            if len(self.sensor_source.history) > 240:
                self.sensor_source.history = self.sensor_source.history[-240:]
        else:
            self.sim.now = self.sim.now + timedelta(hours=hours)
        self.current_time = self.current_time + timedelta(hours=hours)
        if abs((self.current_time - self.sim.now).total_seconds()) < 1e-3:
            self.sim.now = self.current_time
        self._pending_time_sync = True
        return self.current_time

    # ---- İş Akışı Çalıştırma ----
    def run_analysis(
        self,
        weather_mode: Literal["simulation", "live"] = "simulation",
        weather_scenario: str = "ilik_acik",
        custom_weather: Optional[Dict[str, float]] = None,
        apply_auto_actions: bool = True,
        use_live: Optional[bool] = None,
    ) -> DailyReport:
        live_flag = bool(use_live) if use_live is not None else (weather_mode == "live")
        eff_mode: Literal["simulation", "live"] = "live" if live_flag else "simulation"
        self.pipeline.weather = build_weather_service(
            eff_mode, weather_scenario, custom_weather, use_live=live_flag
        )
        self.pipeline.config = self.config
        self.pipeline.require_approval = self.require_approval

        delta_hours = (self.current_time - self.sim.now).total_seconds() / 3600.0
        if delta_hours > 1e-6:
            self.sensor_source.hours = delta_hours
        elif self._pending_time_sync and len(self.sensor_source.history) >= 6:
            self.sensor_source.hours = 0.0
        else:
            self.current_time = self.sim.now + timedelta(hours=1)
            self.sensor_source.hours = 1.0
        self._pending_time_sync = False

        report = self.pipeline.run(
            report_date=self.current_time.date(),
            apply_actions=apply_auto_actions,
            reference_time=self.current_time,
        )
        if abs((self.current_time - self.sim.now).total_seconds()) < 1e-3:
            self.sim.now = self.current_time
        for ap in report.approvals:
            if ap.approval_id is not None and int(ap.approval_id) not in self._preexisting_pending_ids:
                self._session_approval_ids.add(int(ap.approval_id))
        self.last_weather_mode = eff_mode
        if live_flag and report.climate is not None and report.climate.is_fallback_data:
            self.last_weather_fallback_reason = (
                self.pipeline.weather.last_error
                or "Canlı hava durumu sağlayıcısına ulaşılamadı; simüle (mock) veriye düşüldü."
            )
        else:
            self.last_weather_fallback_reason = None
        self.last_report = report
        self._refresh_forecast_cache(
            weather_mode=eff_mode,
            weather_scenario=weather_scenario,
            custom_weather=custom_weather,
            days=5,
            weather_service=self.pipeline.weather,
        )
        return report

    # ---- HITL Onay & Cooldown Yönetimi ----
    def resolve_hitl(
        self,
        approval_id: int,
        status: Literal["approved", "rejected", "modified"],
        modified_amount: Optional[float] = None,
        modified_products_kg_da: Optional[Dict[str, float]] = None,
        modified_nutrients_kg_da: Optional[Dict[str, float]] = None,
        reason: str = "",
        apply_actions: bool = True,
    ) -> ApprovalRecord:
        decision = UserDecision(
            status=status,
            modified_amount=modified_amount,
            modified_products_kg_da=modified_products_kg_da,
            modified_nutrients_kg_da=modified_nutrients_kg_da,
            reason=reason,
        )
        rec = self.pipeline.resolve_approval(
            approval_id=approval_id,
            decision=decision,
            decided_ts=self.current_time,
            apply_actions=apply_actions,
        )
        # Uygulanan suyun toprağa kademeli sızmasını görmek için kısa simülasyon adımı (isteğe bağlı değil,
        # bekleyen havuza eklendi; son rapordaki onay listesini de güncel tutalım)
        if self.last_report is not None:
            new_approvals = [rec if a.approval_id == approval_id else a for a in self.last_report.approvals]
            new_actions = [self._sync_action_item(a, rec) for a in self.last_report.actions]
            self.last_report = self.last_report.model_copy(
                update={"approvals": new_approvals, "actions": new_actions}
            )
        return rec

    @staticmethod
    def _sync_action_item(item: ActionItem, rec: ApprovalRecord) -> ActionItem:
        if item.approval_id != rec.approval_id:
            return item
        if rec.status == "approved":
            return item.model_copy(
                update={
                    "title": item.title.replace("ONAY BEKLİYOR", "ONAYLANDI"),
                    "amount": rec.effective_amount,
                    "approval_status": "approved",
                    "reason": (item.reason + (f" [Onay: {rec.user_reason}]" if rec.user_reason else "")).strip(),
                }
            )
        if rec.status == "modified":
            return item.model_copy(
                update={
                    "title": item.title.replace("ONAY BEKLİYOR", "DOZ DÜZENLENDİ"),
                    "amount": rec.effective_amount,
                    "approval_status": "modified",
                    "reason": (
                        f"Önerilen {rec.proposed_amount:g} -> düzenlenen {rec.effective_amount:g} {rec.unit}."
                        + (f" Gerekçe: {rec.user_reason}" if rec.user_reason else "")
                    ),
                }
            )
        if rec.status == "rejected":
            return item.model_copy(
                update={
                    "kind": "bilgi",
                    "title": f"{'Sulama' if rec.action_type == 'sulama' else 'Gübreleme'} (REDDEDİLDİ)",
                    "amount": 0.0,
                    "approval_status": "rejected",
                    "reason": rec.user_reason or "Kullanıcı tarafından reddedildi.",
                }
            )
        return item

    def cooldown_overview(self) -> List[Dict[str, Any]]:
        snap = SensorSnapshot(
            moisture_pct=max(0.0, min(100.0, round(self.sim.moisture, 2))),
            n_ppm=max(0.0, round(self.sim.n, 2)),
            p_ppm=max(0.0, round(self.sim.p, 2)),
            k_ppm=max(0.0, round(self.sim.k, 2)),
            ec_ds_m=max(0.0, round(self.sim.ec, 3)),
            ph=max(0.0, min(14.0, round(self.sim.ph, 2))),
        )
        cards: List[Dict[str, Any]] = []
        for act in ("sulama", "gubreleme"):
            act_t: ActionType = act  # type: ignore[assignment]
            ev = self.cooldown.evaluate(self.config.crop, act_t, snap, now=self.current_time)
            mem = self.cooldown.get_last_state(self.config.crop, act_t)
            cards.append({
                "action_type": act_t,
                "evaluation": ev,
                "memory": mem,
            })
        return cards

    def clear_cooldown_memory(self, action_type: Optional[ActionType] = None) -> None:
        self.cooldown.clear(crop=self.config.crop, action_type=action_type)

    def pending_approvals(self) -> List[ApprovalRecord]:
        return self.hitl.pending(crop=self.config.crop)

    def split_pending_approvals(self) -> Tuple[List[ApprovalRecord], List[ApprovalRecord]]:
        """Bekleyen onayları aktif oturuma ait olanlar ve eski oturumlardan kalanlar olarak ayırır."""
        all_pending = self.pending_approvals()
        active: List[ApprovalRecord] = []
        stale: List[ApprovalRecord] = []
        for rec in all_pending:
            if rec.approval_id is not None and int(rec.approval_id) in self._session_approval_ids:
                active.append(rec)
            else:
                stale.append(rec)
        return active, stale

    def clear_stale_pending_approvals(
        self,
        reason: str = "Eski oturumdan kalan bekleyen kayıt arayüz üzerinden temizlendi.",
    ) -> int:
        """Eski oturumlardan biriken bekleyen onayları cooldown hafızasını etkilemeden reddedilmiş olarak kapatır."""
        _, stale = self.split_pending_approvals()
        cleared = 0
        for rec in stale:
            if rec.approval_id is None:
                continue
            resolved = self.hitl.resolve(
                approval_id=rec.approval_id,
                decision=UserDecision(status="rejected", reason=reason),
                decided_ts=self.current_time,
            )
            self._preexisting_pending_ids.discard(int(rec.approval_id))
            if self.last_report is not None:
                new_approvals = [
                    resolved if a.approval_id == rec.approval_id else a
                    for a in self.last_report.approvals
                ]
                new_actions = [self._sync_action_item(a, resolved) for a in self.last_report.actions]
                self.last_report = self.last_report.model_copy(
                    update={"approvals": new_approvals, "actions": new_actions}
                )
            cleared += 1
        return cleared

    # ---- Kompakt Hava Durumu Şeridi ----
    def _build_forecast_cache_key(
        self,
        weather_mode: Literal["simulation", "live"],
        weather_scenario: str,
        custom_weather: Optional[Dict[str, float]],
        days: int,
    ) -> Tuple[Any, ...]:
        custom_key = (
            tuple(sorted((str(k), round(float(v), 3)) for k, v in custom_weather.items()))
            if custom_weather
            else None
        )
        has_ow_key = bool((os.getenv("OPENWEATHER_API_KEY") or "").strip()) if weather_mode == "live" else None
        return (
            weather_mode,
            weather_scenario,
            round(float(self.config.latitude), 3),
            round(float(self.config.longitude), 3),
            custom_key,
            int(days),
            has_ow_key,
        )

    def _refresh_forecast_cache(
        self,
        weather_mode: Literal["simulation", "live"] = "simulation",
        weather_scenario: str = "ilik_acik",
        custom_weather: Optional[Dict[str, float]] = None,
        days: int = 5,
        weather_service: Optional[WeatherService] = None,
    ) -> List[WeatherData]:
        live_flag = weather_mode == "live"
        cache_key = self._build_forecast_cache_key(weather_mode, weather_scenario, custom_weather, days)
        svc = weather_service or build_weather_service(
            weather_mode, weather_scenario, custom_weather, use_live=live_flag
        )
        try:
            items = svc.get_forecast(
                self.config.latitude,
                self.config.longitude,
                hours=max(24, int(days) * 24),
            )
            if live_flag and (not items or any(bool(x.is_fallback) for x in items)):
                self._forecast_fallback_reason = (
                    svc.last_error
                    or "Canlı hava durumu tahmini alınamadı; simüle (mock) veriye düşüldü."
                )
            else:
                self._forecast_fallback_reason = None
        except Exception as exc:
            logger.warning("Hava durumu tahmini şeridi alınamadı: %s", exc)
            items = []
            self._forecast_fallback_reason = f"Hava tahmini alınırken beklenmeyen hata: {exc}" if live_flag else None
        self._forecast_cache_key = cache_key
        self._forecast_cache = list(items)
        return self._forecast_cache

    @staticmethod
    def _weather_icon_and_note(temp_min: float, temp_max: float, rain_mm: float, wind_ms: float, humidity: float, desc: str) -> Tuple[str, str]:
        if rain_mm >= 10.0:
            return "🌧️", "Kuvvetli Yağış"
        if rain_mm >= 0.5:
            return "🌦️", "Yağışlı"
        if temp_min <= 1.0:
            return "❄️", "Soğuk / Don"
        if wind_ms >= 6.0:
            return "💨", "Rüzgarlı"
        if temp_max >= 33.0:
            return "☀️", "Çok Sıcak"
        if humidity >= 75.0:
            return "⛅", "Bulutlu"
        clean_desc = (desc or "").strip()
        if clean_desc and clean_desc.lower() != "simüle edilmiş veri":
            return "🌤️", clean_desc.capitalize()
        return "☀️", "Açık"

    def get_weather_strip(
        self,
        weather_mode: Literal["simulation", "live"] = "simulation",
        weather_scenario: str = "ilik_acik",
        custom_weather: Optional[Dict[str, float]] = None,
        days: int = 5,
    ) -> Dict[str, Any]:
        """Ana ekran için kompakt günlük/saatlik hava durumu kart verisi döndürür."""
        cache_key = self._build_forecast_cache_key(weather_mode, weather_scenario, custom_weather, days)
        if self._forecast_cache_key != cache_key or not self._forecast_cache:
            self._refresh_forecast_cache(
                weather_mode=weather_mode,
                weather_scenario=weather_scenario,
                custom_weather=custom_weather,
                days=days,
            )

        items = self._forecast_cache
        loc_label = f"{self.city}, {self.country}" if self.city and self.country else (self.city or "")
        if not items:
            return {
                "source_label": "Simüle (Mock)",
                "is_live": False,
                "requested_live": weather_mode == "live",
                "fallback_reason": self._forecast_fallback_reason if weather_mode == "live" else None,
                "location_label": loc_label,
                "cards": [],
            }

        first = items[0]
        is_fallback = any(bool(x.is_fallback) for x in items)
        source_label = format_weather_source(first.source, is_fallback)
        is_live = source_label == "OpenWeatherMap"

        by_day: "OrderedDict[date, List[WeatherData]]" = OrderedDict()
        for pt in items:
            d_key = pt.timestamp.date()
            by_day.setdefault(d_key, []).append(pt)

        today_date = items[0].timestamp.date()
        cards: List[Dict[str, Any]] = []

        if len(by_day) >= 2:
            for idx, (d_key, pts) in enumerate(list(by_day.items())[:days]):
                t_min = min(p.temp_min_c if p.temp_min_c is not None else p.temp_c for p in pts)
                t_max = max(p.temp_max_c if p.temp_max_c is not None else p.temp_c for p in pts)
                rain = round(sum(p.rain_mm for p in pts), 1)
                wind = round(sum(p.wind_ms for p in pts) / len(pts), 1)
                hum = round(sum(p.humidity for p in pts) / len(pts))
                desc = next((p.description for p in pts if p.description and p.description != "simüle edilmiş veri"), "")
                icon, note = self._weather_icon_and_note(t_min, t_max, rain, wind, hum, desc)
                day_lbl = "Bugün" if (idx == 0 and d_key == today_date) else _TR_WEEKDAYS[d_key.weekday()]
                date_lbl = f"{d_key.day} {_TR_MONTHS[d_key.month]}"
                cards.append({
                    "day_label": day_lbl,
                    "date_label": date_lbl,
                    "icon": icon,
                    "note": note,
                    "temp_min_c": round(t_min, 1),
                    "temp_max_c": round(t_max, 1),
                    "rain_mm": rain,
                    "wind_ms": wind,
                    "humidity": hum,
                })
        else:
            for pt in items[:6]:
                t_min = pt.temp_min_c if pt.temp_min_c is not None else pt.temp_c
                t_max = pt.temp_max_c if pt.temp_max_c is not None else pt.temp_c
                rain = round(pt.rain_mm, 1)
                wind = round(pt.wind_ms, 1)
                hum = round(pt.humidity)
                icon, note = self._weather_icon_and_note(t_min, t_max, rain, wind, hum, pt.description)
                d_key = pt.timestamp.date()
                cards.append({
                    "day_label": pt.timestamp.strftime("%H:%M"),
                    "date_label": f"{d_key.day} {_TR_MONTHS[d_key.month]}",
                    "icon": icon,
                    "note": note,
                    "temp_min_c": round(t_min, 1),
                    "temp_max_c": round(t_max, 1),
                    "rain_mm": rain,
                    "wind_ms": wind,
                    "humidity": hum,
                })

        return {
            "source_label": source_label,
            "is_live": is_live,
            "requested_live": weather_mode == "live",
            "fallback_reason": self._forecast_fallback_reason if (weather_mode == "live" and not is_live) else None,
            "location_label": loc_label,
            "cards": cards,
        }

    def approval_history(self, limit: int = 25, status: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.log_store.recent_approvals(limit=limit, crop=self.config.crop, status=status)

    def decision_history(self, limit: int = 25) -> List[Dict[str, Any]]:
        return self.log_store.recent_decisions(limit=limit, crop=self.config.crop)

    # ---- Doğrudan RAG Soru-Cevap ----
    def ask_knowledge_base(self, question: str, crop: Optional[str] = None, k: int = 4) -> Dict[str, Any]:
        vs = self.pipeline.vector_store
        if vs is None:
            return {
                "answer": "Vektör deposu şu anda yüklü değil.",
                "citations": [],
                "evidences": [],
            }
        ans = vs.answer(question, crop=crop or self.config.crop, k=k)
        return {
            "answer": ans.text,
            "citations": ans.citations,
            "evidences": [
                {
                    "ref": e.ref,
                    "source": e.source,
                    "section": e.section,
                    "score": e.score,
                    "text": e.text,
                }
                for e in ans.response.evidences
            ],
        }

    # ---- Sabit Takvim Karşılaştırma Simülasyonu ----
    def run_schedule_comparison(
        self,
        crop: Optional[str] = None,
        stage: Optional[str] = None,
        days: int = 21,
        area_da: Optional[float] = None,
        climate_profile: str = "degisken",
        fixed_schedule: Optional[FixedScheduleConfig] = None,
        seed: int = 42,
        partial_refill: bool = False,
    ) -> BenchmarkResult:
        res = run_benchmark(
            crop=crop or self.config.crop,
            stage=stage or self.config.stage_obj.key,
            days=days,
            area_da=area_da if area_da is not None else self.config.area_da,
            climate_profile=climate_profile,
            fixed_schedule=fixed_schedule,
            cooldown_config=self.cooldown_config,
            irrigation_efficiency=self.config.irrigation_efficiency,
            seed=seed,
            partial_refill=partial_refill,
        )
        self.last_benchmark = res
        return res

    def close(self) -> None:
        self.log_store.close()
