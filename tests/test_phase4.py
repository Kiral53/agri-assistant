"""FAZ 4 birim testleri: Human-in-the-Loop (HITL) Onay Mekanizması ve Cooldown & Durum Hafızası.

Kapsanan senaryolar:
  1. Onay bekliyor (`pending`) ve sonradan asenkron çözümleme (`resolve_approval`)
  2. Onaylandı (`approved`) + SQLite kalıcılığı + kapalı döngü uygulama
  3. Reddedildi (`rejected`) + uygulanmama ve hafızayı kirletmeme garantisi
  4. Doz düzenlendi (`modified`) - sulama ve gübreleme doz/ürün düzenleme + deterministik baz korunumu
  5. Cooldown aktif / bastırıldı (`active` / `suppressed`) + örnekler arası SQLite hafıza kalıcılığı
  6. Cooldown bozuldu (`broken_by_threshold`: nem düşüşü, kritik nem eşiği, NPK düşüşü) ve süre dolması (`expired`)
  7. Etkileşimli CLI onay yöneticisi (`CLIApprovalHandler`) ve şema doğrulamaları
  8. Eşik ve sensör anomalisi tabanlı HITL tetikleyicileri (rutin akışın kilitlenmemesi, anomali ve bölünmüş/yüksek doz)

Çalıştırma: proje kökünden `python -m pytest tests -q`
"""
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import List

import pytest
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from data.logger import LogStore
from tools.calculator import SoilProperties
from tools.iot_mock import SoilSensorSimulator
from tools.weather import MockWeatherProvider, WeatherService
from workflow.cooldown import CooldownConfig, CooldownManager, SensorSnapshot
from workflow.hitl import ApprovalProposal, CLIApprovalHandler, HITLTriggerConfig, UserDecision
from workflow.pipeline import AgriPipeline, FieldConfig, SimulatedSensorSource, StaticSensorSource
from workflow.report import STEP_ORDER


T0 = datetime(2026, 7, 15, 8, 0)


def _weather(base_temp: float = 30.0, amp: float = 8.0, humidity: float = 35.0, rain_mm: float = 0.0) -> WeatherService:
    return WeatherService(providers=[MockWeatherProvider(base_temp=base_temp, amp=amp, humidity=humidity, rain_mm=rain_mm)])


def _static_readings(
    moisture: float = 24.0,
    npk: tuple[float, float, float] = (20.0, 10.0, 90.0),
    ec: float = 1.2,
    ph: float = 6.5,
    ts: datetime = T0,
    n_points: int = 6,
    temp: float = 26.0,
) -> list[dict]:
    # Hafif dalgalanma ekleyerek sensör ajanının "donmuş sensör" uyarısı üretmesini önler
    offsets = [-0.15, -0.05, 0.10, -0.10, 0.15, 0.0]
    return [
        {
            "timestamp": ts - timedelta(hours=n_points - 1 - i),
            "moisture": round(moisture + offsets[i % len(offsets)], 2),
            "n": npk[0],
            "p": npk[1],
            "k": npk[2],
            "ec": ec,
            "ph": ph,
            "temp": temp,
        }
        for i in range(n_points)
    ]


def _make_sim_pipeline(
    logs: LogStore,
    require_approval: bool = True,
    approval_handler=None,
    cooldown_config: CooldownConfig | None = None,
    moisture: float = 24.0,
    npk: tuple[float, float, float] = (20.0, 10.0, 90.0),
) -> AgriPipeline:
    sim = SoilSensorSimulator(initial_moisture=moisture, npk=npk, start=T0 - timedelta(hours=24), seed=7)
    cfg = FieldConfig(crop="domates", days_since_sowing=70, area_da=5.0, irrigation_efficiency=0.90)
    return AgriPipeline(
        cfg,
        weather=_weather(),
        sensor_source=SimulatedSensorSource(sim),
        vector_store=None,
        llm=None,
        log_store=logs,
        require_approval=require_approval,
        approval_handler=approval_handler,
        cooldown_config=cooldown_config,
    )


# ----------------------------------------------------------------------------
# 1. Onay Bekliyor (Pending) + Asenkron Karar Çözümleme
# ----------------------------------------------------------------------------
def test_hitl_pending_blocks_execution_until_resolved():
    logs = LogStore(":memory:")
    pipe = _make_sim_pipeline(logs, require_approval=True, approval_handler=None)
    n_before = pipe.sensor_source.sim.n

    report = pipe.run(reference_time=T0, apply_actions=True)

    assert [s.name for s in report.steps] == STEP_ORDER
    assert report.hitl_enabled is True
    pending = report.pending_approvals()
    assert len(pending) == 2
    assert {p.action_type for p in pending} == {"sulama", "gubreleme"}

    # apply_actions=True verilse bile onay bekleyen eylemler simülatöre uygulanmaz ve hafızaya yazılmaz
    # (sim.n yalnızca 24 saatlik doğal bitki alımı kadar azalır: n_before - 24 * n_uptake_per_hour)
    expected_n_uptake_only = n_before - pipe.sensor_source.hours * pipe.sensor_source.sim.cfg.n_uptake_per_hour
    assert pipe.sensor_source.sim.total_irrigation_mm == 0.0
    assert pipe.sensor_source.sim.n == pytest.approx(expected_n_uptake_only)
    assert pipe.cooldown.get_last_state("domates", "sulama") is None
    assert pipe.cooldown.get_last_state("domates", "gubreleme") is None

    # SQLite approval_logs ve decision_logs kontrolü
    db_pending = logs.recent_approvals(status="pending")
    assert len(db_pending) == 2
    assert all(r["final_amount"] is None and r["decided_ts"] is None for r in db_pending)
    decision_actions = [d["action"] for d in logs.recent_decisions()]
    assert "sulama_onay_bekliyor" in decision_actions
    assert "gubreleme_onay_bekliyor" in decision_actions
    assert "ONAY BEKLİYOR" in report.to_markdown()

    # Şimdi bekleyen sulama önerisini asenkron olarak onaylayalım
    irr_rec = report.approval_for("sulama")
    assert irr_rec is not None and irr_rec.approval_id is not None
    resolved = pipe.resolve_approval(
        irr_rec.approval_id,
        UserDecision(status="approved", reason="Tarla kontrol edildi, sulama başlasın"),
        decided_ts=T0 + timedelta(minutes=30),
        apply_actions=True,
    )
    assert resolved.status == "approved"
    assert resolved.final_amount == pytest.approx(irr_rec.proposed_amount)
    assert pipe.sensor_source.sim.total_irrigation_mm == pytest.approx(report.irrigation["net_mm"])
    assert pipe.cooldown.get_last_state("domates", "sulama") is not None
    assert len(logs.recent_approvals(status="pending")) == 1  # yalnızca gübreleme kaldı

    # Aynı onay kaydı ikinci kez değiştirilemez
    with pytest.raises(ValueError):
        pipe.resolve_approval(irr_rec.approval_id, UserDecision(status="rejected", reason="iptal"))


# ----------------------------------------------------------------------------
# 2. Onaylandı (Approved)
# ----------------------------------------------------------------------------
def test_hitl_approved_persists_and_applies():
    logs = LogStore(":memory:")
    seen_proposals: List[ApprovalProposal] = []

    def approve_all(proposal: ApprovalProposal) -> UserDecision:
        seen_proposals.append(proposal)
        return UserDecision(status="approved", reason=f"{proposal.action_type} dozu uygun")

    pipe = _make_sim_pipeline(logs, approval_handler=approve_all)
    n_before = pipe.sensor_source.sim.n
    report = pipe.run(reference_time=T0, apply_actions=True)

    assert len(seen_proposals) == 2
    assert all(a.status == "approved" for a in report.approvals)

    # Sulama ve gübreleme simülatöre uygulandı
    assert pipe.sensor_source.sim.total_irrigation_mm == pytest.approx(report.irrigation["net_mm"])
    assert pipe.sensor_source.sim.n > n_before

    # SQLite approval_logs kontrolü
    db_rows = logs.recent_approvals(status="approved")
    assert len(db_rows) == 2
    for row in db_rows:
        assert row["status"] == "approved"
        assert row["final_amount"] == pytest.approx(row["proposed_amount"])
        assert "dozu uygun" in row["user_reason"]

    # SQLite decision_logs kontrolü
    dec_rows = logs.recent_decisions()
    assert {"sulama_onaylandi", "gubreleme_onaylandi"} <= {d["action"] for d in dec_rows}
    ctx = json.loads(dec_rows[0]["context"])
    assert ctx["decision"] == "approved" and "dozu uygun" in ctx["user_reason"]

    # Durum hafızası (action_state_memory) sensör anlık görüntüsüyle kaydedildi
    mem_irr = logs.get_action_memory("domates", "sulama")
    assert mem_irr is not None
    assert mem_irr["decision_status"] == "approved"
    assert mem_irr["moisture"] == pytest.approx(report.sensor.moisture_pct)


# ----------------------------------------------------------------------------
# 3. Reddedildi (Rejected)
# ----------------------------------------------------------------------------
def test_hitl_rejected_does_not_apply_or_trigger_cooldown():
    logs = LogStore(":memory:")

    def reject_all(proposal: ApprovalProposal) -> UserDecision:
        return UserDecision(status="rejected", reason="Pompa bakımda, işlem iptal")

    pipe = _make_sim_pipeline(logs, approval_handler=reject_all)
    n_before = pipe.sensor_source.sim.n
    report = pipe.run(reference_time=T0, apply_actions=True)

    assert all(a.status == "rejected" for a in report.approvals)
    assert all(
        a.approval_status == "rejected"
        for a in report.actions
        if a.approval_id is not None
    )
    expected_n_uptake_only = n_before - pipe.sensor_source.hours * pipe.sensor_source.sim.cfg.n_uptake_per_hour
    assert pipe.sensor_source.sim.total_irrigation_mm == 0.0
    assert pipe.sensor_source.sim.n == pytest.approx(expected_n_uptake_only)

    # Reddedilen işlem uygulanmadığı için durum hafızasına (cooldown) yazılmaz
    assert logs.get_action_memory("domates", "sulama") is None
    assert logs.get_action_memory("domates", "gubreleme") is None

    db_rejected = logs.recent_approvals(status="rejected")
    assert len(db_rejected) == 2
    assert all(r["final_amount"] == 0.0 and r["user_reason"] == "Pompa bakımda, işlem iptal" for r in db_rejected)
    assert {"sulama_reddedildi", "gubreleme_reddedildi"} <= {d["action"] for d in logs.recent_decisions()}


# ----------------------------------------------------------------------------
# 4. Doz Düzenlendi (Modified)
# ----------------------------------------------------------------------------
def test_hitl_modified_dose_updates_execution_logs_and_memory():
    logs = LogStore(":memory:")

    def modify_handler(proposal: ApprovalProposal) -> UserDecision:
        if proposal.action_type == "sulama":
            return UserDecision(
                status="modified",
                modified_amount=15.0,  # 15 mm brüt -> %90 randımanla 13.5 mm net
                reason="Su deposu kısıtlı, 15 mm brüt uygulanacak",
            )
        return UserDecision(
            status="modified",
            modified_products_kg_da={"Üre (46-0-0)": 4.0, "Potasyum Sülfat (0-0-50)": 6.0},
            reason="Yalnızca üst gübre (Üre + K2SO4) verilecek",
        )

    pipe = _make_sim_pipeline(logs, approval_handler=modify_handler)
    n_before = pipe.sensor_source.sim.n
    p_before = pipe.sensor_source.sim.p
    report = pipe.run(reference_time=T0, apply_actions=True)

    # Deterministik FAO-56 hesaplama çıktısı bozulmadan korunur
    assert report.irrigation["gross_mm"] != 15.0

    ap_irr = report.approval_for("sulama")
    ap_fert = report.approval_for("gubreleme")
    assert ap_irr is not None and ap_irr.status == "modified"
    assert ap_irr.proposed_amount == pytest.approx(report.irrigation["gross_mm"])
    assert ap_irr.final_amount == pytest.approx(15.0)
    assert ap_irr.final_details["net_mm"] == pytest.approx(13.5)
    assert ap_irr.final_details["total_volume_m3"] == pytest.approx(75.0)  # 15 mm * 5 da

    assert ap_fert is not None and ap_fert.status == "modified"
    assert ap_fert.final_amount == pytest.approx(10.0)  # 4 + 6 kg/da
    assert ap_fert.final_details["nutrients_kg_da"]["N"] == pytest.approx(4.0 * 0.46, abs=0.02)
    assert ap_fert.final_details["nutrients_kg_da"]["P2O5"] == 0.0
    assert ap_fert.final_details["nutrients_kg_da"]["K2O"] == pytest.approx(6.0 * 0.50, abs=0.02)

    # Simülatöre önerilen değil, DÜZENLENEN dozlar uygulandı
    # (P2O5 0 olduğu için P gübreyle artmadı; yalnızca 24 saatlik doğal bitki alımı kadar azaldı)
    expected_p_uptake_only = p_before - pipe.sensor_source.hours * pipe.sensor_source.sim.cfg.p_uptake_per_hour
    assert pipe.sensor_source.sim.total_irrigation_mm == pytest.approx(13.5)
    assert pipe.sensor_source.sim.n > n_before
    assert pipe.sensor_source.sim.p == pytest.approx(expected_p_uptake_only)

    # Rapordaki eylemler düzenlenen miktarı taşır
    irr_action = next(a for a in report.actions if a.kind == "sulama")
    assert irr_action.approval_status == "modified" and irr_action.amount == pytest.approx(15.0)

    # SQLite kalıcılığı
    db_mod = logs.recent_approvals(status="modified")
    assert len(db_mod) == 2
    assert {"sulama_duzenlendi", "gubreleme_duzenlendi"} <= {d["action"] for d in logs.recent_decisions()}
    mem_irr = logs.get_action_memory("domates", "sulama")
    assert mem_irr["applied_amount"] == pytest.approx(15.0) and mem_irr["decision_status"] == "modified"


def test_user_decision_and_cli_handler_validation():
    with pytest.raises(ValidationError):
        UserDecision(status="modified", reason="doz unutuldu")

    answers = iter(["d", "18.5", "Manuel ayar"])
    outputs: List[str] = []
    cli = CLIApprovalHandler(input_fn=lambda _: next(answers), output_fn=outputs.append)
    prop = ApprovalProposal(
        created_ts=T0, crop="domates", stage="ciceklenme", action_type="sulama",
        proposed_amount=30.0, unit="mm (brüt)", proposed_details={"efficiency": 0.9, "area_da": 2.0},
        system_reason="Nem düşük",
        sensor_snapshot=SensorSnapshot(moisture_pct=24.0, n_ppm=20.0, p_ppm=10.0, k_ppm=90.0),
    )
    dec = cli(prop)
    assert dec.status == "modified" and dec.modified_amount == pytest.approx(18.5)
    assert dec.reason == "Manuel ayar" and outputs


# ----------------------------------------------------------------------------
# 5. Cooldown Aktif (Bastırıldı / Suppressed) + SQLite Hafıza Kalıcılığı
# ----------------------------------------------------------------------------
def test_cooldown_suppresses_repeated_recommendation_across_runs():
    logs = LogStore(":memory:")
    cd_cfg = CooldownConfig(
        irrigation_cooldown_hours=12.0,
        fertilization_cooldown_hours=72.0,
        moisture_drop_threshold_pct=4.0,
        n_drop_threshold_ppm=8.0,
    )
    handler_calls: List[str] = []

    def approve_and_count(p: ApprovalProposal) -> UserDecision:
        handler_calls.append(p.action_type)
        return UserDecision(status="approved", reason="İlk uygulama onayı")

    cfg = FieldConfig(crop="domates", stage="ciceklenme", area_da=2.0)
    src1 = StaticSensorSource(_static_readings(moisture=25.0, npk=(25.0, 15.0, 120.0), ts=T0))
    pipe1 = AgriPipeline(
        cfg, weather=_weather(), sensor_source=src1, vector_store=None, llm=None,
        log_store=logs, approval_handler=approve_and_count, cooldown_config=cd_cfg,
    )
    r1 = pipe1.run(reference_time=T0)
    assert handler_calls == ["sulama", "gubreleme"]
    assert all(a.status == "approved" for a in r1.approvals)

    # 4 saat sonra: yeni bir AgriPipeline örneği aynı SQLite veritabanına bağlanıyor;
    # nem yalnızca %1.0 düştü (25 -> 24, kritik %22 üstünde), NPK neredeyse aynı -> BASTIRILMALI
    handler_calls.clear()
    t1 = T0 + timedelta(hours=4)
    src2 = StaticSensorSource(_static_readings(moisture=24.0, npk=(24.5, 14.8, 119.0), ts=t1))
    pipe2 = AgriPipeline(
        cfg, weather=_weather(), sensor_source=src2, vector_store=None, llm=None,
        log_store=logs, approval_handler=approve_and_count, cooldown_config=cd_cfg,
    )
    r2 = pipe2.run(reference_time=t1)

    assert handler_calls == []  # Cooldown bastırdığı için HITL onayına hiç düşmedi
    assert r2.approvals == []
    cd_irr = r2.cooldown_for("sulama")
    cd_fert = r2.cooldown_for("gubreleme")
    assert cd_irr is not None and cd_irr.suppressed is True and cd_irr.status == "active"
    assert cd_irr.remaining_hours == pytest.approx(8.0, abs=0.1)
    assert cd_fert is not None and cd_fert.suppressed is True and cd_fert.status == "active"
    assert cd_fert.remaining_hours == pytest.approx(68.0, abs=0.1)

    suppressed_actions = [a for a in r2.actions if a.approval_status == "suppressed"]
    assert len(suppressed_actions) == 2
    assert any("Cooldown aktif" in w for w in r2.warnings)
    assert "Cooldown aktif" in r2.to_markdown()
    assert {"sulama_bastirildi", "gubreleme_bastirildi"} <= {d["action"] for d in logs.recent_decisions()}


# ----------------------------------------------------------------------------
# 6. Cooldown Bozuldu (Eşik Değişimi & Süre Dolması)
# ----------------------------------------------------------------------------
def test_cooldown_breaks_on_moisture_or_npk_threshold_and_time_expiry():
    logs = LogStore(":memory:")
    cd_cfg = CooldownConfig(
        irrigation_cooldown_hours=12.0,
        fertilization_cooldown_hours=72.0,
        moisture_drop_threshold_pct=4.0,
        n_drop_threshold_ppm=8.0,
    )
    cfg = FieldConfig(crop="domates", stage="ciceklenme", area_da=2.0)

    def auto_ok(_: ApprovalProposal) -> UserDecision:
        return UserDecision(status="approved", reason="Onay")

    # Başlangıç (t0): nem %26.0, N=25, P=15, K=120 -> onaylandı ve hafızaya kaydedildi
    pipe = AgriPipeline(
        cfg, weather=_weather(),
        sensor_source=StaticSensorSource(_static_readings(moisture=26.0, npk=(25.0, 15.0, 120.0), ts=T0)),
        vector_store=None, llm=None, log_store=logs, approval_handler=auto_ok, cooldown_config=cd_cfg,
    )
    pipe.run(reference_time=T0)

    # Senaryo 6a: Yalnızca 3 saat geçti (< 12s), ancak ani nem kaybı (%26 -> %20, düşüş %6 >= %4)
    # ve şiddetli azot yıkanması (N: 25 -> 14, düşüş 11 >= 8 ppm) -> İKİSİ DE COOLDOWN'U KIRAR
    t_break = T0 + timedelta(hours=3)
    pipe.sensor_source = StaticSensorSource(_static_readings(moisture=20.0, npk=(14.0, 15.0, 120.0), ts=t_break))
    r_break = pipe.run(reference_time=t_break)

    cd_irr = r_break.cooldown_for("sulama")
    cd_fert = r_break.cooldown_for("gubreleme")
    assert cd_irr is not None and cd_irr.status == "broken_by_threshold" and not cd_irr.suppressed
    assert cd_irr.deltas["moisture_drop_pct"] == pytest.approx(6.0, abs=0.2)
    assert cd_fert is not None and cd_fert.status == "broken_by_threshold" and not cd_fert.suppressed
    assert cd_fert.deltas["n_drop_ppm"] == pytest.approx(11.0, abs=0.2)
    assert len(r_break.approvals) == 2 and all(a.status == "approved" for a in r_break.approvals)

    # Senaryo 6b: Süre dolması (t_break + 13 saat): sulama süresi doldu (13 >= 12s -> expired),
    # gübreleme süresi henüz dolmadı (13 < 72s -> active/suppressed)
    t_exp = t_break + timedelta(hours=13)
    pipe.sensor_source = StaticSensorSource(_static_readings(moisture=20.0, npk=(14.0, 15.0, 120.0), ts=t_exp))
    r_exp = pipe.run(reference_time=t_exp)

    assert r_exp.cooldown_for("sulama").status == "expired"
    assert not r_exp.cooldown_for("sulama").suppressed
    assert r_exp.cooldown_for("gubreleme").status == "active"
    assert r_exp.cooldown_for("gubreleme").suppressed
    assert [a.action_type for a in r_exp.approvals] == ["sulama"]


def test_cooldown_breaks_when_crossing_critical_moisture_even_with_small_drop():
    mgr = CooldownManager(CooldownConfig(irrigation_cooldown_hours=24.0, moisture_drop_threshold_pct=5.0))
    # Domates için kritik nem %22.0: %22.8'den %21.3'e düşüş (%1.5 < %5.0 eşik, ama kritik sınırı geçti)
    mgr.record_applied(
        crop="domates", action_type="sulama", applied_amount=20.0, unit="mm (brüt)",
        sensor_snapshot=SensorSnapshot(moisture_pct=22.8, n_ppm=30.0, p_ppm=15.0, k_ppm=140.0),
        ts=T0,
    )
    ev = mgr.evaluate(
        crop="domates", action_type="sulama",
        current_sensor=SensorSnapshot(moisture_pct=21.3, n_ppm=30.0, p_ppm=15.0, k_ppm=140.0),
        now=T0 + timedelta(hours=2),
    )
    assert ev.status == "broken_by_threshold" and not ev.suppressed
    assert "kritik sınırın" in ev.reason


# ----------------------------------------------------------------------------
# 8. Eşik ve Sensör Anomalisi Tabanlı HITL Tetikleyicileri
# ----------------------------------------------------------------------------
class _TrackingSensorSource(StaticSensorSource):
    """Testlerde uygulanan sulama/gübreleme eylemlerini izler."""

    def __init__(self, readings):
        super().__init__(readings)
        self.irrigations: List[float] = []
        self.fertilizations: List[tuple[float, float, float]] = []

    def apply_irrigation(self, net_mm: float) -> None:
        self.irrigations.append(net_mm)

    def apply_fertilizer(self, n: float, p2o5: float, k2o: float) -> None:
        self.fertilizations.append((n, p2o5, k2o))


def test_hitl_triggers_do_not_lock_routine_low_risk_decisions():
    logs = LogStore(":memory:")
    handler_calls: List[str] = []

    def counting_handler(proposal: ApprovalProposal) -> UserDecision:
        handler_calls.append(proposal.action_type)
        return UserDecision(status="approved", reason="Onay")

    # Rutin / düşük riskli senaryo: domates ekim evresi (~18-20 mm brüt sulama, ~12.3 kg/da ticari gübre, split yok)
    cfg = FieldConfig(
        crop="domates",
        stage="ekim",
        area_da=2.0,
        soil=SoilProperties(field_capacity_pct=34.0, wilting_point_pct=10.0),
        irrigation_efficiency=0.90,
    )
    src = _TrackingSensorSource(
        _static_readings(moisture=28.2, npk=(45.0, 25.0, 180.0), ec=1.2, ph=6.5, temp=24.0, ts=T0)
    )
    pipe = AgriPipeline(
        cfg,
        weather=_weather(base_temp=22.0, amp=6.0, humidity=55.0, rain_mm=0.0),
        sensor_source=src,
        vector_store=None,
        llm=None,
        log_store=logs,
        approval_handler=counting_handler,
        hitl_trigger_config=HITLTriggerConfig(),
    )
    report = pipe.run(reference_time=T0, apply_actions=True)

    assert report.irrigation is not None and report.irrigation["irrigate"] is True
    assert report.irrigation["split_application"] is None
    assert report.fertilization is not None and report.fertilization["split_application"] is None
    assert handler_calls == []
    assert report.approvals == []
    assert report.hitl_enabled is False
    assert len(src.irrigations) == 1 and src.irrigations[0] == pytest.approx(report.irrigation["net_mm"])
    assert len(src.fertilizations) == 1
    assert {"sulama", "gubreleme"} <= {d["action"] for d in logs.recent_decisions()}
    assert all(a.approval_status == "auto" for a in report.actions if a.kind in ("sulama", "gubreleme"))


def test_hitl_triggers_on_sensor_anomalies_moisture_temp_and_ec():
    cfg = FieldConfig(
        crop="domates",
        stage="ekim",
        area_da=2.0,
        soil=SoilProperties(field_capacity_pct=34.0, wilting_point_pct=10.0),
        irrigation_efficiency=0.90,
    )
    mild_weather = _weather(base_temp=22.0, amp=6.0, humidity=55.0, rain_mm=0.0)

    # 8a. Toprak nemi < %5 (%3.0): require_approval=False olsa dahi sensör anomalisi güvenlik kapısı HITL ister
    src_low = _TrackingSensorSource(
        _static_readings(moisture=3.0, npk=(45.0, 25.0, 180.0), ec=1.2, ph=6.5, temp=24.0, ts=T0)
    )
    pipe_low = AgriPipeline(
        cfg,
        weather=mild_weather,
        sensor_source=src_low,
        vector_store=None,
        llm=None,
        log_store=LogStore(":memory:"),
        require_approval=False,
    )
    r_low = pipe_low.run(reference_time=T0, apply_actions=True)

    assert r_low.hitl_enabled is True
    assert len(r_low.pending_approvals()) == 2
    assert src_low.irrigations == [] and src_low.fertilizations == []
    ap_irr_low = r_low.approval_for("sulama")
    assert ap_irr_low is not None and ap_irr_low.status == "pending"
    assert any(t["code"] == "SENSOR_MOISTURE_EXTREME_LOW" for t in ap_irr_low.proposed_details["hitl_triggers"])
    assert any("Sensör anomalisi" in w and "nem" in w.lower() for w in r_low.warnings)

    # 8b. Toprak nemi > %95 (%97.5): sulama gerekmez ama rutin gübreleme anomali nedeniyle HITL'e düşer
    src_high = _TrackingSensorSource(
        _static_readings(moisture=97.5, npk=(45.0, 25.0, 180.0), ec=1.2, ph=6.5, temp=24.0, ts=T0)
    )
    pipe_high = AgriPipeline(
        cfg,
        weather=mild_weather,
        sensor_source=src_high,
        vector_store=None,
        llm=None,
        log_store=LogStore(":memory:"),
        hitl_trigger_config=HITLTriggerConfig(),
    )
    r_high = pipe_high.run(reference_time=T0, apply_actions=True)

    assert r_high.irrigation is not None and r_high.irrigation["irrigate"] is False
    ap_fert_high = r_high.approval_for("gubreleme")
    assert ap_fert_high is not None and ap_fert_high.status == "pending"
    assert src_high.fertilizations == []
    assert any(t["code"] == "SENSOR_MOISTURE_EXTREME_HIGH" for t in ap_fert_high.proposed_details["hitl_triggers"])
    assert any("Sensör anomalisi" in w and "97.5" in w for w in r_high.warnings)

    # 8c. Negatif sıcaklık (-4.0 °C): rutin dozlar bile otomatik uygulanmaz, HITL ve uyarı üretilir
    src_cold = _TrackingSensorSource(
        _static_readings(moisture=28.2, npk=(45.0, 25.0, 180.0), ec=1.2, ph=6.5, temp=-4.0, ts=T0)
    )
    pipe_cold = AgriPipeline(
        cfg,
        weather=mild_weather,
        sensor_source=src_cold,
        vector_store=None,
        llm=None,
        log_store=LogStore(":memory:"),
        hitl_trigger_config=HITLTriggerConfig(),
    )
    r_cold = pipe_cold.run(reference_time=T0, apply_actions=True)

    assert len(r_cold.pending_approvals()) == 2
    assert src_cold.irrigations == [] and src_cold.fertilizations == []
    ap_irr_cold = r_cold.approval_for("sulama")
    assert ap_irr_cold is not None
    assert any(t["code"] == "SENSOR_TEMP_EXTREME_LOW" for t in ap_irr_cold.proposed_details["hitl_triggers"])
    assert any("sıcaklık" in w.lower() for w in r_cold.warnings)

    # 8d. Aşırı yüksek EC (4.2 dS/m >= domates 1.5 * 2.5 = 3.75 dS/m): rutin sulama HITL'e düşer
    src_ec = _TrackingSensorSource(
        _static_readings(moisture=28.2, npk=(45.0, 25.0, 180.0), ec=4.2, ph=6.5, temp=24.0, ts=T0)
    )
    pipe_ec = AgriPipeline(
        cfg,
        weather=mild_weather,
        sensor_source=src_ec,
        vector_store=None,
        llm=None,
        log_store=LogStore(":memory:"),
        hitl_trigger_config=HITLTriggerConfig(),
    )
    r_ec = pipe_ec.run(reference_time=T0, apply_actions=True)

    ap_irr_ec = r_ec.approval_for("sulama")
    assert ap_irr_ec is not None and ap_irr_ec.status == "pending"
    assert src_ec.irrigations == []
    assert any(t["code"] == "SENSOR_EC_EXTREME_HIGH" for t in ap_irr_ec.proposed_details["hitl_triggers"])
    assert any("EC" in w and "Sensör anomalisi" in w for w in r_ec.warnings)


def test_hitl_triggers_on_split_application_and_custom_dose_thresholds():
    cfg_split = FieldConfig(crop="domates", stage="ciceklenme", area_da=2.0)

    # 8e. Sulama split_application tetikleyicisi (üst sınıra takılan sulama -> HITL zorunlu)
    src_irr_split = _TrackingSensorSource(
        _static_readings(moisture=24.0, npk=(100.0, 60.0, 400.0), ec=1.2, ph=6.5, temp=25.0, ts=T0)
    )
    pipe_irr_split = AgriPipeline(
        cfg_split,
        weather=_weather(),
        sensor_source=src_irr_split,
        vector_store=None,
        llm=None,
        log_store=LogStore(":memory:"),
        hitl_trigger_config=HITLTriggerConfig(max_auto_irrigation_gross_mm=None),
    )
    r_irr_split = pipe_irr_split.run(reference_time=T0, apply_actions=True)

    assert r_irr_split.irrigation is not None
    assert r_irr_split.irrigation["split_application"] is not None
    assert r_irr_split.irrigation["split_application"]["capped"] is True
    ap_irr = r_irr_split.approval_for("sulama")
    assert ap_irr is not None and ap_irr.status == "pending"
    assert src_irr_split.irrigations == []
    assert any(t["code"] == "IRRIGATION_SPLIT_APPLICATION" for t in ap_irr.proposed_details["hitl_triggers"])
    assert any("Bölünmüş sulama" in w for w in r_irr_split.warnings)

    # Kullanıcı onayladıktan sonra uygulanır
    resolved = pipe_irr_split.resolve_approval(
        ap_irr.approval_id,
        UserDecision(status="approved", reason="Bölünmüş ilk sulama dozu uygun"),
        decided_ts=T0 + timedelta(minutes=15),
        apply_actions=True,
    )
    assert resolved.status == "approved"
    assert len(src_irr_split.irrigations) == 1
    assert src_irr_split.irrigations[0] == pytest.approx(r_irr_split.irrigation["net_mm"])

    # 8f. Gübreleme split_application tetikleyicisi (üst sınıra takılan gübre -> HITL zorunlu)
    src_fert_split = _TrackingSensorSource(
        _static_readings(moisture=36.0, npk=(20.0, 10.0, 90.0), ec=1.2, ph=6.5, temp=25.0, ts=T0)
    )
    pipe_fert_split = AgriPipeline(
        cfg_split,
        weather=_weather(),
        sensor_source=src_fert_split,
        vector_store=None,
        llm=None,
        log_store=LogStore(":memory:"),
        hitl_trigger_config=HITLTriggerConfig(
            max_auto_fertilization_kg_da=None,
            max_auto_fertilization_npk_kg_da=None,
        ),
    )
    r_fert_split = pipe_fert_split.run(reference_time=T0, apply_actions=True)

    assert r_fert_split.irrigation is not None and r_fert_split.irrigation["irrigate"] is False
    assert r_fert_split.fertilization is not None
    assert r_fert_split.fertilization["split_application"] is not None
    assert r_fert_split.fertilization["split_application"]["capped"] is True
    ap_fert = r_fert_split.approval_for("gubreleme")
    assert ap_fert is not None and ap_fert.status == "pending"
    assert src_fert_split.fertilizations == []
    assert any(t["code"] == "FERTILIZATION_SPLIT_APPLICATION" for t in ap_fert.proposed_details["hitl_triggers"])
    assert any("Bölünmüş gübreleme" in w for w in r_fert_split.warnings)

    # 8g. Yapılandırılabilir kritik doz eşiği: yalnızca eşiği aşan sulama kilitlenir, rutin gübre otomatik çalışır
    cfg_routine = FieldConfig(
        crop="domates",
        stage="ekim",
        area_da=2.0,
        soil=SoilProperties(field_capacity_pct=34.0, wilting_point_pct=10.0),
        irrigation_efficiency=0.90,
    )
    src_mix = _TrackingSensorSource(
        _static_readings(moisture=28.2, npk=(45.0, 25.0, 180.0), ec=1.2, ph=6.5, temp=24.0, ts=T0)
    )
    pipe_mix = AgriPipeline(
        cfg_routine,
        weather=_weather(base_temp=22.0, amp=6.0, humidity=55.0, rain_mm=0.0),
        sensor_source=src_mix,
        vector_store=None,
        llm=None,
        log_store=LogStore(":memory:"),
        hitl_trigger_config=HITLTriggerConfig(
            max_auto_irrigation_gross_mm=15.0,
            max_auto_fertilization_kg_da=25.0,
            max_auto_fertilization_npk_kg_da=12.0,
        ),
    )
    r_mix = pipe_mix.run(reference_time=T0, apply_actions=True)

    assert r_mix.irrigation is not None and r_mix.irrigation["split_application"] is None
    ap_irr_mix = r_mix.approval_for("sulama")
    assert ap_irr_mix is not None and ap_irr_mix.status == "pending"
    assert any(t["code"] == "IRRIGATION_HIGH_DOSE" for t in ap_irr_mix.proposed_details["hitl_triggers"])
    assert src_mix.irrigations == []
    assert r_mix.approval_for("gubreleme") is None
    assert len(src_mix.fertilizations) == 1
    fert_act = next(a for a in r_mix.actions if a.kind == "gubreleme")
    assert fert_act.approval_status == "auto"


def test_hitl_trigger_config_validation():
    with pytest.raises(ValueError):
        HITLTriggerConfig(min_moisture_pct=96.0, max_moisture_pct=95.0)
    with pytest.raises(ValueError):
        HITLTriggerConfig(min_temp_c=40.0, max_temp_c=10.0)
    with pytest.raises(ValueError):
        HITLTriggerConfig(max_ec_ds_m=0.0)
    with pytest.raises(ValueError):
        HITLTriggerConfig(max_auto_irrigation_gross_mm=-1.0)
