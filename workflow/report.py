"""Günlük rapor şeması ve Markdown çıktısı (FAZ 3 + FAZ 4 Cooldown/HITL)."""
from __future__ import annotations

import re
from datetime import date
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from agents.schemas import AgronomicGuidance, ClimateAssessment, SensorAssessment
from workflow.cooldown import CooldownEvaluation
from workflow.hitl import ApprovalRecord

StepName = Literal["veri_getirme", "vektor_tarama", "doz_hesaplama", "onay_ve_hafiza", "gunluk_rapor"]
STEP_ORDER: List[str] = ["veri_getirme", "vektor_tarama", "doz_hesaplama", "onay_ve_hafiza", "gunluk_rapor"]
STEP_TITLES = {
    "veri_getirme": "Veri Getirme",
    "vektor_tarama": "Vektör Tarama",
    "doz_hesaplama": "Doz Hesaplama",
    "onay_ve_hafiza": "Cooldown ve HITL Onay",
    "gunluk_rapor": "Günlük Rapor",
}

ActionApprovalStatus = Literal["auto", "pending", "approved", "rejected", "modified", "suppressed", "postponed"]

# ----------------------------------------------------------------------------
# Yalnızca görüntüleme katmanı için Türkçe etiket eşlemeleri
# (İç enum/şema değerleri değiştirilmez.)
# ----------------------------------------------------------------------------
APPROVAL_STATUS_LABELS: Dict[str, str] = {
    "pending": "Onay Bekliyor",
    "approved": "Onaylandı",
    "rejected": "Reddedildi",
    "modified": "Doz Düzenlendi",
    "auto_approved": "Otomatik Onaylandı",
    "auto": "Otomatik Onaylandı",
    "suppressed": "Bastırıldı (Cooldown)",
    "postponed": "Ertelendi",
}

RISK_CODE_LABELS: Dict[str, str] = {
    "HEAT_STRESS": "Sıcaklık Stresi",
    "FROST": "Don Riski",
    "FROST_RISK": "Don Riski",
    "LOW_TEMP_POLLINATION": "Düşük Sıcaklık (Tozlaşma Riski)",
    "HEAVY_RAIN": "Şiddetli Yağış",
    "HIGH_WIND": "Kuvvetli Rüzgar",
    "HIGH_ET": "Yüksek Buharlaşma (ET0)",
    "DIGER": "Diğer Risk",
}

LEVEL_LABELS: Dict[str, str] = {
    "yuksek": "Yüksek",
    "yüksek": "Yüksek",
    "orta": "Orta",
    "dusuk": "Düşük",
    "düşük": "Düşük",
    "normal": "Normal",
    "kritik": "Kritik",
    "yeterli": "Yeterli",
    "fazla": "Fazla",
    "iyi": "İyi",
    "supheli": "Şüpheli",
    "şüpheli": "Şüpheli",
}

COOLDOWN_STATUS_LABELS: Dict[str, str] = {
    "disabled": "Devre Dışı",
    "no_history": "Geçmiş Kayıt Yok",
    "active": "Aktif (Bastırılıyor)",
    "expired": "Süre Doldu",
    "broken_by_threshold": "Eşik Değişimiyle Kırıldı",
    "warn_only": "Uyarı Modu",
}

ACTION_TYPE_LABELS: Dict[str, str] = {
    "sulama": "Sulama",
    "gubreleme": "Gübreleme",
    "gübre": "Gübre",
    "gübreleme": "Gübreleme",
}

TOPIC_LABELS: Dict[str, str] = {
    "sulama": "Sulama",
    "gubreleme": "Gübreleme",
    "risk": "Risk",
    "genel": "Genel",
}

STEP_STATUS_LABELS: Dict[str, str] = {
    "ok": "Başarılı",
    "fallback": "Yedek",
    "skipped": "Atlandı",
    "error": "Hata",
}

DECISION_ACTION_LABELS: Dict[str, str] = {
    "sulama": "Sulama (Otomatik Onaylandı)",
    "gubreleme": "Gübreleme (Otomatik Onaylandı)",
    "sulama_gerekmiyor": "Sulama Gerekmiyor",
    "sulama_onay_bekliyor": "Sulama (Onay Bekliyor)",
    "sulama_onaylandi": "Sulama (Onaylandı)",
    "sulama_reddedildi": "Sulama (Reddedildi)",
    "sulama_duzenlendi": "Sulama (Doz Düzenlendi)",
    "sulama_bastirildi": "Sulama (Bastırıldı)",
    "gubreleme_onay_bekliyor": "Gübreleme (Onay Bekliyor)",
    "gubreleme_onaylandi": "Gübreleme (Onaylandı)",
    "gubreleme_reddedildi": "Gübreleme (Reddedildi)",
    "gubreleme_duzenlendi": "Gübreleme (Doz Düzenlendi)",
    "gubreleme_bastirildi": "Gübreleme (Bastırıldı)",
    "gubreleme_ertelendi": "Gübreleme (Ertelendi)",
}

_STEP_STATUS_RE = re.compile(
    r"\b(sulama|g[uü]bre(?:leme)?)\s*:\s*(pending|approved|rejected|modified|auto_approved|auto|otomatik)\b",
    flags=re.IGNORECASE,
)
_VOLUME_IN_TITLE_RE = re.compile(r"[\d.,]+\s*m³\s*toplam")


def format_approval_status(status: Optional[str]) -> str:
    if not status:
        return ""
    key = str(status).strip().lower()
    return APPROVAL_STATUS_LABELS.get(key, str(status))


def format_risk_code(code: Optional[str]) -> str:
    if not code:
        return ""
    key = str(code).strip().upper()
    return RISK_CODE_LABELS.get(key, str(code))


def format_level_label(level: Optional[str]) -> str:
    if not level:
        return ""
    raw = str(level).strip()
    key = raw.replace("İ", "i").replace("I", "i").lower()
    return LEVEL_LABELS.get(key, raw)


def format_cooldown_status(status: Optional[str]) -> str:
    if not status:
        return ""
    key = str(status).strip().lower()
    return COOLDOWN_STATUS_LABELS.get(key, str(status))


def format_action_type(action_type: Optional[str]) -> str:
    if not action_type:
        return ""
    key = str(action_type).strip().lower()
    return ACTION_TYPE_LABELS.get(key, str(action_type))


def format_topic_label(topic: Optional[str]) -> str:
    if not topic:
        return ""
    key = str(topic).strip().lower()
    return TOPIC_LABELS.get(key, str(topic).capitalize())


def format_decision_action(action: Optional[str]) -> str:
    if not action:
        return ""
    key = str(action).strip().lower()
    return DECISION_ACTION_LABELS.get(key, str(action))


def format_weather_source(source: Optional[str], is_fallback: bool = False) -> str:
    key = (source or "").strip().lower()
    if key == "openweather" and not is_fallback:
        return "OpenWeatherMap"
    if key == "mgm" and not is_fallback:
        return "MGM"
    return "Simüle (Mock)"


def format_step_detail(detail: str) -> str:
    """Pipeline adım detayındaki iç HITL durum kodlarını (ör. `sulama:pending`) Türkçeleştirir."""
    if not detail:
        return ""

    def _repl(match: re.Match[str]) -> str:
        act_raw = match.group(1)
        st_raw = match.group(2).lower()
        act_lbl = format_action_type(act_raw)
        st_lbl = "Otomatik Onaylandı" if st_raw == "otomatik" else format_approval_status(st_raw)
        return f"{act_lbl}: {st_lbl}"

    return _STEP_STATUS_RE.sub(_repl, detail)


def format_action_title(title: str) -> str:
    """Eylem başlıklarındaki teknik risk kodlarını (ör. `HEAT_STRESS`) Türkçe adıyla değiştirir."""
    out = title
    for code, label in sorted(RISK_CODE_LABELS.items(), key=lambda kv: len(kv[0]), reverse=True):
        if code in out:
            out = re.sub(rf"\b{re.escape(code)}\b", label, out)
    return out


def format_action_display(action: "ActionItem", report: "DailyReport") -> Dict[str, Any]:
    """Eylem planı maddesini tutarlı doz ve Türkçe etiketlerle görüntülemek için hazırlar."""
    title = format_action_title(action.title)
    amount = action.amount
    unit = action.unit
    split_note: Optional[str] = None
    amount_text = f"{amount:g} {unit}" if amount is not None and unit else (f"{amount:g}" if amount is not None else "")

    is_irrigation = action.kind == "sulama" or (
        action.approval_status == "suppressed" and title.lower().startswith("sulama")
    )
    ir = report.irrigation if is_irrigation else None
    sp = ir.get("split_application") if isinstance(ir, dict) else None

    if isinstance(ir, dict) and isinstance(sp, dict) and sp.get("capped"):
        applied_gross = float(sp.get("applied_gross_mm", ir.get("gross_mm", 0.0)))
        max_single = float(sp.get("max_single_gross_mm", applied_gross))
        applied_vol = round(float(ir.get("total_volume_m3", applied_gross * report.area_da)), 2)
        total_req_gross = float(sp.get("total_required_gross_mm", applied_gross))
        remaining_gross = float(sp.get("remaining_gross_mm", max(0.0, total_req_gross - applied_gross)))
        split_days = sp.get("recommended_split_days")
        total_req_vol = round(total_req_gross * report.area_da, 1)

        days_part = f", toplam {split_days} güne bölünmüş" if split_days else ""
        split_note = (
            f"Tek seferlik üst sınır ({max_single:.1f} mm) nedeniyle bugünkü doz kısıtlandı — "
            f"toplam ihtiyaç: {total_req_gross:.2f} mm brüt ({total_req_vol:g} m³), "
            f"kalan: {remaining_gross:.2f} mm brüt{days_part}."
        )

        if action.approval_status not in ("rejected", "modified"):
            amount = applied_gross
            unit = "mm brüt"
            if _VOLUME_IN_TITLE_RE.search(title):
                title = _VOLUME_IN_TITLE_RE.sub(f"{applied_vol:g} m³ bugün", title)
            amount_text = f"{applied_gross:.1f} mm brüt ({applied_vol:g} m³)"

    return {
        "title": title,
        "amount": amount,
        "unit": unit,
        "amount_text": amount_text,
        "status_label": format_approval_status(action.approval_status) if action.approval_status else "",
        "split_note": split_note,
    }


class StepRecord(BaseModel):
    name: StepName
    status: Literal["ok", "fallback", "error", "skipped"]
    duration_ms: float = Field(ge=0)
    detail: str = ""


class ActionItem(BaseModel):
    kind: Literal["sulama", "gubreleme", "uyari", "bilgi"]
    title: str
    amount: Optional[float] = None
    unit: Optional[str] = None
    timing: Optional[str] = None
    reason: str = ""
    citations: List[int] = Field(default_factory=list)
    approval_id: Optional[int] = None
    approval_status: Optional[ActionApprovalStatus] = None


class DailyReport(BaseModel):
    report_date: date
    crop: str
    crop_name: str
    stage: str
    stage_name: str
    days_since_sowing: Optional[int] = None
    area_da: float
    climate: Optional[ClimateAssessment] = None
    sensor: Optional[SensorAssessment] = None
    guidance: Optional[AgronomicGuidance] = None
    irrigation: Optional[Dict[str, Any]] = None       # tools.calculator.IrrigationPlan (deterministik)
    fertilization: Optional[Dict[str, Any]] = None    # tools.calculator.FertilizerPlan (deterministik)
    approvals: List[ApprovalRecord] = Field(default_factory=list)
    cooldowns: List[CooldownEvaluation] = Field(default_factory=list)
    hitl_enabled: bool = False
    actions: List[ActionItem] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    steps: List[StepRecord] = Field(default_factory=list)
    llm_used: bool = False

    def step(self, name: str) -> Optional[StepRecord]:
        return next((s for s in self.steps if s.name == name), None)

    def approval_for(self, action_type: str) -> Optional[ApprovalRecord]:
        return next((a for a in self.approvals if a.action_type == action_type), None)

    def cooldown_for(self, action_type: str) -> Optional[CooldownEvaluation]:
        return next((c for c in self.cooldowns if c.action_type == action_type), None)

    def pending_approvals(self) -> List[ApprovalRecord]:
        return [a for a in self.approvals if a.status == "pending"]

    def to_markdown(self) -> str:
        return render_markdown(self)


def _cite(refs: List[int]) -> str:
    return " " + "".join(f"[{r}]" for r in refs) if refs else ""


def render_markdown(r: DailyReport) -> str:
    L: List[str] = []
    L.append(f"# Günlük Sulama ve Gübreleme Raporu - {r.report_date.isoformat()}")
    day = f", ekimden {r.days_since_sowing}. gün" if r.days_since_sowing is not None else ""
    hitl_lbl = " | **HITL:** açık" if r.hitl_enabled else ""
    L.append(f"**Ürün:** {r.crop_name} | **Evre:** {r.stage_name}{day} | **Alan:** {r.area_da:g} da | "
             f"**Mod:** {'LLM + kural' if r.llm_used else 'kural tabanlı'}{hitl_lbl}\n")

    L.append("## Yapılacaklar")
    if r.actions:
        for a in r.actions:
            disp = format_action_display(a, r)
            amt = f" - **{disp['amount_text']}**" if disp["amount_text"] else ""
            st_badge = f" `[{disp['status_label']}]`" if disp["status_label"] else ""
            tm = f" _(Zaman: {a.timing})_" if a.timing else ""
            L.append(f"- **{disp['title']}**{amt}{st_badge}{tm}{_cite(a.citations)}")
            if disp["split_note"]:
                L.append(f"  - _{disp['split_note']}_")
            if a.reason:
                L.append(f"  - {a.reason}")
    else:
        L.append("- Bugün için işlem önerilmiyor.")

    if r.warnings:
        L.append("\n## Uyarılar")
        L.extend(f"- {w}" for w in r.warnings)

    if r.cooldowns or r.approvals:
        L.append("\n## Cooldown ve HITL Onay Durumu")
        for cd in r.cooldowns:
            L.append(
                f"- **Cooldown ({format_action_type(cd.action_type)})** "
                f"[{format_cooldown_status(cd.status)}]: {cd.reason}"
            )
        for ap in r.approvals:
            final_str = f" -> nihai: {ap.final_amount:g} {ap.unit}" if ap.final_amount is not None else ""
            reason_str = f" ({ap.user_reason})" if ap.user_reason else ""
            L.append(
                f"- **Onay #{ap.approval_id} ({format_action_type(ap.action_type)})** "
                f"[{format_approval_status(ap.status)}]: "
                f"önerilen {ap.proposed_amount:g} {ap.unit}{final_str}{reason_str}"
            )

    if r.climate:
        c = r.climate
        src_lbl = format_weather_source(c.data_source, c.is_fallback_data)
        L.append("\n## İklim Değerlendirmesi")
        L.append(c.summary)
        L.append(f"\n| Tmin/Tmax | Nem | Rüzgar (2 m) | Yağış (24 sa) | ET0 | Kaynak |\n|---|---|---|---|---|---|\n"
                 f"| {c.temp_min_c}/{c.temp_max_c} °C | %{c.humidity_mean} | {c.wind_2m_ms} m/s | "
                 f"{c.rain_forecast_mm} mm | {c.et0_mm} mm/gün | {src_lbl} |")
        if c.risks:
            L.append("\n**İklim Riskleri:**")
            for rf in c.risks:
                L.append(f"- **[{format_risk_code(rf.code)} - {format_level_label(rf.severity)}]** {rf.message}")

    if r.sensor:
        s = r.sensor
        L.append("\n## Toprak Sensörü Analizi")
        L.append(s.summary)
        L.append("\n| Parametre | Değer | Hedef | Durum |\n|---|---|---|---|")
        L.append(f"| Nem | %{s.moisture_pct} | - | {format_level_label(s.water_status)} |")
        for p in s.parameters:
            L.append(f"| {p.name} | {p.value} {p.unit} | {p.target} | {format_level_label(p.status)} |")
        L.append(f"\nVeri kalitesi: {format_level_label(s.data_quality)} ({s.reading_count} okuma)")

    if r.irrigation or r.fertilization:
        L.append("\n## Hesaplama Detayı (FAO-56)")
        if r.irrigation:
            i = r.irrigation
            L.append(f"- ETc: {i['etc_mm']} mm, TAW: {i['taw_mm']} mm, RAW: {i['raw_mm']} mm, "
                     f"tahmini tükenme: {i['depletion_mm']} mm")
            L.append(f"- Net: {i['net_mm']} mm, brüt: {i['gross_mm']} mm, toplam hacim: {i['total_volume_m3']} m³")
            sp = i.get("split_application")
            if isinstance(sp, dict) and sp.get("capped"):
                L.append(
                    f"- Bölünmüş sulama: bugünkü üst sınır {sp.get('applied_gross_mm', i['gross_mm']):.1f} mm brüt "
                    f"({i['total_volume_m3']} m³); toplam ihtiyaç {sp.get('total_required_gross_mm', i['gross_mm'])} mm brüt, "
                    f"kalan {sp.get('remaining_gross_mm', 0)} mm ({sp.get('recommended_split_days', '?')} güne bölünmüş)"
                )
        if r.fertilization:
            f = r.fertilization
            nut = ", ".join(f"{k} {v} kg/da" for k, v in f["nutrients_kg_da"].items())
            L.append(f"- Saf besin ihtiyacı: {nut}")
            if f["products_kg_da"]:
                L.append("- Ticari gübre: " + ", ".join(f"{k}: {v} kg/da" for k, v in f["products_kg_da"].items()))

    if r.guidance and (r.guidance.points or r.guidance.sources):
        g = r.guidance
        L.append("\n## Kaynaklı Zirai Öneriler")
        if g.summary:
            L.append(g.summary + "\n")
        for p in g.points:
            L.append(f"- _{format_topic_label(p.topic)}_: {p.text}{'' if '[' in p.text else _cite(p.citations)}")
        if g.sources:
            L.append("\n### Kaynaklar")
            L.extend(f"- {src}" for src in g.sources)

    L.append("\n## İş Akışı")
    L.append("| Adım | Durum | Süre (ms) | Detay |\n|---|---|---|---|")
    for st in r.steps:
        st_lbl = STEP_STATUS_LABELS.get(st.status, st.status)
        L.append(f"| {STEP_TITLES[st.name]} | {st_lbl} | {st.duration_ms:.0f} | {format_step_detail(st.detail)} |")
    return "\n".join(L) + "\n"
