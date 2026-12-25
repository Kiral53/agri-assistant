"""FAZ 5: Agent ve RAG Tabanlı Otonom Gübreleme ve Sulama Asistanı - Streamlit Arayüzü.

Çalıştırma (proje kök dizininden):
    streamlit run app/streamlit_app.py
"""
from __future__ import annotations

import csv
import html
import io
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st

from agents.climate_agent import HEAVY_RAIN_MM, VERY_HEAVY_RAIN_MM
from app.controller import WEATHER_SCENARIOS, DashboardController
from data.crops import CROPS, get_crop
from tools.calculator import MAX_SINGLE_IRRIGATION_GROSS_MM
from tools.weather import TURKEY_CITY_COORDS, load_project_env
from workflow.benchmark import SCENARIO_PRESETS, FixedScheduleConfig
from workflow.cooldown import CooldownConfig
from workflow.hitl import HITLTriggerConfig
from workflow.pipeline import AUTO
from workflow.report import (
    STEP_TITLES,
    StepRecord,
    format_action_display,
    format_action_type,
    format_approval_status,
    format_cooldown_status,
    format_decision_action,
    format_level_label,
    format_risk_code,
    format_step_detail,
    format_topic_label,
    format_weather_source,
)

load_project_env()

PROFILE_LABELS = {
    "degisken": "Değişken Yaz (Sıcak Hava Dalgası + Sağanak Yağış)",
    "kurak": "Kurak ve Sıcak Dönem",
    "yagisli": "Yağışlı ve Serin Dönem",
}

STATUS_BADGES = {
    "ok": ("#dcfce7", "#166534", "OK"),
    "fallback": ("#fef9c3", "#854d0e", "YEDEK"),
    "skipped": ("#f3f4f6", "#4b5563", "ATLANDI"),
    "error": ("#fee2e2", "#991b1b", "HATA"),
}

TAB_KEYS = ["dash", "hitl", "bench", "rep", "guide"]
_CUSTOM_CITY_OPTION = "Diğer (Serbest Giriş)"


def render_step_card_html(st_rec: StepRecord) -> str:
    bg, fg, lbl = STATUS_BADGES.get(st_rec.status, ("#f3f4f6", "#374151", st_rec.status))
    safe_bg = html.escape(str(bg), quote=True)
    safe_fg = html.escape(str(fg), quote=True)
    safe_title = html.escape(str(STEP_TITLES.get(st_rec.name, st_rec.name)), quote=True)
    safe_lbl = html.escape(str(lbl), quote=True)
    safe_detail = html.escape(format_step_detail(str(st_rec.detail)), quote=True)
    return (
        f'<div style="background:{safe_bg};color:{safe_fg};padding:10px 12px;border-radius:8px;'
        f'border:1px solid {safe_fg}33;min-height:95px">'
        f'<div style="font-weight:700;font-size:13px">{safe_title}</div>'
        f'<div style="font-size:11px;margin:4px 0"><b>[{safe_lbl}]</b> • {st_rec.duration_ms:.0f} ms</div>'
        f'<div style="font-size:11px;opacity:0.9">{safe_detail}</div>'
        f'</div>'
    )


def render_weather_strip_html(strip_data: Dict[str, Any]) -> str:
    cards = strip_data.get("cards") or []
    if not cards:
        return ""
    src_label = str(strip_data.get("source_label") or "Simüle (Mock)")
    is_live = bool(strip_data.get("is_live"))
    loc_label = str(strip_data.get("location_label") or "").strip()
    badge_bg = "#dcfce7" if is_live else "#fef9c3"
    badge_fg = "#166534" if is_live else "#854d0e"
    safe_src = html.escape(f"Kaynak: {src_label}", quote=True)
    title_text = (
        f"🗓️ Önümüzdeki Günler — Hava Durumu Şeridi ({loc_label})"
        if loc_label
        else "🗓️ Önümüzdeki Günler — Hava Durumu Şeridi"
    )
    safe_title = html.escape(title_text, quote=True)

    card_html_parts: List[str] = []
    for c in cards:
        day_lbl = html.escape(str(c.get("day_label", "")), quote=True)
        date_lbl = html.escape(str(c.get("date_label", "")), quote=True)
        icon = html.escape(str(c.get("icon", "🌤️")), quote=True)
        note = html.escape(str(c.get("note", "")), quote=True)
        tmin = float(c.get("temp_min_c", 0.0))
        tmax = float(c.get("temp_max_c", 0.0))
        rain = float(c.get("rain_mm", 0.0))
        wind = float(c.get("wind_ms", 0.0))
        card_html_parts.append(
            '<div style="background:rgba(128,128,128,0.07);border:1px solid rgba(128,128,128,0.24);'
            'border-radius:10px;padding:8px 10px;min-width:0;">'
            '<div style="display:flex;justify-content:space-between;align-items:center;gap:4px;'
            'font-size:12px;font-weight:700;">'
            f'<span>{day_lbl} <span style="font-weight:400;opacity:0.78">• {date_lbl}</span></span>'
            f'<span style="font-size:15px">{icon}</span>'
            '</div>'
            f'<div style="font-size:15px;font-weight:700;margin:4px 0 2px 0">{tmin:.0f}° / {tmax:.0f}°C</div>'
            f'<div style="font-size:11px;opacity:0.82;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{note}</div>'
            '<div style="font-size:11px;opacity:0.88;margin-top:4px;display:flex;justify-content:space-between;gap:6px;">'
            f'<span>💧 {rain:.1f} mm</span><span>💨 {wind:.1f} m/s</span>'
            '</div>'
            '</div>'
        )

    return (
        '<div style="border:1px solid rgba(128,128,128,0.22);border-radius:12px;padding:10px 12px;margin:4px 0 12px 0;">'
        '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;gap:8px;flex-wrap:wrap;">'
        f'<span style="font-size:13px;font-weight:700;">{safe_title}</span>'
        f'<span style="background:{badge_bg};color:{badge_fg};border:1px solid {badge_fg}33;'
        f'padding:2px 8px;border-radius:999px;font-size:11px;font-weight:600;">{safe_src}</span>'
        '</div>'
        '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(135px,1fr));gap:8px;">'
        + "".join(card_html_parts)
        + '</div></div>'
    )


def _render_hitl_approval_form(ctrl: DashboardController, prop: Any, key_prefix: str = "active") -> None:
    act_label = "💧 Sulama Önerisi" if prop.action_type == "sulama" else "🧪 Gübreleme Önerisi"
    crop_disp = CROPS[prop.crop].name if prop.crop in CROPS else prop.crop
    try:
        stage_disp = CROPS[prop.crop].stage(prop.stage).name if prop.crop in CROPS and prop.stage else prop.stage
    except KeyError:
        stage_disp = prop.stage
    created_str = prop.created_ts.strftime("%Y-%m-%d %H:%M") if hasattr(prop.created_ts, "strftime") else str(prop.created_ts)
    with st.form(key=f"hitl_form_{key_prefix}_{prop.approval_id}"):
        st.markdown(
            f"#### #{prop.approval_id} — {act_label}: **{prop.proposed_amount:g} {prop.unit}** "
            f"(`{crop_disp}` / `{stage_disp}` • {created_str})"
        )
        st.write(f"**Sistem Gerekçesi:** {prop.system_reason}")
        sn = prop.sensor_snapshot
        st.caption(
            f"Öneri Anı Sensör Özeti: Nem `%{sn.moisture_pct}` | N `{sn.n_ppm}` | "
            f"P `{sn.p_ppm}` | K `{sn.k_ppm}` mg/kg | EC `{sn.ec_ds_m}` dS/m | pH `{sn.ph}`"
        )
        sp_det = prop.proposed_details.get("split_application") if isinstance(prop.proposed_details, dict) else None
        if prop.action_type == "sulama" and isinstance(sp_det, dict) and sp_det.get("capped"):
            st.caption(
                f"Bölünmüş sulama: bugünkü üst sınır **{sp_det.get('applied_gross_mm', prop.proposed_amount):.1f} mm brüt** "
                f"(toplam ihtiyaç {sp_det.get('total_required_gross_mm', prop.proposed_amount)} mm, "
                f"{sp_det.get('recommended_split_days', '?')} güne bölünmüş)."
            )
        if prop.action_type == "gubreleme" and prop.proposed_details.get("products_kg_da"):
            st.caption(
                "Önerilen Ürünler: "
                + ", ".join(f"{k}: {v} kg/da" for k, v in prop.proposed_details["products_kg_da"].items())
            )

        f_c1, f_c2, f_c3 = st.columns([2, 2, 3])
        with f_c1:
            decision_choice = st.radio(
                "Karar",
                options=["approved", "modified", "rejected"],
                format_func=lambda s: (
                    "✅ Onayla" if s == "approved" else ("✏️ Doz Düzenle" if s == "modified" else "❌ Reddet")
                ),
                key=f"choice_{key_prefix}_{prop.approval_id}",
            )
        with f_c2:
            mod_val = float(
                st.number_input(
                    f"Düzenlenen Miktar ({prop.unit})",
                    min_value=0.1,
                    max_value=500.0,
                    value=max(0.5, float(prop.proposed_amount)),
                    step=1.0,
                    key=f"mod_{key_prefix}_{prop.approval_id}",
                )
            )
        with f_c3:
            reason_val = st.text_input(
                "Karar Gerekçesi (SQLite'a kaydedilir)",
                placeholder="Örn: Su kısıtı nedeniyle doz %30 azaltıldı / Uygun görüldü",
                key=f"reason_{key_prefix}_{prop.approval_id}",
            )

        submitted = st.form_submit_button("💾 Kararı SQLite'a Kaydet ve Uygula", type="primary")
        if submitted:
            try:
                decision_label_tr = format_approval_status(decision_choice)
                resolved = ctrl.resolve_hitl(
                    approval_id=prop.approval_id,  # type: ignore[arg-type]
                    status=decision_choice,  # type: ignore[arg-type]
                    modified_amount=mod_val if decision_choice == "modified" else None,
                    reason=reason_val or f"Arayüz üzerinden '{decision_label_tr}' kararı verildi.",
                    apply_actions=True,
                )
                resolved_tr = format_approval_status(resolved.status)
                st.session_state["hitl_feedback"] = (
                    "success",
                    f"Onay #{resolved.approval_id} **{resolved_tr}** olarak kaydedildi "
                    f"(Nihai doz: {resolved.effective_amount:g} {resolved.unit}).",
                )
                st.rerun()
            except Exception as exc:
                st.error(f"Karar işlenemedi: {exc}")


def _get_controller() -> DashboardController:
    if "agri_ctrl" not in st.session_state:
        reports_dir = ROOT / "reports"
        ctrl = DashboardController(reports_dir=reports_dir, llm=AUTO)
        has_history = bool(
            ctrl.log_store.recent_approvals(limit=1) or ctrl.log_store.recent_decisions(limit=1)
        )
        if not has_history:
            # İlk açılışta hazır görünüm için bir günlük analiz üret
            ctrl.run_analysis(weather_mode="simulation", weather_scenario="sicak_dalga")
        if ctrl.last_benchmark is None:
            ctrl.run_schedule_comparison(days=21, climate_profile="degisken")
        st.session_state["agri_ctrl"] = ctrl
    return st.session_state["agri_ctrl"]


def _rows_to_csv(rows: List[Dict[str, Any]]) -> str:
    if not rows:
        return ""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


# "Sık Görülen Sorunlar" sekmesi içeriği. Her kart yalnızca doğrulanmış resmî bir belgeden
# (TAGEM / Tarım ve Orman Bakanlığı veya Tarım Kredi Kooperatifleri; belge adı + yılı) alınarak
# doldurulmalıdır. Kart alanları: "sorun", "belirti", "aksiyon", "kaynak".
_SRC_DOMATES = (
    "T.C. Tarım ve Orman Bakanlığı / TAGEM, Açık Alan Domates Entegre Mücadele Teknik Talimatı, 2022"
)
_SRC_BUGDAY = "T.C. Tarım ve Orman Bakanlığı / TAGEM, Buğday Entegre Mücadele Teknik Talimatı, 2022"

_FIELD_ISSUES: Dict[str, List[Dict[str, str]]] = {
    "Domates": [
        {
            "sorun": "Çiçek Burnu Çürüklüğü (Fizyolojik)",
            "belirti": "Meyvenin çiçek burnunda beyaz/kahverengi benekler büyüyüp gri-kahverengi, "
            "derimsi çürümeye döner.",
            "aksiyon": "Sulama düzensizliklerini giderin ve yeterli sıklıkta su verin; aşırı azottan kaçının, "
            "toprak pH/tuzluluğunu kontrol edin ve gerekirse küçük meyve döneminde kalsiyumlu gübre/çözelti "
            "uygulayın.",
            "kaynak": _SRC_DOMATES,
        },
        {
            "sorun": "Meyve Çatlaması (Fizyolojik)",
            "belirti": "Sap etrafında dairesel veya dik çatlaklar oluşur; çatlaklara giren mikroorganizmalar "
            "çürümeye yol açar.",
            "aksiyon": "Özellikle kurak dönem sonrası ani ve aşırı sulamadan kaçının; sulamada dalgalanma "
            "yaratmayın ve aşırı azotlu gübrelemeyin.",
            "kaynak": _SRC_DOMATES,
        },
        {
            "sorun": "Yaprak Kıvrılması (Fizyolojik)",
            "belirti": "Özellikle yaşlı yapraklar içe veya dışa doğru kıvrılır; uç kısımlar birbirine girebilir.",
            "aksiyon": "Düzenli ve yeterli sulama yapın, toprak drenajını iyileştirin ve aşırı budamadan kaçının.",
            "kaynak": _SRC_DOMATES,
        },
        {
            "sorun": "Domates Mildiyösü (Phytophthora infestans)",
            "belirti": "Yapraklarda soluk yeşil-sarı lekeler kahverengi/siyaha döner; nemli havalarda lekelerin "
            "alt yüzeyinde beyaz/kül renkli örtü oluşur.",
            "aksiyon": "Sık dikimden kaçının, hastalıklı bitki ve meyveleri tarladan uzaklaştırıp imha edin; "
            "16 °C ve %80+ nem koşullarında kimyasal mücadele eşiğini izleyin.",
            "kaynak": _SRC_DOMATES,
        },
        {
            "sorun": "Domates Erken Yaprak Yanıklığı (Alternaria solani)",
            "belirti": "Yaprak, gövde ve saplarda iç içe halkalı koyu gri/kahverengi lekeler; meyve sapı "
            "kısmında çökük koyu lekeler görülür.",
            "aksiyon": "Aşırı sulamadan kaçının, sertifikalı tohum/sağlıklı fide kullanın ve hastalıklı bitki "
            "artıklarını uzaklaştırın.",
            "kaynak": _SRC_DOMATES,
        },
        {
            "sorun": "Domates Güvesi (Tuta absoluta)",
            "belirti": "Larvalar yapraklarda şeffaf geniş galeriler (içinde siyah pislikle) ve meyvede "
            "yüzeysel galeriler açar.",
            "aksiyon": "Bulaşık fidelerle üretime başlamayın; aşırı azotlu gübreleme ve aşırı sulamadan "
            "kaçının, feromon-su tuzağı ve hasat sonrası derin sürüm uygulayın.",
            "kaynak": _SRC_DOMATES,
        },
    ],
    "Buğday": [
        {
            "sorun": "Kök ve Kökboğazı Çürüklüğü",
            "belirti": "Kök ve kökboğazında sararma/kahverengileşme, sapta lekeler ve çiçeklenmede beyaz "
            "başaklar oluşur.",
            "aksiyon": "Sık ekim ve aşırı sulamadan kaçının; dengeli gübreleme yapın, anızları gömün ve "
            "konukçu olmayan bitkilerle 2-3 yıllık ekim nöbeti uygulayın.",
            "kaynak": _SRC_BUGDAY,
        },
        {
            "sorun": "Pas Hastalıkları (Sarı, Kahverengi, Kara Pas)",
            "belirti": "Yapraklarda çizgi veya düzensiz dağılmış limon sarısı/portakal/kahverengi püstüller; "
            "kara pasta sapta koyu turuncu-siyah püstüller görülür.",
            "aksiyon": "Sık ekimden kaçının, toprak analizine göre gübreleme yapın ve dayanıklı çeşitler "
            "kullanın; epidemi koşullarında bayrak yaprağı korumak için takip yapın.",
            "kaynak": _SRC_BUGDAY,
        },
        {
            "sorun": "Septoria Yaprak Lekesi (Septoria tritici)",
            "belirti": "Önce alt yapraklarda kırmızımsı-kahverengi, zamanla kül rengi lekeler ve üzerlerinde "
            "siyah noktalar (piknitler) görülür.",
            "aksiyon": "Gereğinden fazla azotlu gübreden ve sık ekimden kaçının; derin sürüm ve ekim nöbeti "
            "uygulayın, bayrak yaprağı korumayı esas alın.",
            "kaynak": _SRC_BUGDAY,
        },
        {
            "sorun": "Süne (Eurygaster spp.)",
            "belirti": "Kardeşlenmede sap sararıp kurur (kurtboğazı), başaklanmada beyaz boş başak (akbaşak) "
            "ve süt/sarı olumda emgili, buruşuk taneler oluşur.",
            "aksiyon": "Anızı kesinlikle yakmayın, erken gelişen çeşitleri zamanında ekin ve doğal düşmanları "
            "(Trissolcus spp.) koruyun; kimyasal mücadeleye yumurta parazitlenmesi ve nimf yoğunluğuna göre "
            "karar verin.",
            "kaynak": _SRC_BUGDAY,
        },
        {
            "sorun": "Kuraklık ve Sam Yeli Zararı (Fizyolojik)",
            "belirti": "Yapraklarda solgunluk ve kuruma; süt/sarı olumda cılız-buruşuk taneler ve bazen başak "
            "ucunun beyazlaşıp tane bağlamaması.",
            "aksiyon": "Su dengesini düzenli izleyin; kök yapısı gelişmiş ve kuraklığa dayanıklı çeşitleri "
            "tercih edin.",
            "kaynak": _SRC_BUGDAY,
        },
        {
            "sorun": "Aşırı Yağış ve Besin Noksanlıkları (Fizyolojik)",
            "belirti": "Su basmasıyla havasız kalan köklerde çürüme ve yatma; azot noksanlığında yaşlı "
            "yapraklardan başlayan sararma, potasyumda uç sararması ve cüceleşme.",
            "aksiyon": "Drenajı iyileştirin ve dengeli gübreleme yapın; özellikle azotlu gübreleri analiz "
            "sonuçlarına göre uygulayın.",
            "kaynak": _SRC_BUGDAY,
        },
    ],
}


def _render_how_to_use_tab() -> None:
    st.subheader("❓ Nasıl Kullanılır? — Kullanım Kılavuzu")
    st.markdown(
        "Bu ekran, **Otonom Gübreleme ve Sulama Asistanı**'nın temel mantığını, kontrol panelindeki "
        "ayarların anlamını, güvenlik sınırlarını ve karşılaştırma metriklerini kısaca özetler."
    )

    tab_quick, tab_issues, tab_limits = st.tabs(
        ["Hızlı Başlangıç", "Sık Görülen Sorunlar", "Sayısal Eşikler & Güvenlik"]
    )

    with tab_quick:
        st.markdown(
            "1. **Veri girişi:** Sol panelden ürün, gelişim evresi, tarla alanı, sulama sistemi ve şehri seçin.\n"
            "2. **Canlı hava durumu:** Hava durumu modunu *Canlı Veri* yapın (anahtar yoksa sistem "
            "*Simüle (Mock)* veriye düşer ve sebebini gösterir), ardından **🚀 Analizi ve İş Akışını "
            "Çalıştır** butonuna basın.\n"
            "3. **Doz / öneri okuma:** Günlük Analiz sekmesindeki *Bugünün Eylem Planı*, *FAO-56 "
            "Deterministik Doz Hesabı* ve *Uyarılar ve Guardrail* alanlarını inceleyin.\n"
            "4. **Yüksek dozda HITL onayı:** Eşik aşan veya bölünmüş öneriler **✅ HITL Onay & "
            "Cooldown** sekmesinde bekler; *Onayla / Doz Düzenle / Reddet* seçip gerekçeyle kaydedin."
        )
        st.divider()
        st.markdown("#### Ayrıntılı Kılavuz")
        _render_detailed_guide()

    with tab_issues:
        issue_crop = st.radio("Ürün seçin", ["Domates", "Buğday"], horizontal=True)
        issues = _FIELD_ISSUES.get(issue_crop, [])
        if not issues:
            st.info(
                f"**{issue_crop}** için doğrulanmış resmî kaynak (TAGEM / Tarım ve Orman Bakanlığı / "
                "Tarım Kredi Kooperatifleri) içeriği henüz eklenmedi. Uydurma bilgi gösterilmemesi "
                "için bu alan, kaynak metni doğrulanana kadar boş bırakılmıştır."
            )
        else:
            card_cols = st.columns(2)
            for idx, issue in enumerate(issues):
                with card_cols[idx % 2].container(border=True):
                    st.markdown(
                        f"**{issue['sorun']}**\n\n"
                        f"- **Belirti:** {issue['belirti']}\n"
                        f"- **Hızlı aksiyon:** {issue['aksiyon']}"
                    )
                    st.caption(f"Kaynak: {issue['kaynak']}")

    with tab_limits:
        hitl_cfg = HITLTriggerConfig()
        tom, wht = get_crop("domates"), get_crop("bugday")
        # Gübre EC azaltımı: tools/calculator.py -> EC ≥ 0.8 × ec_max ise doz %50, EC ≥ ec_max ise durdurulur.
        limit_rows = [
            {
                "Kural": "Tek seferlik brüt sulama üst sınırı",
                "Domates": f"{MAX_SINGLE_IRRIGATION_GROSS_MM['domates']:g} mm",
                "Buğday": f"{MAX_SINGLE_IRRIGATION_GROSS_MM['bugday']:g} mm",
                "Uygulama": "Fazlası güne bölünür (hafif bünyeli toprakta ×0.85, kumluda ×0.70).",
            },
            {
                "Kural": "EC ile gübre %50 azaltımı",
                "Domates": f"EC ≥ {0.8 * tom.ec_max:g} dS/m",
                "Buğday": f"EC ≥ {0.8 * wht.ec_max:g} dS/m",
                "Uygulama": "Ürün EC sınırının %80'ine ulaşılınca saf besin dozu yarıya iner.",
            },
            {
                "Kural": "EC ile gübreleme durdurma",
                "Domates": f"EC ≥ {tom.ec_max:g} dS/m",
                "Buğday": f"EC ≥ {wht.ec_max:g} dS/m",
                "Uygulama": "Gübreleme durdurulur.",
            },
            {
                "Kural": "Yağışta gübre erteleme",
                "Domates": f"≥ {HEAVY_RAIN_MM:g} mm / 24 saat",
                "Buğday": f"≥ {HEAVY_RAIN_MM:g} mm / 24 saat",
                "Uygulama": f"Yıkanmayı önlemek için ertelenir (≥ {VERY_HEAVY_RAIN_MM:g} mm: yüksek risk).",
            },
            {
                "Kural": "HITL — yüksek sulama dozu",
                "Domates": f"> {hitl_cfg.max_auto_irrigation_gross_mm:g} mm brüt",
                "Buğday": f"> {hitl_cfg.max_auto_irrigation_gross_mm:g} mm brüt",
                "Uygulama": "Otomatik uygulanmaz, onay bekler.",
            },
            {
                "Kural": "HITL — yüksek gübre dozu",
                "Domates": (
                    f"> {hitl_cfg.max_auto_fertilization_kg_da:g} kg/da ticari / "
                    f"> {hitl_cfg.max_auto_fertilization_npk_kg_da:g} kg/da saf NPK"
                ),
                "Buğday": (
                    f"> {hitl_cfg.max_auto_fertilization_kg_da:g} kg/da ticari / "
                    f"> {hitl_cfg.max_auto_fertilization_npk_kg_da:g} kg/da saf NPK"
                ),
                "Uygulama": "Otomatik uygulanmaz, onay bekler.",
            },
            {
                "Kural": "HITL — bölünmüş uygulama",
                "Domates": "Tek seferlik sınır aşılırsa",
                "Buğday": "Tek seferlik sınır aşılırsa",
                "Uygulama": "Sulama/gübre bölündüğünde onay zorunlu.",
            },
            {
                "Kural": "HITL — sensör anomalisi",
                "Domates": f"EC ≥ {min(hitl_cfg.max_ec_ds_m, tom.ec_max * hitl_cfg.ec_crop_max_multiplier):g} dS/m",
                "Buğday": f"EC ≥ {min(hitl_cfg.max_ec_ds_m, wht.ec_max * hitl_cfg.ec_crop_max_multiplier):g} dS/m",
                "Uygulama": (
                    f"Ayrıca nem <%{hitl_cfg.min_moisture_pct:g} / >%{hitl_cfg.max_moisture_pct:g}, "
                    f"sıcaklık <{hitl_cfg.min_temp_c:g} / >{hitl_cfg.max_temp_c:g} °C, "
                    f"pH <{hitl_cfg.min_ph:g} / >{hitl_cfg.max_ph:g}."
                ),
            },
        ]
        st.dataframe(limit_rows, use_container_width=True, hide_index=True)
        st.caption(
            "Değerler doğrudan proje sabitlerinden okunur (`tools/calculator.py`, `data/crops.py`, "
            "`agents/climate_agent.py`, `workflow/hitl.py`). Kenar çubuğundaki *Kullanıcı Onayı (HITL) "
            "Zorunlu* seçeneği açıkken tüm öneriler onaya düşer."
        )


def _render_detailed_guide() -> None:
    st.markdown("### 1. Uygulamanın Amacı")
    st.info(
        "Sistem; **İklim Ajanı**, **Toprak Sensörü Ajanı** ve **RAG Bilgi Tabanı Ajanı** ile "
        "**FAO-56** tabanlı deterministik su/besin dengesi hesaplayıcısını birleştirir.\n\n"
        "- **Deterministik Doz Güvenliği:** Sulama (`mm` / `m³`) ve gübre (`kg/da`) dozları yapay zekâ "
        "tarafından tahmin edilmez; her zaman agronomi formülleriyle hesaplanır. LLM (açıksa) yalnızca "
        "yorum ve özet metinlerini zenginleştirir.\n"
        "- **İnsan Onaylı Güvenlik (HITL — Human-in-the-Loop):** Eylemler otomatik uygulanmadan önce "
        "kullanıcı onayına sunulabilir; her onay, ret veya doz düzenleme kararı gerekçesiyle SQLite "
        "veritabanına kaydedilir."
    )

    st.markdown("### 2. Kenar Çubuğu ve Giriş Alanları Ne İşe Yarar?")
    g_col1, g_col2 = st.columns(2)
    with g_col1:
        st.markdown(
            "- **Ürün ve Gelişim Evresi:** Domates veya Buğday seçilir. Evre, *Ekimden Geçen Gün* "
            "sürgüsüyle otomatik belirlenir veya manuel seçilir; seçilen evre `Kc` bitki katsayısını ve "
            "kök derinliğini günceller.\n"
            "- **Tarla Alanı (da), Gübre Bölme ve Sulama Randımanı:** Toplam su hacmi (`m³`), gübre "
            "uygulama bölme sayısı ve sulama sisteminin randımanı (Damla `%90`, Yağmurlama `%75`, "
            "Salma `%60`) brüt doz hesabını belirler.\n"
            "- **Şehir / Ülke Seçimi:** Popüler Türkiye tarım şehirlerinden hazır seçim yapabilir veya "
            "*Diğer (Serbest Giriş)* ile istediğiniz şehir/ülkeyi yazabilirsiniz. Canlı modda "
            "OpenWeatherMap Geocoding API (`/geo/1.0/direct`) veya yedek yerel şehir tablosu koordinatı "
            "otomatik çözer; istenirse *Gelişmiş: Manuel enlem/boylam gir* alanından elle girilebilir."
        )
    with g_col2:
        st.markdown(
            "- **Canlı vs Simüle Hava Durumu:**\n"
            "  - *Simülasyon Senaryosu:* Hazır iklim profilleri (Sıcak Hava Dalgası, Sağanak Yağış vb.) "
            "veya özel değerlerle kontrollü test yapılır.\n"
            "  - *Canlı Veri (OpenWeather + Yedek):* `.env` içindeki `OPENWEATHER_API_KEY` ile gerçek "
            "hava durumu ve 5 günlük tahmin çeker. Anahtar eksikse veya HTTP/ağ hatası oluşursa "
            "`Simüle (Mock)` veriye düşer ve gerçek sebebini ekranda uyarı olarak gösterir.\n"
            "- **Kısmi Doldurma (`%80`) Modu:** Karşılaştırma simülasyonunda aktif edildiğinde akıllı ajan "
            "sulamada toprağı hedef üst sınırın `%100`'ü yerine hedef aralığın `%80`'ine kadar doldurur. "
            "Bu yaklaşım ani yağışlar için toprakta tampon boşluk bırakarak drenaj kaybını azaltmaya "
            "yardımcı olur.\n"
            "- **Toprak Sensörü Müdahalesi & Cooldown:** Sensör değerleriyle (nem, NPK, EC, pH) stres "
            "testi yapabilir, bekleme sürelerini (Cooldown) ayarlayıp zamanı `+6/+24 Saat` ilerletebilirsiniz."
        )

    st.markdown("### 3. Eylem Planı, Uyarılar / Guardrail ve HITL Onay Akışı")
    st.markdown(
        "- **Bugünün Eylem Planı:** Günlük Analiz sekmesinde önerilen sulama/gübreleme miktarları, "
        "önerilen saat aralığı, RAG kaynak atıfları (`[1]`, `[2]`) ve durum etiketleri yer alır.\n"
        "- **Uyarılar ve Güvenlik Sınırları (Guardrail):**\n"
        "  - **Tek Seferlik Üst Sınır ve Bölünmüş Uygulama:** Domates için tek seferde en fazla "
        "**35 mm brüt** (buğdayda **40 mm brüt**) sulama uygulanır; daha yüksek ihtiyaç otomatik olarak "
        "birden fazla güne bölünür. Yüksek saf besin dozları da tek seferlik üst sınırlara göre bölünür.\n"
        "  - **EC / Tuzluluk ve Sensör Anomali Eşikleri:** Aşırı tuzluluk (`EC ≥ 5.0 dS/m` veya ürün üst "
        "sınırının `1.5×` katı), fiziksel dışı nem (`<%5` veya `>%95`), uç sıcaklık (`<0 °C` veya "
        "`>50 °C`), aşırı pH (`<3.5` veya `>9.5`) veya şüpheli veri kalitesi algılandığında güvenlik "
        "kapısı devreye girer ve otomatik uygulama yerine uyarı / HITL onayı zorunlu tutulur.\n"
        "  - **Yağışta Erteleme ve Cooldown:** 24 saatte `≥15 mm` şiddetli yağış bekleniyorsa azot "
        "yıkanmasını önlemek için gübreleme ertelenir. Cooldown süresi dolmadan tekrar uygulama "
        "bastırılır; ancak nem veya azot kritik eşikten fazla düşerse Cooldown otomatik kırılır.\n"
        "- **Onayla / Doz Düzenle / Reddet Akışı:**\n"
        "  1. Sol panelden **🚀 Analizi ve İş Akışını Çalıştır** butonuna basın.\n"
        "  2. **✅ HITL Onay & Cooldown** sekmesine geçin.\n"
        "  3. Bekleyen her öneri için **✅ Onayla**, **✏️ Doz Düzenle** veya **❌ Reddet** seçip "
        "kısa bir gerekçe yazın ve **💾 Kararı SQLite'a Kaydet ve Uygula** butonuna tıklayın.\n"
        "  4. Onaylanan/düzenlenen doz simülatöre işlenir, Cooldown hafızası güncellenir ve tüm izler "
        "SQLite geçmiş tablolarına kaydedilir."
    )

    st.markdown("### 4. Benchmark Karşılaştırmasını Nasıl Okumalısınız?")
    b_col1, b_col2 = st.columns(2)
    with b_col1:
        st.markdown(
            "#### `Fark (Ajan - Takvim)` İşaret Kuralı\n"
            "Karşılaştırma tablosundaki tüm farklar tek kurala uyar:\n\n"
            "`Fark = Akıllı Ajan − Sabit Takvim`\n\n"
            "- **Negatif (`-`) fark:** Ajan, sabit takvimden **daha az** değer üretmiştir "
            "(örn. `-40 mm` su, `-3 kg/da` gübre, `-2 gün` kritik stres, `-1.5 puan` drenaj).\n"
            "- **Pozitif (`+`) fark:** Ajan, sabit takvimden **daha fazla** değer üretmiştir "
            "(örn. `+4 gün` hedef nemde kalma olumludur; kurak dönemde `+20 mm` su ise ajanın bitkiyi "
            "stresten korumak için daha fazla su verdiğini dürüstçe gösterir).\n"
            "- Her satırdaki **Yön / Yorum** sütunu sonucun olumlu mu olumsuz mu olduğunu açıkça belirtir."
        )
    with b_col2:
        st.markdown(
            "#### `mm/hedef gün` Verimlilik Metriği\n"
            "Tablodaki **Hedef Nem Günü Başına Su (`mm/gün`)** metriği şu şekilde hesaplanır:\n\n"
            "`Toplam Brüt Sulama Suyu (mm) ÷ Hedef Nem Aralığında Kalınan Gün`\n\n"
            "- Bitkiyi ideal nem bandında tuttuğunuz **her 1 hedef gün** için ortalama kaç mm brüt su "
            "harcandığını ölçer.\n"
            "- **Daha düşük değer = daha yüksek su verimliliği.**\n"
            "- Bu metrikte `Fark (Ajan - Takvim)` negatifse ajan, hedef nemde kalınan gün başına daha "
            "az su harcayarak daha verimli çalışmış demektir. (Hedef aralıkta `0` gün kalan bir taraf "
            "varsa sıfıra bölünme engellenir ve `-` gösterilir.)"
        )


def _render_api_key_floating_notice(ctrl: DashboardController) -> None:
    """OpenWeatherMap veya LLM API anahtarı eksikse sağ altta sabit, kapatılabilir bildirim gösterir."""
    if st.session_state.get("dismiss_api_key_notice", False):
        return
    status = ctrl.api_key_status()
    if not status.get("any_missing"):
        return

    missing_items = status.get("missing") or []
    items_html = "".join(
        f'<li style="margin:3px 0;"><b>{html.escape(m["env_var"], quote=True)}</b> '
        f'({html.escape(m["service"], quote=True)}): '
        f'{html.escape(m["impact"], quote=True)}</li>'
        for m in missing_items
    )
    notice_html = (
        '<span class="agri-api-notice-marker"></span>'
        '<div style="font-size:13px;font-weight:700;margin-bottom:4px;">⚠️ Eksik API Anahtarı</div>'
        f'<ul style="margin:0 0 6px 0;padding-left:18px;font-size:12px;line-height:1.4;">{items_html}</ul>'
        '<div style="font-size:11px;opacity:0.86;">'
        'İlgili anahtarları proje kökündeki <code>.env</code> dosyasına ekleyebilirsiniz.'
        '</div>'
    )

    used_key = True
    try:
        box = st.container(key="api_key_floating_notice")
    except TypeError:
        used_key = False
        box = st.container(border=True)

    selector = (
        "div.st-key-api_key_floating_notice"
        if used_key
        else (
            'div[data-testid="stVerticalBlockBorderWrapper"]'
            ':has(> div > div[data-testid="stVerticalBlock"] > div .agri-api-notice-marker)'
        )
    )
    st.markdown(
        f"""
        <style>
        {selector} {{
            position: fixed !important;
            bottom: 16px !important;
            right: 16px !important;
            z-index: 9999 !important;
            width: min(390px, calc(100vw - 32px)) !important;
            background-color: var(--secondary-background-color, #1e2430) !important;
            background-image: linear-gradient(rgba(245, 158, 11, 0.13), rgba(245, 158, 11, 0.13)) !important;
            color: var(--text-color, inherit) !important;
            border: 1px solid rgba(245, 158, 11, 0.55) !important;
            border-left: 4px solid #f59e0b !important;
            border-radius: 10px !important;
            padding: 10px 12px !important;
            box-shadow: 0 8px 24px rgba(0, 0, 0, 0.24) !important;
        }}
        {selector} button {{
            min-height: 28px !important;
            padding: 2px 8px !important;
            line-height: 1.1 !important;
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )

    with box:
        n_col, close_col = st.columns([6, 1])
        with n_col:
            st.markdown(notice_html, unsafe_allow_html=True)
        with close_col:
            if st.button("×", key="close_api_key_notice_btn", help="Bu oturum için bildirimi kapat"):
                st.session_state["dismiss_api_key_notice"] = True
                st.rerun()


def main() -> None:
    load_project_env()
    st.set_page_config(
        page_title="Otonom Gübreleme ve Sulama Asistanı",
        page_icon="🌱",
        layout="wide",
    )

    ctrl = _get_controller()

    # ------------------------------------------------------------------
    # SOL KENAR ÇUBUĞU (Kontrol Paneli)
    # ------------------------------------------------------------------
    with st.sidebar:
        st.title("🌱 Kontrol Paneli")
        st.caption(f"Simülasyon Zamanı: **{ctrl.current_time.strftime('%Y-%m-%d %H:%M')}**")

        st.subheader("1. Ürün ve Tarla")
        crop_keys = list(CROPS.keys())
        crop_labels = {k: CROPS[k].name for k in crop_keys}
        sel_crop = st.selectbox(
            "Ürün Seçimi",
            options=crop_keys,
            index=crop_keys.index(ctrl.config.crop),
            format_func=lambda k: crop_labels[k],
        )
        crop_obj = get_crop(sel_crop)

        stage_mode = st.radio(
            "Gelişim Evresi Belirleme",
            options=["days", "manual"],
            format_func=lambda m: "Ekimden Geçen Gün ile" if m == "days" else "Manuel Evre Seçimi",
            horizontal=True,
        )

        if stage_mode == "days":
            default_day = ctrl.config.days_since_sowing if ctrl.config.days_since_sowing is not None else 70
            sel_days = int(
                st.slider(
                    "Ekimden Geçen Gün",
                    min_value=0,
                    max_value=int(crop_obj.total_days + 15),
                    value=min(int(default_day), int(crop_obj.total_days + 15)),
                )
            )
            inferred_stage = crop_obj.stage_for_day(sel_days)
            st.info(f"Hesaplanan Evre: **{inferred_stage.name}** (`Kc = {inferred_stage.kc}`)")
            sel_stage = None
        else:
            stage_keys = [s.key for s in crop_obj.stages]
            stage_names = {s.key: f"{s.name} (Kc={s.kc})" for s in crop_obj.stages}
            cur_stage_key = ctrl.config.stage_obj.key if ctrl.config.crop == sel_crop else "ciceklenme"
            sel_stage = st.selectbox(
                "Fenolojik Evre",
                options=stage_keys,
                index=stage_keys.index(cur_stage_key),
                format_func=lambda k: stage_names[k],
            )
            sel_days = None

        col_a, col_b = st.columns(2)
        with col_a:
            area_da = float(st.number_input("Tarla Alanı (da)", min_value=0.5, max_value=1000.0, value=float(ctrl.config.area_da), step=0.5))
        with col_b:
            splits = int(st.number_input("Gübre Bölme", min_value=1, max_value=6, value=int(ctrl.config.fertilizer_splits), step=1))

        irr_sys = st.selectbox(
            "Sulama Sistemi Randımanı",
            options=[0.90, 0.75, 0.60],
            index=[0.90, 0.75, 0.60].index(ctrl.config.irrigation_efficiency)
            if ctrl.config.irrigation_efficiency in (0.90, 0.75, 0.60)
            else 0,
            format_func=lambda v: "Damla Sulama (%90)" if v == 0.90 else ("Yağmurlama (%75)" if v == 0.75 else "Salma / Karık (%60)"),
        )

        st.divider()
        st.subheader("2. Konum ve Veri Kaynağı")
        weather_mode = st.radio(
            "Hava Durumu Modu",
            options=["simulation", "live"],
            format_func=lambda m: "Simülasyon Senaryosu" if m == "simulation" else "Canlı Veri (OpenWeather + Yedek)",
        )
        use_live = weather_mode == "live"

        city_options = list(TURKEY_CITY_COORDS.keys()) + [_CUSTOM_CITY_OPTION]
        default_city_idx = city_options.index(ctrl.city) if ctrl.city in TURKEY_CITY_COORDS else len(city_options) - 1
        sel_city_opt = st.selectbox("Şehir Seçimi", options=city_options, index=default_city_idx)
        if sel_city_opt == _CUSTOM_CITY_OPTION:
            lc1, lc2 = st.columns([2, 1])
            with lc1:
                city_input = st.text_input(
                    "Şehir",
                    value="" if ctrl.city in TURKEY_CITY_COORDS else ctrl.city,
                    placeholder="Örn: Bandırma, Berlin",
                )
            with lc2:
                country_input = st.text_input(
                    "Ülke",
                    value=ctrl.country or "TR",
                    placeholder="TR",
                )
        else:
            city_input = sel_city_opt
            country_input = "TR"

        loc_info = ctrl.resolve_location(city_input or ctrl.city, country_input, use_live=use_live)
        lat_val = float(loc_info["latitude"])
        lon_val = float(loc_info["longitude"])
        coord_src_map = {
            "openweather_geo": "OpenWeather Geocoding",
            "local_table": "Türkiye Şehir Tablosu",
            "fallback_default": "Varsayılan/Mevcut Koordinat",
        }
        coord_src_label = coord_src_map.get(str(loc_info.get("source")), "Koordinat")

        use_manual_coords = False
        with st.expander("⚙️ Gelişmiş: Manuel enlem/boylam gir"):
            use_manual_coords = st.checkbox("Manuel koordinat kullan", value=False)
            c1, c2 = st.columns(2)
            with c1:
                manual_lat = float(
                    st.number_input("Enlem", min_value=-90.0, max_value=90.0, value=float(lat_val), format="%.2f")
                )
            with c2:
                manual_lon = float(
                    st.number_input("Boylam", min_value=-180.0, max_value=180.0, value=float(lon_val), format="%.2f")
                )
            if use_manual_coords:
                lat_val, lon_val = manual_lat, manual_lon
                coord_src_label = "Manuel Koordinat"

        st.caption(
            f"📍 **{loc_info['city']}, {loc_info['country']}** • "
            f"Koordinat: `{lat_val:.2f}, {lon_val:.2f}` ({coord_src_label})"
        )
        if not use_manual_coords and loc_info.get("warning"):
            st.warning(loc_info["warning"])

        custom_weather = None
        sel_scenario = "sicak_dalga"
        if weather_mode == "simulation":
            scen_opts = list(WEATHER_SCENARIOS.keys()) + ["ozel"]
            scen_names = {k: v[0] for k, v in WEATHER_SCENARIOS.items()} | {"ozel": "Özel İklim Değerleri"}
            sel_scenario = st.selectbox("İklim Senaryosu", options=scen_opts, index=1, format_func=lambda k: scen_names[k])
            if sel_scenario == "ozel":
                custom_weather = {
                    "base_temp": st.slider("Ortalama Sıcaklık (°C)", 5.0, 38.0, 26.0, 0.5),
                    "amp": st.slider("Günlük Genlik (±°C)", 2.0, 14.0, 7.5, 0.5),
                    "humidity": st.slider("Bağıl Nem (%)", 15.0, 95.0, 50.0, 1.0),
                    "wind": st.slider("Rüzgar Hızı (m/s)", 0.5, 15.0, 3.0, 0.5),
                    "rain_mm": st.slider("3 Saatlik Yağış (mm)", 0.0, 10.0, 0.0, 0.5),
                }
        else:
            if not ctrl.api_key_status()["has_openweather_key"]:
                st.warning(
                    "OPENWEATHER_API_KEY tanımlı değil; canlı mod yedek **Simüle (Mock)** veriye düşecektir."
                )

        with st.expander("🧪 Toprak Sensörünü Manuel Müdahale / Sıfırla"):
            cur_s = ctrl.current_sensor_state()
            m_ov = st.slider("Toprak Nemi (%)", 8.0, 42.0, float(cur_s["moisture_pct"]), 0.5)
            n_ov = st.slider("Azot - N (mg/kg)", 0.0, 100.0, float(cur_s["n_ppm"]), 1.0)
            p_ov = st.slider("Fosfor - P (mg/kg)", 0.0, 60.0, float(cur_s["p_ppm"]), 1.0)
            k_ov = st.slider("Potasyum - K (mg/kg)", 0.0, 300.0, float(cur_s["k_ppm"]), 5.0)
            ec_ov = st.slider("EC Tuzluluk (dS/m)", 0.2, 8.0, float(cur_s["ec_ds_m"]), 0.1)
            ph_ov = st.slider("Toprak pH", 4.5, 8.5, float(cur_s["ph"]), 0.1)
            b1, b2 = st.columns(2)
            if b1.button("Sensöre Uygula", use_container_width=True):
                ctrl.override_sensor(m_ov, n_ov, p_ov, k_ov, ec_ov, ph_ov)
                st.success("Sensör değerleri güncellendi.")
                st.rerun()
            if b2.button("Simülatörü Sıfırla", use_container_width=True):
                ctrl.reset_simulator()
                st.success("Simülatör sıfırlandı.")
                st.rerun()

        st.divider()
        st.subheader("3. HITL Onay ve Cooldown")
        req_approval = st.checkbox("Kullanıcı Onayı (HITL) Zorunlu", value=ctrl.require_approval)
        with st.expander("⏱️ Cooldown Parametreleri ve Zaman"):
            irr_cd_h = float(st.number_input("Sulama Cooldown (saat)", 0.0, 168.0, float(ctrl.cooldown_config.irrigation_cooldown_hours), 2.0))
            fert_cd_h = float(st.number_input("Gübreleme Cooldown (saat)", 0.0, 360.0, float(ctrl.cooldown_config.fertilization_cooldown_hours), 6.0))
            m_thr = float(st.number_input("Nem Düşüş Eşiği (%)", 1.0, 20.0, float(ctrl.cooldown_config.moisture_drop_threshold_pct), 0.5))
            n_thr = float(st.number_input("Azot Düşüş Eşiği (mg/kg)", 1.0, 50.0, float(ctrl.cooldown_config.n_drop_threshold_ppm), 1.0))

            t1, t2 = st.columns(2)
            if t1.button("⏩ +6 Saat", use_container_width=True):
                ctrl.advance_time(6.0, simulate_soil=True)
                st.rerun()
            if t2.button("⏭️ +24 Saat", use_container_width=True):
                ctrl.advance_time(24.0, simulate_soil=True)
                st.rerun()
            if st.button("🗑️ Cooldown Hafızasını Temizle", use_container_width=True):
                ctrl.clear_cooldown_memory()
                st.success("Cooldown hafızası temizlendi.")
                st.rerun()

        new_cd = CooldownConfig(
            enabled=True,
            irrigation_cooldown_hours=irr_cd_h,
            fertilization_cooldown_hours=fert_cd_h,
            moisture_drop_threshold_pct=m_thr,
            n_drop_threshold_ppm=n_thr,
        )
        ctrl.configure(
            crop=sel_crop,
            stage=sel_stage,
            days_since_sowing=sel_days,
            area_da=area_da,
            irrigation_efficiency=float(irr_sys),
            fertilizer_splits=splits,
            latitude=lat_val,
            longitude=lon_val,
            require_approval=req_approval,
            cooldown_config=new_cd,
            city=str(loc_info["city"]),
            country=str(loc_info["country"]),
        )

        st.divider()
        st.subheader("4. LLM Zenginleştirme")
        want_llm = st.checkbox("LLM Zenginleştirme (Opsiyonel)", value=ctrl.llm_enabled)
        if want_llm != ctrl.llm_enabled:
            active = ctrl.set_llm_enabled(want_llm)
            if want_llm and not active:
                st.warning("LLM anahtarı veya paketi bulunamadı; kural tabanlı modda devam ediliyor.")
        llm_stat = ctrl.llm_status()
        if llm_stat["enabled"]:
            st.caption(
                f"LLM Durumu: **Aktif** (`{llm_stat['configured_provider']}` / `{llm_stat['model_hint'] or 'auto'}`)"
            )
        else:
            key_note = "API anahtarı yok" if not llm_stat["has_api_key"] else "kapalı"
            st.caption(f"LLM Durumu: **Kural Tabanlı** ({key_note})")

        if st.button("🚀 Analizi ve İş Akışını Çalıştır", type="primary", use_container_width=True):
            ctrl.run_analysis(
                weather_mode=weather_mode,  # type: ignore[arg-type]
                weather_scenario=sel_scenario,
                custom_weather=custom_weather,
                apply_auto_actions=True,
                use_live=use_live,
            )
            st.rerun()

    # ------------------------------------------------------------------
    # ANA PANEL
    # ------------------------------------------------------------------
    st.title("🌾 Agent ve RAG Tabanlı Otonom Gübreleme ve Sulama Asistanı")
    active_pending, stale_pending = ctrl.split_pending_approvals()
    report = ctrl.last_report

    if active_pending:
        st.warning(
            f"🔔 **{len(active_pending)} adet aktif eylem önerisi onayınızı bekliyor!** "
            f"`HITL Onay & Cooldown` sekmesinden Onayla / Reddet / Doz Düzenle kararı verebilirsiniz."
        )
    elif stale_pending:
        st.info(
            f"ℹ️ Geçmiş oturumlardan kalan **{len(stale_pending)} adet eski bekleyen onay** kaydı bulunuyor. "
            f"`HITL Onay & Cooldown` sekmesinden inceleyebilir veya tek tıkla temizleyebilirsiniz."
        )

    if active_pending and stale_pending:
        hitl_tab_lbl = f"✅ HITL Onay & Cooldown ({len(active_pending)} Aktif, {len(stale_pending)} Eski)"
    elif active_pending:
        hitl_tab_lbl = f"✅ HITL Onay & Cooldown ({len(active_pending)} Bekleyen)"
    elif stale_pending:
        hitl_tab_lbl = f"✅ HITL Onay & Cooldown ({len(stale_pending)} Eski)"
    else:
        hitl_tab_lbl = "✅ HITL Onay & Cooldown (0 Bekleyen)"

    tab_labels = {
        "dash": "📊 Günlük Analiz & İş Akışı",
        "hitl": hitl_tab_lbl,
        "bench": "📈 Sabit Takvim vs Akıllı Ajan Simülasyonu",
        "rep": "📄 Günlük Rapor & Dışa Aktarım",
        "guide": "❓ Nasıl Kullanılır?",
    }

    if st.session_state.get("active_tab") not in TAB_KEYS:
        st.session_state["active_tab"] = "dash"

    if hasattr(st, "segmented_control"):
        if st.session_state.get("nav_tab_ctrl") not in TAB_KEYS:
            st.session_state["nav_tab_ctrl"] = st.session_state["active_tab"]
        selected_tab = st.segmented_control(
            "Gezinme",
            options=TAB_KEYS,
            format_func=lambda k: tab_labels[k],
            selection_mode="single",
            key="nav_tab_ctrl",
            label_visibility="collapsed",
        )
        if selected_tab in TAB_KEYS:
            st.session_state["active_tab"] = selected_tab
    else:
        st.radio(
            "Gezinme",
            options=TAB_KEYS,
            format_func=lambda k: tab_labels[k],
            horizontal=True,
            key="active_tab",
            label_visibility="collapsed",
        )

    active_tab = st.session_state["active_tab"]

    # ==================================================================
    # SEKME 1: GÜNLÜK ANALİZ & İŞ AKIŞI
    # ==================================================================
    if active_tab == "dash":
        weather_strip = ctrl.get_weather_strip(
            weather_mode=weather_mode,  # type: ignore[arg-type]
            weather_scenario=sel_scenario,
            custom_weather=custom_weather,
            days=5,
        )
        strip_html = render_weather_strip_html(weather_strip)
        if strip_html:
            st.markdown(strip_html, unsafe_allow_html=True)
        if weather_mode == "live" and not weather_strip.get("is_live") and weather_strip.get("fallback_reason"):
            st.warning(
                f"⚠️ **Canlı hava durumu alınamadı, Simüle (Mock) veriye düşüldü.** "
                f"Sebep: {weather_strip['fallback_reason']}"
            )

        if report is None:
            st.info("Henüz analiz çalıştırılmadı. Sol menüden **Analizi ve İş Akışını Çalıştır** butonuna basın.")
        else:
            mode_label = "LLM + Kural Tabanlı" if report.llm_used else "Kural Tabanlı"
            st.caption(f"Rapor Üretim Modu: **{mode_label}**")
            # Üst özet metrikleri
            k1, k2, k3, k4, k5 = st.columns(5)
            k1.metric("Ürün / Evre", report.crop_name, report.stage_name)
            if report.sensor:
                k2.metric(
                    "Toprak Nemi",
                    f"%{report.sensor.moisture_pct:.1f}",
                    f"{report.sensor.moisture_trend_pct_per_day:+.1f} %/gün ({format_level_label(report.sensor.water_status)})",
                )
            if report.climate:
                k3.metric("Referans ET0", f"{report.climate.et0_mm:.2f} mm/gün", f"Yağış: {report.climate.rain_forecast_mm:.1f} mm")
            if report.irrigation:
                ir = report.irrigation
                sp = ir.get("split_application") if isinstance(ir, dict) else None
                irr_lbl = f"{ir['gross_mm']:.1f} mm" if ir["irrigate"] else "Gerekmiyor"
                if ir["irrigate"] and isinstance(sp, dict) and sp.get("capped"):
                    irr_delta = (
                        f"Bugün: {ir['total_volume_m3']:.1f} m³ "
                        f"(Top. {sp.get('total_required_gross_mm', ir['gross_mm']):.1f} mm / {sp.get('recommended_split_days', '?')} gün)"
                    )
                else:
                    irr_delta = f"Toplam: {ir['total_volume_m3']:.1f} m³"
                k4.metric("FAO-56 Sulama", irr_lbl, irr_delta)
            if report.fertilization:
                tot_f = sum(report.fertilization["products_kg_da"].values())
                k5.metric("Gübre Önerisi", f"{tot_f:.1f} kg/da", f"{len(report.fertilization['products_kg_da'])} ticari ürün")

            # İş Akışı Adımları (Görsel Kartlar)
            st.subheader("⚙️ İş Akışı Adımları (Pipeline)")
            step_cols = st.columns(max(1, len(report.steps)))
            for col, st_rec in zip(step_cols, report.steps):
                col.markdown(render_step_card_html(st_rec), unsafe_allow_html=True)

            st.write("")
            # Önerilen Eylemler ve Uyarılar
            act_col, warn_col = st.columns([3, 2])
            with act_col:
                st.subheader("📋 Bugünün Eylem Planı")
                for a in report.actions:
                    disp = format_action_display(a, report)
                    amt_txt = f" — **{disp['amount_text']}**" if disp["amount_text"] else ""
                    status_tag = f" `[{disp['status_label']}]`" if disp["status_label"] else ""
                    cites = " " + "".join(f"[{c}]" for c in a.citations) if a.citations else ""
                    lines = [f"- **{disp['title']}**{amt_txt}{status_tag}{cites}"]
                    if disp["split_note"]:
                        lines.append(f"  - _{disp['split_note']}_")
                    if a.reason:
                        lines.append(f"  - _{a.reason}_")
                    st.markdown("\n".join(lines))
            with warn_col:
                st.subheader("⚠️ Uyarılar ve Guardrail")
                if report.warnings:
                    for w in report.warnings:
                        st.warning(w)
                else:
                    st.success("Aktif sistem veya sensör uyarısı bulunmuyor.")

            st.divider()
            left_col, right_col = st.columns(2)

            # Sol: İklim + FAO-56 Hesaplama Detayı
            with left_col:
                st.subheader("🌤️ İklim Ajanı Değerlendirmesi")
                if report.climate:
                    c = report.climate
                    src_label = format_weather_source(c.data_source, c.is_fallback_data)
                    if ctrl.last_weather_mode == "live" and c.is_fallback_data and ctrl.last_weather_fallback_reason:
                        st.warning(
                            f"⚠️ Canlı modda yedek (Mock) veriye düşüldü — Sebep: {ctrl.last_weather_fallback_reason}"
                        )
                    st.write(c.summary)
                    st.caption(
                        f"Sıcaklık: **{c.temp_min_c}..{c.temp_max_c} °C** | Nem: **%{c.humidity_mean}** | "
                        f"Rüzgar (2m): **{c.wind_2m_ms} m/s** | Efektif Yağış: **{c.effective_rain_mm} mm** | "
                        f"Yöntem: _{c.et0_method}_ | Kaynak: `{src_label}`"
                    )
                    st.info(f"🕒 **Önerilen Sulama Zamanı:** {c.irrigation_timing}")
                    for rf in c.risks:
                        st.error(
                            f"**[{format_risk_code(rf.code)} - {format_level_label(rf.severity)}]** {rf.message}"
                        )

                st.subheader("🧮 FAO-56 Deterministik Doz Hesabı")
                if report.irrigation:
                    ir = report.irrigation
                    sp = ir.get("split_application") if isinstance(ir, dict) else None
                    split_line = ""
                    if isinstance(sp, dict) and sp.get("capped"):
                        split_line = (
                            f"\n- **Bölünmüş Uygulama:** Tek seferlik üst sınır `{sp.get('applied_gross_mm', ir['gross_mm']):.1f} mm brüt` "
                            f"(`{ir['total_volume_m3']} m³`); toplam ihtiyaç `{sp.get('total_required_gross_mm', ir['gross_mm'])} mm brüt`, "
                            f"kalan `{sp.get('remaining_gross_mm', 0)} mm` (`{sp.get('recommended_split_days', '?')}` güne bölünmüş)"
                        )
                    st.markdown(
                        f"- **Su Dengesi:** ETc `{ir['etc_mm']} mm` | TAW `{ir['taw_mm']} mm` | "
                        f"RAW `{ir['raw_mm']} mm` | Tahmini Tükenme `{ir['depletion_mm']} mm`\n"
                        f"- **Nem Projeksiyonu:** Tahmini `%{ir['predicted_moisture_pct']}` → Hedef `%{ir['target_moisture_pct']}`\n"
                        f"- **Sulama Dozu:** Net `{ir['net_mm']} mm`, Brüt `{ir['gross_mm']} mm`, "
                        f"Toplam `{ir['total_volume_m3']} m³` ({report.area_da:g} da){split_line}"
                    )
                if report.fertilization:
                    fp = report.fertilization
                    nut_str = ", ".join(f"**{k}**: {v} kg/da" for k, v in fp["nutrients_kg_da"].items())
                    st.markdown(f"- **Saf Besin İhtiyacı:** {nut_str}")
                    if fp["products_kg_da"]:
                        prod_rows = [
                            {
                                "Ticari Gübre": k,
                                "Birim Doz (kg/da)": v,
                                "Uygulama Başına (kg/da)": fp["per_application_kg_da"].get(k, v),
                                f"Toplam ({report.area_da:g} da, kg)": fp["products_total_kg"].get(k, 0.0),
                            }
                            for k, v in fp["products_kg_da"].items()
                        ]
                        st.dataframe(prod_rows, use_container_width=True, hide_index=True)

            # Sağ: Toprak Sensörü Analizi + Zaman Serisi Grafiği
            with right_col:
                st.subheader("📡 Toprak Sensörü Analizi")
                if report.sensor:
                    s = report.sensor
                    st.write(s.summary)
                    param_rows = [
                        {
                            "Parametre": "Toprak Nemi",
                            "Değer": f"%{s.moisture_pct}",
                            "Hedef Aralık": f"%{ctrl.config.stage_obj.moisture_min:g}-{ctrl.config.stage_obj.moisture_max:g}",
                            "Durum": format_level_label(s.water_status),
                        }
                    ] + [
                        {
                            "Parametre": p.name,
                            "Değer": f"{p.value} {p.unit}".strip(),
                            "Hedef Aralık": p.target,
                            "Durum": format_level_label(p.status),
                        }
                        for p in s.parameters
                    ]
                    st.dataframe(param_rows, use_container_width=True, hide_index=True)

                if ctrl.sensor_source.history:
                    st.markdown("**Son Saatlik Toprak Nemi ve Sıcaklık Eğrisi**")
                    chart_data = [
                        {
                            "Zaman": r["timestamp"].strftime("%m-%d %H:%M")
                            if hasattr(r["timestamp"], "strftime")
                            else str(r["timestamp"]),
                            "Toprak Nemi (%)": r["moisture"],
                            "Sıcaklık (°C)": r["temp"],
                        }
                        for r in ctrl.sensor_source.history[-36:]
                    ]
                    st.line_chart(chart_data, x="Zaman", y=["Toprak Nemi (%)", "Sıcaklık (°C)"])

            st.divider()
            # RAG Kaynaklı Öneriler ve Canlı Soru-Cevap
            st.subheader("📚 RAG Ajanı Kaynaklı Zirai Öneriler")
            if report.guidance and report.guidance.points:
                st.caption(report.guidance.summary)
                for pt in report.guidance.points:
                    cite_str = "" if "[" in pt.text else (" " + "".join(f"[{c}]" for c in pt.citations))
                    st.markdown(f"- **[{format_topic_label(pt.topic)}]** {pt.text}{cite_str}")
                with st.expander("📖 Kullanılan Kaynak ve Kanıt Referansları"):
                    for src in report.guidance.sources:
                        st.markdown(f"- `{src}`")
            else:
                st.info("Bu çalıştırmada RAG önerisi bulunmuyor veya vektör deposu devre dışı.")

            with st.expander("🔎 Zirai Bilgi Tabanına Doğrudan Soru Sor (RAG Arama)"):
                q_text = st.text_input(
                    "Sorunuz",
                    value=f"{report.crop_name} {report.stage_name} döneminde sulama ve gübreleme nasıl yapılmalı?",
                )
                if st.button("Bilgi Tabanında Ara"):
                    rag_res = ctrl.ask_knowledge_base(q_text, crop=report.crop)
                    st.markdown(f"**Yanıt:** {rag_res['answer']}")
                    if rag_res["citations"]:
                        st.markdown("**Kaynaklar:** " + " | ".join(f"`{c}`" for c in rag_res["citations"]))

    # ==================================================================
    # SEKME 2: HITL ONAY & COOLDOWN YÖNETİMİ
    # ==================================================================
    elif active_tab == "hitl":
        feedback = st.session_state.pop("hitl_feedback", None)
        if feedback:
            fb_level, fb_msg = feedback
            if fb_level == "success":
                st.success(fb_msg)
            else:
                st.info(fb_msg)

        st.subheader("⏱️ Cooldown (Bekleme Süresi) ve Durum Hafızası")
        cd_cards = ctrl.cooldown_overview()
        cd_col1, cd_col2 = st.columns(2)
        for col, item in zip((cd_col1, cd_col2), cd_cards):
            ev = item["evaluation"]
            mem = item["memory"]
            title_lbl = "💧 Sulama Hafızası" if item["action_type"] == "sulama" else "🧪 Gübreleme Hafızası"
            with col:
                st.markdown(f"#### {title_lbl}")
                if ev.suppressed:
                    st.warning(
                        f"**Durum: {format_cooldown_status(ev.status)}** — Kalan: **{ev.remaining_hours:.1f} saat**\n\n{ev.reason}"
                    )
                elif ev.status == "broken_by_threshold":
                    st.error(f"**Durum: {format_cooldown_status(ev.status)}**\n\n{ev.reason}")
                else:
                    st.success(f"**Durum: {format_cooldown_status(ev.status)}** — {ev.reason}")

                if mem is not None:
                    sn = mem.sensor_snapshot
                    st.caption(
                        f"Son Uygulama: `{mem.last_ts.strftime('%Y-%m-%d %H:%M')}` | "
                        f"Miktar: **{mem.applied_amount:g} {mem.unit}** (`{format_approval_status(mem.decision_status)}`) | "
                        f"Kayıtlı Sensör: Nem `%{sn.moisture_pct}`, N `{sn.n_ppm}`, P `{sn.p_ppm}`, K `{sn.k_ppm}`"
                    )

        st.divider()
        st.subheader("🗳️ Aktif Oturum — Onay Bekleyen Eylem Önerileri (HITL)")
        if not active_pending:
            st.info("Aktif oturumda onay bekleyen bir sulama veya gübreleme önerisi yok.")
        else:
            for prop in active_pending:
                _render_hitl_approval_form(ctrl, prop, key_prefix="active")

        if stale_pending:
            st.write("")
            st_h1, st_h2 = st.columns([3, 1])
            with st_h1:
                st.markdown(
                    f"**🕰️ Geçmiş Oturumlardan Kalan Eski Bekleyenler:** `{len(stale_pending)} kayıt`"
                )
            with st_h2:
                if st.button("🧹 Eski Bekleyenleri Temizle", use_container_width=True, key="clear_stale_pending_btn"):
                    cleared_n = ctrl.clear_stale_pending_approvals()
                    st.session_state["hitl_feedback"] = (
                        "success",
                        f"{cleared_n} adet eski bekleyen onay kaydı temizlendi (Reddedildi olarak kapatıldı).",
                    )
                    st.rerun()

            with st.expander(f"📂 Eski Bekleyen Kayıtları Görüntüle ({len(stale_pending)} kayıt)", expanded=False):
                stale_summary_rows = [
                    {
                        "ID": p.approval_id,
                        "Oluşturulma": p.created_ts.strftime("%Y-%m-%d %H:%M"),
                        "Eylem": format_action_type(p.action_type),
                        "Durum": format_approval_status(p.status),
                        "Önerilen": f"{p.proposed_amount:g} {p.unit}",
                        "Gerekçe": p.system_reason or "-",
                    }
                    for p in stale_pending
                ]
                st.dataframe(stale_summary_rows, use_container_width=True, hide_index=True)
                for prop in stale_pending:
                    _render_hitl_approval_form(ctrl, prop, key_prefix="stale")

        st.divider()
        h_col1, h_col2 = st.columns(2)
        with h_col1:
            st.subheader("🗂️ SQLite HITL Onay Geçmişi (`approval_logs`)")
            app_rows = ctrl.approval_history(limit=20)
            if app_rows:
                clean_app = [
                    {
                        "ID": r["id"],
                        "Zaman": r["decided_ts"] or r["created_ts"],
                        "Eylem": format_action_type(r["action_type"]),
                        "Durum": format_approval_status(r["status"]),
                        "Önerilen": f"{r['proposed_amount']} {r['unit']}",
                        "Nihai": f"{r['final_amount']} {r['unit']}" if r["final_amount"] is not None else "-",
                        "Kullanıcı Gerekçesi": r["user_reason"] or "-",
                    }
                    for r in app_rows
                ]
                st.dataframe(clean_app, use_container_width=True, hide_index=True)
            else:
                st.caption("Henüz HITL onay kaydı bulunmuyor.")

        with h_col2:
            st.subheader("📜 SQLite Karar İzleri (`decision_logs`)")
            dec_rows = ctrl.decision_history(limit=20)
            if dec_rows:
                clean_dec = [
                    {
                        "ID": r["id"],
                        "Zaman": r["ts"],
                        "Karar": format_decision_action(r["action"]),
                        "Miktar": f"{r['amount']} {r['unit']}" if r["amount"] is not None else "-",
                        "Açıklama": r["reasoning"],
                    }
                    for r in dec_rows
                ]
                st.dataframe(clean_dec, use_container_width=True, hide_index=True)
            else:
                st.caption("Henüz karar logu bulunmuyor.")

    # ==================================================================
    # SEKME 3: SABİT TAKVİM vs AKILLI AJAN SİMÜLASYONU
    # ==================================================================
    elif active_tab == "bench":
        st.subheader("📈 Akıllı Ajan Sistemi vs Klasik Sabit Takvim Karşılaştırması")
        st.caption(
            "Aynı tarla, başlangıç toprak durumu ve günlük iklim dizisi üzerinde otonom ajan yaklaşımı "
            "ile periyodik sabit takvim yaklaşımını su/gübre kullanımı, stres ve karar farkları açısından kıyaslar."
        )

        with st.form("benchmark_form"):
            b1, b2, b3, b4 = st.columns(4)
            with b1:
                b_crop = st.selectbox(
                    "Ürün",
                    options=list(CROPS.keys()),
                    index=list(CROPS.keys()).index(ctrl.config.crop),
                    format_func=lambda k: CROPS[k].name,
                )
            with b2:
                b_stages = [s.key for s in get_crop(b_crop).stages]
                b_stage = st.selectbox(
                    "Gelişim Evresi",
                    options=b_stages,
                    index=b_stages.index("ciceklenme"),
                    format_func=lambda k: get_crop(b_crop).stage(k).name,
                )
            with b3:
                b_days = int(st.slider("Simülasyon Süresi (Gün)", min_value=7, max_value=60, value=21, step=1))
            with b4:
                b_prof = st.selectbox(
                    "İklim Senaryo Profili",
                    options=list(SCENARIO_PRESETS.keys()),
                    format_func=lambda k: PROFILE_LABELS.get(k, k),
                )

            def_sched = FixedScheduleConfig.for_crop(b_crop, b_stage)
            s1, s2, s3, s4 = st.columns(4)
            with s1:
                cal_irr_days = int(st.number_input("Sabit Sulama Aralığı (Gün)", 1, 15, def_sched.irrigation_interval_days))
            with s2:
                cal_irr_mm = float(st.number_input("Sabit Sulama Dozu (Brüt mm)", 5.0, 80.0, def_sched.irrigation_gross_mm, 2.0))
            with s3:
                cal_fert_days = int(st.number_input("Sabit Gübreleme Aralığı (Gün)", 2, 30, def_sched.fertilization_interval_days))
            with s4:
                cal_n_kg = float(st.number_input("Sabit Saf Azot Dozu (kg/da)", 0.0, 12.0, def_sched.fertilizer_npk_kg_da[0], 0.5))

            b_partial_refill = st.checkbox(
                "Kısmi Doldurma Modu (%80 hedef dolum)",
                value=bool(ctrl.last_benchmark and ctrl.last_benchmark.agent_refill_fraction < 1.0),
                help=(
                    "Ajan sulamada toprağı hedef üst sınırın %100'ü yerine hedef aralığın %80'ine kadar "
                    "doldurur; ani yağışlar için toprakta tampon boşluk bırakır."
                ),
            )

            run_b = st.form_submit_button("▶️ Karşılaştırma Simülasyonunu Çalıştır", type="primary")
            if run_b:
                custom_sched = FixedScheduleConfig(
                    irrigation_interval_days=cal_irr_days,
                    irrigation_gross_mm=cal_irr_mm,
                    fertilization_interval_days=cal_fert_days,
                    fertilizer_npk_kg_da=(cal_n_kg, def_sched.fertilizer_npk_kg_da[1], def_sched.fertilizer_npk_kg_da[2]),
                )
                ctrl.run_schedule_comparison(
                    crop=b_crop,
                    stage=b_stage,
                    days=b_days,
                    area_da=ctrl.config.area_da,
                    climate_profile=b_prof,
                    fixed_schedule=custom_sched,
                    partial_refill=b_partial_refill,
                )

        bench = ctrl.last_benchmark
        if bench is not None:
            sm = bench.summary
            m1, m2, m3, m4, m5 = st.columns(5)
            m1.metric(
                "Ajan Toplam Su",
                f"{bench.smart.total_water_m3:.1f} m³",
                f"{-sm.water_saved_m3:+.1f} m³ ({-sm.water_saved_pct:+.1f}%)",
                delta_color="inverse",
            )
            m2.metric(
                "Ajan Ticari Gübre",
                f"{bench.smart.total_commercial_fertilizer_kg:.1f} kg",
                f"{-sm.fertilizer_saved_kg:+.1f} kg ({-sm.fertilizer_saved_pct:+.1f}%)",
                delta_color="inverse",
            )
            m3.metric(
                "Hedef Nemde Kalma",
                f"{bench.smart.in_target_range_days}/{bench.days} gün",
                f"{sm.target_days_gained:+d} gün fark",
            )
            m4.metric(
                "Kritik Stres Günü",
                f"{bench.smart.critical_stress_days} gün",
                f"Takvim: {bench.fixed_calendar.critical_stress_days} gün",
            )
            m5.metric(
                "Farklı Karar Günü",
                f"{sm.differing_decision_days}/{bench.days} gün",
                f"Drenaj farkı: {-sm.drainage_reduced_pct_pts:+.1f} puan",
            )

            # SVG Hedef Bantlı Toprak Nemi Grafiği
            st.markdown(bench.to_svg_moisture_chart(), unsafe_allow_html=True)

            series = bench.to_chart_series()
            ch1, ch2 = st.columns(2)
            with ch1:
                st.markdown("**Kümülatif Sulama Suyu Tüketimi (m³)**")
                st.line_chart(
                    series["cumulative_water"],
                    x="Gün",
                    y=["Akıllı Ajan Kümülatif Su (m³)", "Sabit Takvim Kümülatif Su (m³)"],
                )
            with ch2:
                st.markdown("**Kümülatif Ticari Gübre Kullanımı (kg/da)**")
                st.line_chart(
                    series["cumulative_fertilizer"],
                    x="Gün",
                    y=["Akıllı Ajan Kümülatif Gübre (kg/da)", "Sabit Takvim Kümülatif Gübre (kg/da)"],
                )

            st.markdown("#### Sayısal Kıyaslama Özeti")
            st.dataframe(bench.to_summary_rows(), use_container_width=True, hide_index=True)

            with st.expander("📅 Sulama / Gübreleme Takvimini Göster", expanded=False):
                st.markdown("**Günlük Uygulanan Sulama Suyu ve Yağış (mm)**")
                st.bar_chart(
                    series["daily_water"],
                    x="Gün",
                    y=["Akıllı Ajan (mm)", "Sabit Takvim (mm)", "Yağış (mm)"],
                )

                st.markdown("#### Gün Gün Adım ve Karar Farkları")
                daily_rows = bench.to_daily_rows()
                st.dataframe(daily_rows, use_container_width=True, hide_index=True)

            dl1, dl2 = st.columns(2)
            dl1.download_button(
                "📥 Karşılaştırma Raporunu İndir (.md)",
                data=bench.to_markdown(),
                file_name=f"karsilastirma_{bench.crop}_{bench.days}gun.md",
                mime="text/markdown",
            )
            dl2.download_button(
                "📥 Günlük Karşılaştırma Verisini İndir (.csv)",
                data=_rows_to_csv(daily_rows),
                file_name=f"karsilastirma_{bench.crop}_{bench.days}gun.csv",
                mime="text/csv",
            )

    # ==================================================================
    # SEKME 4: GÜNLÜK RAPOR
    # ==================================================================
    elif active_tab == "rep":
        if report is None:
            st.info("Rapor görüntülemek için önce analizi çalıştırın.")
        else:
            r_dl1, r_dl2 = st.columns(2)
            r_dl1.download_button(
                "📥 Günlük Raporu İndir (.md)",
                data=report.to_markdown(),
                file_name=f"rapor_{report.crop}_{report.report_date.isoformat()}.md",
                mime="text/markdown",
            )
            r_dl2.download_button(
                "📥 Yapılandırılmış Raporu İndir (.json)",
                data=json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2),
                file_name=f"rapor_{report.crop}_{report.report_date.isoformat()}.json",
                mime="application/json",
            )
            st.divider()
            st.markdown(report.to_markdown())

    # ==================================================================
    # SEKME 5: NASIL KULLANILIR?
    # ==================================================================
    elif active_tab == "guide":
        _render_how_to_use_tab()

    _render_api_key_floating_notice(ctrl)


if __name__ == "__main__":
    main()
