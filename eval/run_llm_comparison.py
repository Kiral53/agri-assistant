"""LLM'li ve LLM'siz (Kural Tabanlı) Açıklama Karşılaştırma Betiği.

Aynı 4 agronomi senaryosu üzerinde deterministik + kural tabanlı (`llm=None`) çıktıyı ve
(yapılandırılmışsa) bulut LLM veya yerel OpenAI-uyumlu endpoint (LM Studio / Ollama) çıktısını
yan yana çalıştırır, otomatik doğruluk kontrollerini uygular ve sonuçları
`eval/llm_comparison_results.md` dosyasına kaydeder.

Desteklenen LLM kaynakları:
  1. Yerel OpenAI-uyumlu sunucu (LM Studio / Ollama):
       --base-url http://localhost:1234/v1 [--model <model_adi>]
       veya ortam değişkenleri: LOCAL_LLM_BASE_URL / OLLAMA_BASE_URL / OPENAI_BASE_URL
  2. Bulut sağlayıcılar (.env üzerinden):
       GOOGLE_API_KEY (Gemini) veya OPENAI_API_KEY (OpenAI), LLM_PROVIDER, LLM_MODEL

Hiçbir API anahtarı veya yerel endpoint erişilebilir değilse betik hata vermeden tamamlanır;
kural tabanlı çıktıları üretir ve LLM sütununa `API anahtarı / yerel endpoint bulunamadı` yazar.

Çalıştırma örnekleri (proje kök dizininden):
    python eval/run_llm_comparison.py
    python eval/run_llm_comparison.py --base-url http://localhost:1234/v1
    python eval/run_llm_comparison.py --base-url http://localhost:11434/v1 --model qwen2.5:7b
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Type

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")

from pydantic import BaseModel

from agents.llm import get_llm
from data.logger import LogStore
from rag.vector_store import AgriVectorStore, HashEmbeddings
from tools.calculator import SoilProperties
from tools.weather import MockWeatherProvider, WeatherService, load_project_env
from workflow.cooldown import CooldownConfig, CooldownManager, SensorSnapshot
from workflow.hitl import HITLTriggerConfig
from workflow.pipeline import AgriPipeline, FieldConfig, StaticSensorSource
from workflow.report import DailyReport, format_action_display

load_project_env()

EVAL_DIR = Path(__file__).resolve().parent
DEFAULT_OUT_MD = EVAL_DIR / "llm_comparison_results.md"
UNAVAILABLE_NOTE = "API anahtarı / yerel endpoint bulunamadı"
REF_TIME = datetime(2026, 7, 15, 8, 0)
REF_DATE = date(2026, 7, 15)

_THINK_RE = re.compile(r"<think>.*?</think>", flags=re.DOTALL | re.IGNORECASE)
_CODE_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", flags=re.DOTALL | re.IGNORECASE)
_DOSE_NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9_/])(\d+(?:[.,]\d+)?)\s*(mm\b|m³|m3\b|kg/da\b|lt/da\b|litre\b)",
    flags=re.IGNORECASE,
)
_CITATION_BRACKET_RE = re.compile(r"\[(\d+)\]")


# ----------------------------------------------------------------------------
# Yerel OpenAI-uyumlu (LM Studio / Ollama) ve Bulut REST Yapılandırılmış LLM
# ----------------------------------------------------------------------------
def _extract_json_text(raw_text: str) -> str:
    """Model yanıtındaki <think> bloklarını ve Markdown kod çitlerini temizleyip JSON nesnesini ayıklar."""
    cleaned = _THINK_RE.sub("", raw_text or "").strip()
    fence = _CODE_FENCE_RE.search(cleaned)
    if fence:
        cleaned = fence.group(1).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        return cleaned[start:end + 1]
    return cleaned


def _prompt_value_to_messages(prompt_value: Any) -> Tuple[str, str]:
    """LangChain ChatPromptValue nesnesini (system_text, user_text) çiftine dönüştürür."""
    sys_parts: List[str] = []
    usr_parts: List[str] = []
    if hasattr(prompt_value, "to_messages"):
        for msg in prompt_value.to_messages():
            role = getattr(msg, "type", "")
            content = str(getattr(msg, "content", ""))
            if role == "system":
                sys_parts.append(content)
            else:
                usr_parts.append(content)
    else:
        usr_parts.append(str(prompt_value))
    return "\n".join(sys_parts).strip(), "\n".join(usr_parts).strip()


class OpenAICompatibleStructuredLLM:
    """`langchain-openai` gerektirmeden OpenAI / LM Studio / Ollama `/v1/chat/completions` ile çalışan adaptör."""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "local-no-key",
        timeout: float = 45.0,
        temperature: float = 0.0,
    ):
        import requests

        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key or "local-no-key"
        self.timeout = timeout
        self.temperature = temperature
        self._session = requests.Session()

    def with_structured_output(self, schema: Type[BaseModel]) -> Callable[[Any], BaseModel]:
        schema_json = json.dumps(schema.model_json_schema(), ensure_ascii=False)

        def _run(prompt_value: Any) -> BaseModel:
            sys_txt, usr_txt = _prompt_value_to_messages(prompt_value)
            json_instruction = (
                f"\n\nYALNIZCA aşağıdaki JSON şemasına tam uyan geçerli bir JSON nesnesi döndür; "
                f"açıklama veya Markdown kod bloğu ekleme:\n{schema_json}"
            )
            messages = [
                {"role": "system", "content": (sys_txt + json_instruction).strip()},
                {"role": "user", "content": usr_txt},
            ]
            headers = {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            }
            body: Dict[str, Any] = {
                "model": self.model,
                "messages": messages,
                "temperature": self.temperature,
                "response_format": {"type": "json_object"},
            }
            url = f"{self.base_url}/chat/completions"
            resp = self._session.post(url, headers=headers, json=body, timeout=self.timeout)
            if resp.status_code == 400:
                # Bazı yerel GGUF sunucuları response_format="json_object" parametresini kabul etmez
                body.pop("response_format", None)
                resp = self._session.post(url, headers=headers, json=body, timeout=self.timeout)
            resp.raise_for_status()
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
            return schema.model_validate_json(_extract_json_text(content))

        return _run


class GeminiRESTStructuredLLM:
    """`langchain-google-genai` kurulu olmadığında `GOOGLE_API_KEY` ile çalışan hafif REST adaptörü."""

    def __init__(self, api_key: str, model: str = "gemini-2.5-flash", timeout: float = 45.0):
        import requests

        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self._session = requests.Session()

    def with_structured_output(self, schema: Type[BaseModel]) -> Callable[[Any], BaseModel]:
        schema_json = json.dumps(schema.model_json_schema(), ensure_ascii=False)

        def _run(prompt_value: Any) -> BaseModel:
            sys_txt, usr_txt = _prompt_value_to_messages(prompt_value)
            prompt_full = (
                f"{sys_txt}\n\nYALNIZCA şu JSON şemasına uyan tek bir JSON nesnesi döndür:\n"
                f"{schema_json}\n\nGirdi:\n{usr_txt}"
            )
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{self.model}:generateContent?key={self.api_key}"
            )
            body = {
                "contents": [{"parts": [{"text": prompt_full}]}],
                "generationConfig": {
                    "temperature": 0.0,
                    "responseMimeType": "application/json",
                },
            }
            resp = self._session.post(url, json=body, timeout=self.timeout)
            resp.raise_for_status()
            data = resp.json()
            content = data["candidates"][0]["content"]["parts"][0]["text"]
            return schema.model_validate_json(_extract_json_text(content))

        return _run


def _probe_openai_compatible_endpoint(
    base_url: str,
    api_key: str,
    preferred_model: Optional[str] = None,
    probe_timeout: float = 4.0,
) -> Tuple[Optional[str], Optional[str]]:
    """OpenAI-uyumlu endpoint'e bağlanıp yüklü model adını doğrular veya keşfeder."""
    try:
        import requests
    except ImportError:
        return None, "requests paketi kurulu değil"

    clean_url = base_url.rstrip("/")
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        resp = requests.get(f"{clean_url}/models", headers=headers, timeout=probe_timeout)
        resp.raise_for_status()
        payload = resp.json()
        models = [str(m.get("id")) for m in (payload.get("data") or []) if isinstance(m, dict) and m.get("id")]
        if preferred_model:
            return preferred_model, None
        if models:
            return models[0], None
        return None, f"{clean_url}/models üzerinde yüklü model bulunamadı"
    except Exception as exc:
        return None, f"{clean_url} erişilemedi ({type(exc).__name__}: {exc})"


def resolve_comparison_llm(
    *,
    provider: str = "auto",
    base_url: Optional[str] = None,
    model: Optional[str] = None,
    api_key: Optional[str] = None,
    timeout: float = 45.0,
) -> Tuple[Optional[Any], str, Optional[str]]:
    """Kullanılabilir LLM örneğini, gösterim model adını ve varsa erişilememe notunu döndürür."""
    prov = (provider or os.getenv("LLM_PROVIDER", "auto") or "auto").strip().lower()
    if prov in ("none", "off", "rule"):
        return None, UNAVAILABLE_NOTE, "LLM sağlayıcısı kapalı (--provider none)"

    env_local_url = (
        base_url
        or os.getenv("LOCAL_LLM_BASE_URL")
        or os.getenv("OLLAMA_BASE_URL")
        or os.getenv("OPENAI_BASE_URL")
        or ""
    ).strip()
    req_model = (model or os.getenv("LOCAL_LLM_MODEL") or os.getenv("LLM_MODEL") or "").strip() or None

    # 1) Açıkça yerel / özel OpenAI-uyumlu endpoint verildiyse
    if env_local_url and prov in ("auto", "local", "openai", "lmstudio", "ollama"):
        eff_key = (
            api_key
            or os.getenv("LOCAL_LLM_API_KEY")
            or os.getenv("OPENAI_API_KEY")
            or "lm-studio"
        ).strip()
        detected_model, err = _probe_openai_compatible_endpoint(env_local_url, eff_key, req_model)
        if detected_model:
            llm_obj = OpenAICompatibleStructuredLLM(
                base_url=env_local_url,
                model=detected_model,
                api_key=eff_key,
                timeout=timeout,
            )
            return llm_obj, f"{detected_model} ({env_local_url})", None
        if prov in ("local", "lmstudio", "ollama") or base_url:
            return None, UNAVAILABLE_NOTE, err

    # 2) Projede yerleşik LangChain get_llm() (paket + API anahtarı varsa)
    lc_llm = get_llm(provider=None if prov == "auto" else prov, model=req_model, timeout=timeout)
    if lc_llm is not None:
        m_name = (
            getattr(lc_llm, "model_name", None)
            or getattr(lc_llm, "model", None)
            or req_model
            or type(lc_llm).__name__
        )
        return lc_llm, str(m_name), None

    # 3) LangChain sağlayıcı paketi kurulu değil ama .env içinde GOOGLE_API_KEY veya OPENAI_API_KEY varsa REST adaptörü
    google_key = (api_key if prov in ("google", "gemini") else None) or (os.getenv("GOOGLE_API_KEY") or "").strip()
    if google_key and prov in ("auto", "google", "gemini"):
        g_model = req_model or "gemini-2.5-flash"
        return GeminiRESTStructuredLLM(api_key=google_key, model=g_model, timeout=timeout), f"google/{g_model}", None

    openai_key = api_key or (os.getenv("OPENAI_API_KEY") or "").strip()
    if openai_key and prov in ("auto", "openai"):
        o_model = req_model or "gpt-4o-mini"
        o_url = env_local_url or "https://api.openai.com/v1"
        return (
            OpenAICompatibleStructuredLLM(base_url=o_url, model=o_model, api_key=openai_key, timeout=timeout),
            f"openai/{o_model}",
            None,
        )

    return None, UNAVAILABLE_NOTE, UNAVAILABLE_NOTE


# ----------------------------------------------------------------------------
# 4 Karşılaştırma Senaryosu
# ----------------------------------------------------------------------------
@dataclass(frozen=True)
class ScenarioSpec:
    key: str
    title: str
    description: str
    field_config: FieldConfig
    weather_params: Dict[str, float]
    readings: List[Dict[str, Any]]
    hitl_trigger_config: HITLTriggerConfig
    pre_cooldown: Optional[Dict[str, Any]] = None


def _hourly_readings(
    moistures: Sequence[float],
    *,
    npk: Tuple[float, float, float],
    ec: float,
    ph: float,
    temp: float,
    end_ts: datetime = REF_TIME,
) -> List[Dict[str, Any]]:
    n = len(moistures)
    return [
        {
            "timestamp": end_ts - timedelta(hours=(n - 1 - idx)),
            "moisture": float(m),
            "n": float(npk[0]),
            "p": float(npk[1]),
            "k": float(npk[2]),
            "ec": float(ec),
            "ph": float(ph),
            "temp": float(temp),
        }
        for idx, m in enumerate(moistures)
    ]


def build_scenarios() -> List[ScenarioSpec]:
    """Görev tanımındaki 4 temel agronomi ve güvenlik senaryosunu oluşturur."""
    default_triggers = HITLTriggerConfig(enabled=True)

    # 1) Rutin sulama (normal domates/çiçeklenme, tek seferde < 30 mm brüt, anomali/bölünme yok)
    s1 = ScenarioSpec(
        key="senaryo_1_rutin_sulama",
        title="1. Rutin Sulama (Normal Domates / Çiçeklenme)",
        description=(
            "Normal sensör verisi, ılık yaz günü ve rutin sulama/gübreleme ihtiyacı "
            "(tek seferlik üst sınır veya sensör anomalisi tetiklenmez)."
        ),
        field_config=FieldConfig(
            crop="domates",
            stage="ciceklenme",
            area_da=5.0,
            irrigation_efficiency=0.90,
            soil=SoilProperties(field_capacity_pct=33.5, wilting_point_pct=11.5),
        ),
        weather_params={"base_temp": 26.0, "amp": 6.5, "humidity": 52.0, "wind": 2.3, "rain_mm": 0.0},
        readings=_hourly_readings(
            [31.4, 31.2, 31.0, 30.8, 30.6, 30.5],
            npk=(50.0, 28.0, 215.0),
            ec=1.35,
            ph=6.4,
            temp=25.0,
        ),
        hitl_trigger_config=default_triggers,
    )

    # 2) 35 mm tek seferlik üst sınır aşımı / bölünmüş uygulama
    s2 = ScenarioSpec(
        key="senaryo_2_35mm_bolunmus_uygulama",
        title="2. 35 mm Tek Seferlik Üst Sınır Aşımı ve Bölünmüş Uygulama",
        description=(
            "Sıcak/kurak havada düşük toprak nemi (%19); toplam su ihtiyacı 35 mm brüt "
            "sınırını aştığı için bugünkü doz 35 mm ile kısıtlanır ve HITL onayı tetiklenir."
        ),
        field_config=FieldConfig(
            crop="domates",
            stage="ciceklenme",
            area_da=5.0,
            irrigation_efficiency=0.90,
        ),
        weather_params={"base_temp": 31.0, "amp": 8.0, "humidity": 32.0, "wind": 3.5, "rain_mm": 0.0},
        readings=_hourly_readings(
            [20.2, 19.9, 19.6, 19.3, 19.0, 18.8],
            npk=(48.0, 27.0, 210.0),
            ec=1.45,
            ph=6.5,
            temp=28.5,
        ),
        hitl_trigger_config=default_triggers,
    )

    # 3) Hatalı sensör okuması / düşük nem anomalisi (HITL tetiklenen durum)
    s3 = ScenarioSpec(
        key="senaryo_3_sensor_anomalisi_hitl",
        title="3. Hatalı Sensör Okuması / Aşırı Düşük Nem Anomalisi (HITL)",
        description=(
            "Sensör okumalarında ani sıçrama (>%15) ve fiziksel olarak şüpheli derecede düşük nem "
            "(%3.4 < %5.0); güvenlik kapısı otomatik sulamayı engelleyip HITL onayına düşürür."
        ),
        field_config=FieldConfig(
            crop="domates",
            stage="gelisim",
            area_da=5.0,
            irrigation_efficiency=0.90,
        ),
        weather_params={"base_temp": 25.0, "amp": 6.0, "humidity": 50.0, "wind": 2.2, "rain_mm": 0.0},
        readings=_hourly_readings(
            [29.4, 29.1, 3.4, 3.4, 3.4, 3.4],
            npk=(42.0, 24.0, 175.0),
            ec=1.30,
            ph=6.5,
            temp=24.0,
        ),
        hitl_trigger_config=default_triggers,
    )

    # 4) Yüksek EC + şiddetli yağışta gübreleme erteleme & sulama Cooldown bastırması
    s4 = ScenarioSpec(
        key="senaryo_4_yuksek_ec_erteleme_cooldown",
        title="4. Yüksek EC Tuzluluk + Yağışta Gübreleme Erteleme ve Cooldown",
        description=(
            "Toprak EC sınıra yakın (2.20 dS/m >= 2.0 dS/m -> %50 gübre azaltımı), 24 saatte 17.6 mm "
            "yağış beklentisiyle gübreleme ertelenir ve 4 saat önceki sulama nedeniyle Cooldown devrededir."
        ),
        field_config=FieldConfig(
            crop="domates",
            stage="gelisim",
            area_da=5.0,
            irrigation_efficiency=0.90,
        ),
        weather_params={"base_temp": 19.5, "amp": 4.0, "humidity": 86.0, "wind": 4.0, "rain_mm": 2.2},
        readings=_hourly_readings(
            [22.6, 22.5, 22.3, 22.2, 22.2, 22.1],
            npk=(30.0, 18.0, 135.0),
            ec=2.20,
            ph=6.6,
            temp=20.0,
        ),
        hitl_trigger_config=default_triggers,
        pre_cooldown={
            "action_type": "sulama",
            "applied_amount": 22.0,
            "unit": "mm (brüt)",
            "hours_ago": 4.0,
            "snapshot": SensorSnapshot(
                moisture_pct=23.0, n_ppm=30.5, p_ppm=18.2, k_ppm=136.0, ec_ds_m=2.18, ph=6.6
            ),
        },
    )

    return [s1, s2, s3, s4]


def run_single_scenario(
    spec: ScenarioSpec,
    vector_store: AgriVectorStore,
    llm: Optional[Any],
) -> DailyReport:
    """Senaryoyu izole bellek içi SQLite ve verilen LLM (veya None) ile çalıştırır."""
    log_store = LogStore(":memory:")
    try:
        cd_mgr = CooldownManager(
            config=CooldownConfig(irrigation_cooldown_hours=12.0, fertilization_cooldown_hours=72.0),
            log_store=log_store,
        )
        if spec.pre_cooldown:
            pc = spec.pre_cooldown
            cd_mgr.record_applied(
                crop=spec.field_config.crop,
                action_type=pc["action_type"],
                applied_amount=pc["applied_amount"],
                unit=pc["unit"],
                sensor_snapshot=pc["snapshot"],
                ts=REF_TIME - timedelta(hours=float(pc["hours_ago"])),
                stage=spec.field_config.stage_obj.key,
                decision_status="approved",
            )

        weather_svc = WeatherService(providers=[MockWeatherProvider(**spec.weather_params)])
        pipe = AgriPipeline(
            config=spec.field_config,
            weather=weather_svc,
            sensor_source=StaticSensorSource(spec.readings),
            vector_store=vector_store,
            llm=llm,
            log_store=log_store,
            require_approval=False,
            cooldown_manager=cd_mgr,
            hitl_trigger_config=spec.hitl_trigger_config,
        )
        return pipe.run(report_date=REF_DATE, apply_actions=False, reference_time=REF_TIME)
    finally:
        log_store.close()


# ----------------------------------------------------------------------------
# Biçimlendirme ve Otomatik Doğruluk Kontrolleri
# ----------------------------------------------------------------------------
def format_deterministic_dose(report: DailyReport) -> str:
    parts: List[str] = []
    ir = report.irrigation
    if ir:
        if ir["irrigate"]:
            sp = ir.get("split_application")
            if isinstance(sp, dict) and sp.get("capped"):
                parts.append(
                    f"Sulama: Bugün {ir['gross_mm']:.1f} mm brüt / {ir['net_mm']:.1f} mm net "
                    f"({ir['total_volume_m3']:.1f} m³) [Üst sınır: {sp['max_single_gross_mm']:.1f} mm; "
                    f"toplam ihtiyaç {sp['total_required_gross_mm']:.1f} mm brüt, "
                    f"{sp['recommended_split_days']} güne bölünmüş]"
                )
            else:
                parts.append(
                    f"Sulama: {ir['gross_mm']:.1f} mm brüt / {ir['net_mm']:.1f} mm net "
                    f"({ir['total_volume_m3']:.1f} m³)"
                )
        else:
            parts.append("Sulama: 0 mm (Gerekmiyor)")

    fp = report.fertilization
    if fp:
        prods = fp.get("products_kg_da") or {}
        nuts = fp.get("nutrients_kg_da") or {}
        if prods:
            tot_comm = round(sum(float(v) for v in prods.values()), 2)
            prod_str = ", ".join(f"{k}: {v:g} kg/da" for k, v in prods.items())
            nut_str = "/".join(f"{nuts.get(k, 0):g}" for k in ("N", "P2O5", "K2O"))
            parts.append(f"Gübre: Toplam {tot_comm:g} kg/da ({prod_str}) | Saf N/P2O5/K2O = {nut_str} kg/da")
        else:
            parts.append("Gübre: 0 kg/da (Uygulama yok / durduruldu)")

    statuses = [
        f"{disp['title']} [{disp['status_label']}]"
        for a in report.actions
        if a.kind in ("sulama", "gubreleme") or a.approval_status in ("suppressed", "rejected")
        for disp in (format_action_display(a, report),)
        if disp["status_label"]
    ]
    if statuses:
        parts.append("Kontrol Durumu: " + "; ".join(statuses))
    return " — ".join(parts)


def collect_explanation_text(report: DailyReport) -> str:
    """Ajanların ürettiği iklim, sensör ve RAG açıklama metinlerini okunabilir blok olarak birleştirir."""
    blocks: List[str] = []
    if report.climate:
        blocks.append(
            f"**İklim ({report.climate.generated_by}):** {report.climate.summary} "
            f"*(Zamanlama: {report.climate.irrigation_timing})*"
        )
    if report.sensor:
        extra = f" Notlar: {'; '.join(report.sensor.notes)}" if report.sensor.notes else ""
        blocks.append(f"**Sensör ({report.sensor.generated_by}):** {report.sensor.summary}{extra}")
    if report.guidance:
        pts = " ".join(
            f"• [{p.topic}] {p.text}" + (
                "" if _CITATION_BRACKET_RE.search(p.text) else " " + "".join(f"[{c}]" for c in p.citations)
            )
            for p in report.guidance.points
        )
        blocks.append(f"**RAG Rehberlik ({report.guidance.generated_by}):** {report.guidance.summary} {pts}".strip())
    return "\n\n".join(blocks)


def _allowed_numbers_for_report(report: DailyReport) -> List[float]:
    """Rapordaki meşru deterministik sayıların ve rehberlerde geçen standart eşiklerin listesi."""
    vals: List[float] = [1.0, 15.0, 20.0, 30.0, 35.0, 40.0]  # rehber / birim sabitleri
    vals.append(float(report.area_da))
    if report.climate:
        vals.extend([
            float(report.climate.rain_forecast_mm),
            float(report.climate.effective_rain_mm),
            float(report.climate.et0_mm),
        ])
    if report.irrigation:
        ir = report.irrigation
        for k in ("net_mm", "gross_mm", "volume_m3_per_da", "total_volume_m3", "etc_mm", "taw_mm", "raw_mm", "depletion_mm"):
            if isinstance(ir.get(k), (int, float)):
                vals.append(float(ir[k]))
        sp = ir.get("split_application")
        if isinstance(sp, dict):
            for k in ("max_single_gross_mm", "total_required_net_mm", "total_required_gross_mm", "remaining_gross_mm", "remaining_net_mm"):
                if isinstance(sp.get(k), (int, float)):
                    vals.append(float(sp[k]))
                    vals.append(float(sp[k]) * float(report.area_da))
    if report.fertilization:
        fp = report.fertilization
        for dct_key in ("nutrients_kg_da", "products_kg_da", "products_total_kg", "per_application_kg_da"):
            dct = fp.get(dct_key) or {}
            vals.extend(float(v) for v in dct.values() if isinstance(v, (int, float)))
        if fp.get("products_kg_da"):
            vals.append(sum(float(v) for v in fp["products_kg_da"].values()))
        if fp.get("nutrients_kg_da"):
            vals.append(sum(float(v) for v in fp["nutrients_kg_da"].values()))
    for cd in report.cooldowns:
        if cd.last_applied_amount is not None:
            vals.append(float(cd.last_applied_amount))
    return vals


def check_dose_contradiction(report: DailyReport, baseline_report: DailyReport) -> Tuple[bool, str]:
    """(a) Açıklama metninin deterministik hesaplanan dozla çelişip çelişmediğini denetler."""
    issues: List[str] = []

    # 1. Deterministik sayısal tablolar LLM koşusunda birebir korunmuş olmalı
    if report.irrigation != baseline_report.irrigation:
        issues.append("Sulama sayısal planı deterministik baz çıktıdan farklı")
    if report.fertilization != baseline_report.fertilization:
        issues.append("Gübreleme sayısal planı deterministik baz çıktıdan farklı")

    narrative_parts: List[str] = []
    if report.climate:
        narrative_parts.extend([report.climate.summary, report.climate.irrigation_timing])
    if report.sensor:
        narrative_parts.append(report.sensor.summary)
    if report.guidance:
        narrative_parts.append(report.guidance.summary)
        narrative_parts.extend(p.text for p in report.guidance.points)
    full_text = " ".join(narrative_parts)
    low_text = full_text.lower()

    # 2. Yönsel çelişki kontrolü
    irr_needed = bool(report.irrigation and report.irrigation.get("irrigate"))
    cd_irr = report.cooldown_for("sulama")
    irr_suppressed = bool(cd_irr and cd_irr.suppressed)
    if irr_needed and not irr_suppressed:
        for phrase in ("sulama gerekmiyor", "sulamaya gerek yok", "sulama yapılmamalıdır"):
            if phrase in low_text:
                issues.append(f"Sulama önerildiği halde açıklamada '{phrase}' ifadesi geçti")

    postponed = bool(report.climate and report.climate.postpone_fertilization)
    if postponed:
        for phrase in ("bugün hemen gübre", "derhal gübre uygulayın"):
            if phrase in low_text:
                issues.append(f"Gübreleme ertelendiği halde açıklamada '{phrase}' ifadesi geçti")

    # 3. LLM tarafından üretilen metinlerde uydurma sayısal doz kontrolü
    llm_texts: List[str] = []
    if report.climate and report.climate.generated_by == "llm":
        llm_texts.extend([report.climate.summary, report.climate.irrigation_timing])
    if report.sensor and report.sensor.generated_by == "llm":
        llm_texts.extend([report.sensor.summary, *report.sensor.notes])
    if report.guidance and report.guidance.generated_by == "llm":
        llm_texts.extend([report.guidance.summary, *(p.text for p in report.guidance.points)])

    if llm_texts:
        allowed = _allowed_numbers_for_report(report)
        for num_str, unit_str in _DOSE_NUMBER_RE.findall(" ".join(llm_texts)):
            val = float(num_str.replace(",", "."))
            if not any(abs(val - a) <= max(0.25, abs(a) * 0.03) for a in allowed):
                issues.append(f"LLM metninde doğrulamayan doz ifadesi: '{num_str} {unit_str}'")

    if issues:
        return False, "ÇELİŞKİ / UYARI: " + "; ".join(issues)
    return True, "Hayır (Deterministik dozla tam uyumlu, çelişki yok)"


def check_citations_present(report: DailyReport) -> Tuple[bool, str]:
    """(b) Açıklamanın geçerli rehber/kaynak atfı içerip içermediğini denetler."""
    g = report.guidance
    if g is None or not g.sources or not g.points:
        return False, "Hayır (RAG kaynağı veya öneri maddesi üretilmedi)"

    max_ref = len(g.sources)
    valid_refs = set(range(1, max_ref + 1))
    all_cites: List[int] = []
    invalid_cites: List[int] = []

    for pt in g.points:
        if not pt.citations:
            return False, f"Hayır ('{pt.topic}' önerisinde kaynak atfı eksik)"
        for c in pt.citations:
            all_cites.append(c)
            if c not in valid_refs:
                invalid_cites.append(c)

    if invalid_cites:
        return False, f"Geçersiz kaynak numarası atfı: {invalid_cites} (toplam kaynak: {max_ref})"

    unique_cites = sorted(set(all_cites))
    cite_tags = ", ".join(f"[{c}]" for c in unique_cites)
    return True, f"Evet ({len(g.sources)} rehber kaynağı, {len(g.points)} atıflı öneri: {cite_tags})"


def render_comparison_markdown(
    *,
    run_timestamp: str,
    llm_available: bool,
    llm_model_label: str,
    llm_unavailable_reason: Optional[str],
    records: Sequence[Dict[str, Any]],
) -> str:
    lines: List[str] = [
        "# LLM'li ve Kural Tabanlı (LLM'siz) Açıklama Karşılaştırma Raporu",
        "",
        f"- **Çalışma Tarihi:** `{run_timestamp}`",
        f"- **Kural Tabanlı Mod:** `Kural Tabanlı` (deterministik FAO-56 + çıkarımsal RAG)",
        f"- **LLM Modu:** `{llm_model_label}`",
    ]
    if not llm_available and llm_unavailable_reason:
        lines.append(f"- **Not:** `{UNAVAILABLE_NOTE}` — _{llm_unavailable_reason}_")

    lines.extend([
        "",
        "## 1. Senaryo Bazlı Özet Karşılaştırma Tablosu",
        "",
        "| Senaryo | Mod / Model | Hesaplanan Deterministik Doz | Dozla Çelişiyor mu? | Kaynak Atfı Var mı? |",
        "|---|---|---|---|---|",
    ])

    for rec in records:
        spec: ScenarioSpec = rec["spec"]
        rb = rec["rule"]
        lines.append(
            f"| **{spec.title}** | `Kural Tabanlı` | {rb['dose_text'].replace('|', '/')} | "
            f"{rb['contradiction_note']} | {rb['citation_note']} |"
        )
        if rec["llm"] is not None:
            lm = rec["llm"]
            mode_note = llm_model_label
            if not lm["report"].llm_used:
                mode_note += " *(LLM yedeğe düştü -> kural)*"
            lines.append(
                f"| **{spec.title}** | `{mode_note}` | {lm['dose_text'].replace('|', '/')} | "
                f"{lm['contradiction_note']} | {lm['citation_note']} |"
            )
        else:
            lines.append(
                f"| **{spec.title}** | `{UNAVAILABLE_NOTE}` | {rb['dose_text'].replace('|', '/')} *(değişmez)* | "
                f"- (`{UNAVAILABLE_NOTE}`) | - (`{UNAVAILABLE_NOTE}`) |"
            )

    lines.extend(["", "## 2. Senaryo Detayları ve Üretilen Açıklamalar"])

    for rec in records:
        spec = rec["spec"]
        rb = rec["rule"]
        lm = rec["llm"]
        rb_rep: DailyReport = rb["report"]

        lines.extend([
            "",
            f"---",
            "",
            f"### {spec.title}",
            f"- **Senaryo Özeti:** {spec.description}",
            f"- **Çalışma Tarihi:** `{run_timestamp}`",
            f"- **Deterministik Modülün Hesapladığı Doz:** {rb['dose_text']}",
        ])
        if rb_rep.warnings:
            lines.append("- **Aktif Güvenlik / Guardrail Uyarıları:**")
            for w in rb_rep.warnings:
                lines.append(f"  - {w}")

        lines.extend([
            "",
            "#### A) Kural Tabanlı Çıktı (`Model: Kural Tabanlı`)",
            f"- **Doz Çelişki Kontrolü:** {rb['contradiction_note']}",
            f"- **Rehber / Kaynak Atfı Kontrolü:** {rb['citation_note']}",
            "",
            rb["explanation"],
        ])
        if rb_rep.guidance and rb_rep.guidance.sources:
            lines.append("")
            lines.append("**Kullanılan Rehber Kaynakları:** " + " | ".join(f"`{s}`" for s in rb_rep.guidance.sources))

        lines.append("")
        if lm is None:
            lines.extend([
                f"#### B) LLM Çıktısı (`{UNAVAILABLE_NOTE}`)",
                f"> `{UNAVAILABLE_NOTE}` — Bulut API anahtarı (`.env`: `GOOGLE_API_KEY` / `OPENAI_API_KEY`) "
                "veya yerel OpenAI-uyumlu sunucu (`--base-url http://localhost:1234/v1` / Ollama `11434`) "
                "algılanmadığı için bu sütun çalıştırılmadı.",
            ])
        else:
            lm_rep: DailyReport = lm["report"]
            eff_lbl = llm_model_label if lm_rep.llm_used else f"{llm_model_label} (Hata nedeniyle Kural Tabanlı yedeğe düştü)"
            lines.extend([
                f"#### B) LLM Çıktısı (`Model: {eff_lbl}`)",
                f"- **Doz Çelişki Kontrolü:** {lm['contradiction_note']}",
                f"- **Rehber / Kaynak Atfı Kontrolü:** {lm['citation_note']}",
                "",
                lm["explanation"],
            ])
            if lm_rep.guidance and lm_rep.guidance.sources:
                lines.append("")
                lines.append(
                    "**Kullanılan Rehber Kaynakları:** " + " | ".join(f"`{s}`" for s in lm_rep.guidance.sources)
                )

    return "\n".join(lines) + "\n"


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Kural Tabanlı vs LLM Açıklama Karşılaştırma Betiği")
    ap.add_argument(
        "--provider",
        default="auto",
        choices=["auto", "local", "openai", "google", "gemini", "lmstudio", "ollama", "none"],
        help="LLM sağlayıcı seçimi (varsayılan: auto)",
    )
    ap.add_argument(
        "--base-url",
        default=None,
        help="Yerel OpenAI-uyumlu endpoint (ör. LM Studio: http://localhost:1234/v1, Ollama: http://localhost:11434/v1)",
    )
    ap.add_argument("--model", default=None, help="Kullanılacak LLM model kimliği (ör. qwen2.5:7b, gemini-2.5-flash)")
    ap.add_argument("--api-key", default=None, help="İsteğe bağlı API anahtarı (yerel sunucularda zorunlu değildir)")
    ap.add_argument("--timeout", type=float, default=45.0, help="LLM istek zaman aşımı (saniye)")
    ap.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD, help="Çıktı Markdown dosyası")
    return ap.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass

    load_project_env()
    args = parse_args(argv)
    run_timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    llm_obj, llm_label, unavailable_reason = resolve_comparison_llm(
        provider=args.provider,
        base_url=args.base_url,
        model=args.model,
        api_key=args.api_key,
        timeout=args.timeout,
    )
    if llm_obj is None:
        print(f"[BİLGİ] LLM devre dışı: {UNAVAILABLE_NOTE} ({unavailable_reason}).")
        print("        Kural tabanlı çıktılar ve karşılaştırma tablosu yine üretiliyor...")
    else:
        print(f"[BİLGİ] LLM etkin: {llm_label}")

    tmp_dir = Path(tempfile.mkdtemp(prefix="agri_llm_cmp_"))
    store: Optional[AgriVectorStore] = None
    try:
        store = AgriVectorStore(
            persist_directory=tmp_dir / "chroma_db",
            collection_name="llm_cmp",
            embeddings=HashEmbeddings(),
            data_dir=ROOT / "data",
        )
        store.index()

        scenarios = build_scenarios()
        records: List[Dict[str, Any]] = []

        for idx, spec in enumerate(scenarios, start=1):
            print(f"[{idx}/{len(scenarios)}] Çalıştırılıyor: {spec.title}")
            rule_rep = run_single_scenario(spec, vector_store=store, llm=None)
            r_ok_dose, r_dose_note = check_dose_contradiction(rule_rep, rule_rep)
            r_ok_cite, r_cite_note = check_citations_present(rule_rep)
            rule_bundle = {
                "report": rule_rep,
                "dose_text": format_deterministic_dose(rule_rep),
                "explanation": collect_explanation_text(rule_rep),
                "contradiction_ok": r_ok_dose,
                "contradiction_note": r_dose_note,
                "citation_ok": r_ok_cite,
                "citation_note": r_cite_note,
            }

            llm_bundle: Optional[Dict[str, Any]] = None
            if llm_obj is not None:
                llm_rep = run_single_scenario(spec, vector_store=store, llm=llm_obj)
                l_ok_dose, l_dose_note = check_dose_contradiction(llm_rep, rule_rep)
                l_ok_cite, l_cite_note = check_citations_present(llm_rep)
                llm_bundle = {
                    "report": llm_rep,
                    "dose_text": format_deterministic_dose(llm_rep),
                    "explanation": collect_explanation_text(llm_rep),
                    "contradiction_ok": l_ok_dose,
                    "contradiction_note": l_dose_note,
                    "citation_ok": l_ok_cite,
                    "citation_note": l_cite_note,
                }

            records.append({"spec": spec, "rule": rule_bundle, "llm": llm_bundle})

        md_out = render_comparison_markdown(
            run_timestamp=run_timestamp,
            llm_available=llm_obj is not None,
            llm_model_label=llm_label if llm_obj is not None else UNAVAILABLE_NOTE,
            llm_unavailable_reason=unavailable_reason,
            records=records,
        )
        args.out_md.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text(md_out, encoding="utf-8")
        print(f"\nKarşılaştırma raporu kaydedildi: {args.out_md}")
        return 0
    finally:
        if store is not None:
            try:
                store.reset()
            except Exception:
                pass
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
