"""RAG Getirme (Retrieval) Değerlendirme Betiği: HashEmbeddings vs. Çok Dilli Anlamsal Embedding.

`eval/rag_eval_questions.json` içindeki Türkçe çiftçi sorularını `data/guides/` bilgi tabanı
üzerinde çalıştırır; her iki embedding yaklaşımı için `hit@1`, `hit@3`, doğru soru sayısı ve
başarısız soruları hesaplayarak hem Markdown hem JSON formatında kaydeder.

Çalıştırma örnekleri (proje kök dizininden):
    python eval/run_rag_eval.py
    python eval/run_rag_eval.py --semantic-model intfloat/multilingual-e5-small
"""
from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")

from langchain_core.embeddings import Embeddings

from rag.vector_store import AgriVectorStore, Evidence, HashEmbeddings

EVAL_DIR = Path(__file__).resolve().parent
DEFAULT_QUESTIONS_PATH = EVAL_DIR / "rag_eval_questions.json"
DEFAULT_OUT_MD = EVAL_DIR / "rag_eval_results.md"
DEFAULT_OUT_JSON = EVAL_DIR / "rag_eval_results.json"
DEFAULT_SEMANTIC_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"


class SentenceTransformerEmbeddings(Embeddings):
    """`sentence-transformers` kütüphanesini doğrudan saran LangChain uyumlu embedding sınıfı.

    `intfloat/*e5*` ailesi modeller için sorgularda `query: `, dokümanlarda `passage: ` önekini
    otomatik uygular (`use_e5_prefix=True`).
    """

    def __init__(self, model_name: str, use_e5_prefix: Optional[bool] = None):
        from sentence_transformers import SentenceTransformer

        self.model_name = model_name
        self.model_id = model_name.split("/")[-1]
        self._is_e5 = ("e5" in model_name.lower()) if use_e5_prefix is None else bool(use_e5_prefix)
        self._model = SentenceTransformer(model_name)

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        inputs = [f"passage: {t}" for t in texts] if self._is_e5 else texts
        vecs = self._model.encode(inputs, normalize_embeddings=True, show_progress_bar=False)
        return [v.tolist() for v in vecs]

    def embed_query(self, text: str) -> List[float]:
        q = f"query: {text}" if self._is_e5 else text
        vec = self._model.encode(q, normalize_embeddings=True, show_progress_bar=False)
        return vec.tolist()


def _try_load_semantic_embeddings(
    model_name: str,
    use_e5_prefix: Optional[bool] = None,
) -> Tuple[Optional[Embeddings], Optional[str]]:
    """`sentence-transformers` kuruluysa modeli yükler; değilse kurulum komutuyla birlikte None döner."""
    try:
        import sentence_transformers  # noqa: F401
    except ImportError:
        msg = (
            "`sentence-transformers` paketi kurulu değil. Çok dilli anlamsal embedding "
            "karşılaştırmasını etkinleştirmek için şu komutu çalıştırın:\n"
            "    pip install sentence-transformers"
        )
        print(f"[UYARI] {msg}")
        return None, "pip install sentence-transformers gerekli (sentence-transformers yüklü değil)"

    try:
        emb = SentenceTransformerEmbeddings(model_name=model_name, use_e5_prefix=use_e5_prefix)
        emb.embed_query("deneme sorgusu")
        return emb, None
    except Exception as exc:
        msg = (
            f"Anlamsal model ('{model_name}') yüklenemedi ({type(exc).__name__}: {exc}). "
            "Paket eksikse `pip install sentence-transformers` komutunu çalıştırın veya modelin "
            "yerel önbellekte / internet erişiminde olduğundan emin olun."
        )
        print(f"[UYARI] {msg}")
        return None, f"Model yüklenemedi ({type(exc).__name__}: {exc})"


def load_questions(path: Path) -> List[Dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list) or not data:
        raise ValueError(f"Soru dosyası boş veya geçersiz liste: {path}")
    for item in data:
        if not item.get("id") or not item.get("question") or not item.get("expected_matches"):
            raise ValueError(f"Eksik alan içeren soru kaydı: {item}")
    return data


def _tr_lower(text: str) -> str:
    return text.replace("İ", "i").replace("I", "ı").lower()


def _evidence_matches(ev: Evidence, expected_matches: Sequence[Dict[str, Any]]) -> bool:
    """Getirilen parçanın beklenen (dosya, bölüm [, anahtar kelime]) kurallarından biriyle eşleşip eşleşmediğini sınar."""
    ev_src = ev.source.strip()
    ev_sec = ev.section.strip()
    ev_text_low = _tr_lower(ev.text)

    for rule in expected_matches:
        exp_src = str(rule.get("source", "")).strip()
        exp_sec = str(rule.get("section", "")).strip()
        if exp_src and ev_src != exp_src:
            continue
        if exp_sec and ev_sec != exp_sec:
            continue
        keywords = rule.get("must_contain_any") or []
        if keywords and not any(_tr_lower(str(kw)) in ev_text_low for kw in keywords):
            continue
        return True
    return False


def evaluate_embeddings(
    label: str,
    model_name: str,
    embeddings: Embeddings,
    questions: Sequence[Dict[str, Any]],
    *,
    data_dir: Path = ROOT / "data",
    top_k: int = 3,
    use_crop_filter: bool = True,
    include_auxiliary: bool = False,
) -> Dict[str, Any]:
    """Verilen embedding modeliyle geçici ChromaDB üzerinde tüm soruları değerlendirir."""
    tmp_dir = Path(tempfile.mkdtemp(prefix="agri_rag_eval_"))
    store: Optional[AgriVectorStore] = None
    try:
        store = AgriVectorStore(
            persist_directory=tmp_dir / "chroma_db",
            collection_name="rag_eval",
            embeddings=embeddings,
            data_dir=data_dir,
        )
        idx_stats = store.index(
            include_crop_table=include_auxiliary,
            include_seed=include_auxiliary,
            use_seed_if_empty=False,
        )

        hit1_count = 0
        hit3_count = 0
        per_question: List[Dict[str, Any]] = []
        failed_hit1: List[Dict[str, Any]] = []
        failed_hit3: List[Dict[str, Any]] = []

        for q in questions:
            qid = str(q["id"])
            qtext = str(q["question"])
            qcrop = q.get("crop") if use_crop_filter else None
            expected = q["expected_matches"]

            resp = store.search(qtext, k=top_k, crop=qcrop)
            evs = resp.evidences

            first_hit_rank: Optional[int] = None
            for idx, ev in enumerate(evs, start=1):
                if _evidence_matches(ev, expected):
                    first_hit_rank = idx
                    break

            is_hit1 = first_hit_rank == 1
            is_hit3 = first_hit_rank is not None and first_hit_rank <= 3
            hit1_count += int(is_hit1)
            hit3_count += int(is_hit3)

            retrieved_summary = [
                {
                    "rank": idx,
                    "source": ev.source,
                    "section": ev.section,
                    "crop": ev.crop,
                    "score": ev.score,
                    "matched": _evidence_matches(ev, expected),
                    "preview": ev.text.replace("\n", " ")[:140],
                }
                for idx, ev in enumerate(evs, start=1)
            ]

            rec = {
                "id": qid,
                "question": qtext,
                "crop": q.get("crop"),
                "category": q.get("category", ""),
                "hit_at_1": is_hit1,
                "hit_at_3": is_hit3,
                "first_hit_rank": first_hit_rank,
                "expected_matches": expected,
                "retrieved": retrieved_summary,
            }
            per_question.append(rec)
            if not is_hit1:
                failed_hit1.append(rec)
            if not is_hit3:
                failed_hit3.append(rec)

        total = len(questions)
        return {
            "label": label,
            "model_name": model_name,
            "available": True,
            "error": None,
            "indexed_files": idx_stats.files,
            "indexed_chunks": idx_stats.chunks_total,
            "total_questions": total,
            "hit_at_1_count": hit1_count,
            "hit_at_1": round(hit1_count / total, 4) if total else 0.0,
            "hit_at_3_count": hit3_count,
            "hit_at_3": round(hit3_count / total, 4) if total else 0.0,
            "failed_at_1_count": len(failed_hit1),
            "failed_at_3_count": len(failed_hit3),
            "failed_at_1_ids": [r["id"] for r in failed_hit1],
            "failed_at_3_ids": [r["id"] for r in failed_hit3],
            "questions": per_question,
        }
    finally:
        if store is not None:
            try:
                store.reset()
            except Exception:
                pass
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _unavailable_result(label: str, model_name: str, total_questions: int, reason: str) -> Dict[str, Any]:
    return {
        "label": label,
        "model_name": model_name,
        "available": False,
        "error": reason,
        "install_command": "pip install sentence-transformers",
        "indexed_files": 0,
        "indexed_chunks": 0,
        "total_questions": total_questions,
        "hit_at_1_count": None,
        "hit_at_1": None,
        "hit_at_3_count": None,
        "hit_at_3": None,
        "failed_at_1_count": None,
        "failed_at_3_count": None,
        "failed_at_1_ids": [],
        "failed_at_3_ids": [],
        "questions": [],
    }


def _fmt_expected(expected_matches: Sequence[Dict[str, Any]]) -> str:
    parts = []
    for m in expected_matches:
        base = f"{m.get('source')} › {m.get('section')}"
        kws = m.get("must_contain_any")
        if kws:
            base += f" ({'/'.join(str(k) for k in kws)})"
        parts.append(base)
    return " veya ".join(parts)


def _fmt_top_hits(retrieved: Sequence[Dict[str, Any]]) -> str:
    if not retrieved:
        return "Sonuç yok"
    return "; ".join(
        f"#{r['rank']} {r['source']} › {r['section']} ({r['score']:.2f})"
        for r in retrieved
    )


def render_markdown_report(payload: Dict[str, Any]) -> str:
    run_ts = payload["generated_at"]
    total_q = payload["total_questions"]
    crop_flt_txt = "Açık (`crop` + `genel`)" if payload["use_crop_filter"] else "Kapalı (tüm rehberler)"
    models: List[Dict[str, Any]] = payload["models"]

    lines: List[str] = [
        "# RAG Getirme (Retrieval) Değerlendirme Raporu",
        "",
        f"- **Çalışma Tarihi:** `{run_ts}`",
        f"- **Soru Seti:** `{payload['questions_file']}` (**{total_q} soru**)",
        f"- **Bilgi Tabanı:** `data/guides/` (8 rehber dosyası) | **Ürün Filtresi:** {crop_flt_txt}",
        "",
        "## 1. Embedding Karşılaştırma Özeti",
        "",
        "| Embedding Yaklaşımı | Model Kimliği | Durum | İndeks (Parça) | Doğru @1 | Hit@1 (%) | Doğru @3 | Hit@3 (%) | Başarısız (@3) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]

    for m in models:
        if m["available"]:
            h1_pct = f"%{m['hit_at_1'] * 100:.1f}"
            h3_pct = f"%{m['hit_at_3'] * 100:.1f}"
            lines.append(
                f"| **{m['label']}** | `{m['model_name']}` | Çalıştı | {m['indexed_chunks']} | "
                f"{m['hit_at_1_count']} / {total_q} | **{h1_pct}** | "
                f"{m['hit_at_3_count']} / {total_q} | **{h3_pct}** | "
                f"{m['failed_at_3_count']} |"
            )
        else:
            lines.append(
                f"| **{m['label']}** | `{m['model_name']}` | Çalışmadı (`{m['error']}`) | - | - | - | - | - | - |"
            )

    unavailable = [m for m in models if not m["available"]]
    if unavailable:
        lines.extend([
            "",
            "> **Kurulum Notu:** Çok dilli anlamsal embedding modelini çalıştırmak için sanal ortamda",
            "> `pip install sentence-transformers` komutunu çalıştırıp betiği yeniden başlatabilirsiniz.",
        ])

    avail_models = [m for m in models if m["available"]]
    if len(avail_models) >= 2:
        base_m, sem_m = avail_models[0], avail_models[1]
        d1 = (sem_m["hit_at_1"] - base_m["hit_at_1"]) * 100.0
        d3 = (sem_m["hit_at_3"] - base_m["hit_at_3"]) * 100.0
        lines.extend([
            "",
            "### Kısa Karşılaştırma Yorumu",
            f"- **Hit@1 farkı (`{sem_m['label']}` − `{base_m['label']}`):** `{d1:+.1f}` puan "
            f"(`{sem_m['hit_at_1_count']}/{total_q}` vs `{base_m['hit_at_1_count']}/{total_q}`).",
            f"- **Hit@3 farkı (`{sem_m['label']}` − `{base_m['label']}`):** `{d3:+.1f}` puan "
            f"(`{sem_m['hit_at_3_count']}/{total_q}` vs `{base_m['hit_at_3_count']}/{total_q}`).",
        ])

    lines.extend(["", "## 2. Başarısız Olan Soruların Detayı"])
    for m in models:
        lines.append("")
        lines.append(f"### {m['label']} (`{m['model_name']}`)")
        if not m["available"]:
            lines.append(
                f"- Bu model çalıştırılamadı: **{m['error']}**. Kurulum: `pip install sentence-transformers`."
            )
            continue

        missed_3 = [q for q in m["questions"] if not q["hit_at_3"]]
        only_missed_1 = [q for q in m["questions"] if (not q["hit_at_1"]) and q["hit_at_3"]]

        lines.append(
            f"- **Hit@3 dışında kalan (tamamen kaçırılan) sorular ({len(missed_3)} adet):** "
            + (", ".join(f"`{q['id']}`" for q in missed_3) if missed_3 else "Yok (tüm sorular ilk 3'te bulundu).")
        )
        if missed_3:
            lines.extend([
                "",
                "| ID | Soru | Beklenen Kaynak › Bölüm | Getirilen İlk 3 Parça |",
                "|---|---|---|---|",
            ])
            for q in missed_3:
                safe_q = q["question"].replace("|", "\\|")
                safe_exp = _fmt_expected(q["expected_matches"]).replace("|", "\\|")
                safe_ret = _fmt_top_hits(q["retrieved"]).replace("|", "\\|")
                lines.append(f"| `{q['id']}` | {safe_q} | {safe_exp} | {safe_ret} |")

        lines.append("")
        lines.append(
            f"- **Hit@1 kaçırılıp Hit@2–3 içinde yakalanan sorular ({len(only_missed_1)} adet):** "
            + (", ".join(f"`{q['id']}` (sıra #{q['first_hit_rank']})" for q in only_missed_1) if only_missed_1 else "Yok.")
        )
        if only_missed_1:
            lines.extend([
                "",
                "| ID | Doğru Sıra | Soru | #1 Sıradaki Yanlış Parça | Beklenen Kaynak › Bölüm |",
                "|---|---|---|---|---|",
            ])
            for q in only_missed_1:
                top1 = q["retrieved"][0] if q["retrieved"] else None
                top1_str = f"{top1['source']} › {top1['section']} ({top1['score']:.2f})" if top1 else "-"
                lines.append(
                    f"| `{q['id']}` | #{q['first_hit_rank']} | {q['question'].replace('|', '\\|')} | "
                    f"{top1_str.replace('|', '\\|')} | {_fmt_expected(q['expected_matches']).replace('|', '\\|')} |"
                )

    return "\n".join(lines) + "\n"


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        description="RAG Getirme Değerlendirmesi: HashEmbeddings vs Çok Dilli Anlamsal Embedding"
    )
    ap.add_argument(
        "--semantic-model",
        default=DEFAULT_SEMANTIC_MODEL,
        help=(
            f"Karşılaştırılacak sentence-transformers modeli (varsayılan: {DEFAULT_SEMANTIC_MODEL}; "
            "alternatif: intfloat/multilingual-e5-small)"
        ),
    )
    ap.add_argument(
        "--extra-model",
        action="append",
        default=[],
        help="İsteğe bağlı ek anlamsal model (ör. --extra-model intfloat/multilingual-e5-small)",
    )
    ap.add_argument(
        "--questions",
        type=Path,
        default=DEFAULT_QUESTIONS_PATH,
        help="Değerlendirme soru seti JSON dosya yolu",
    )
    ap.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD, help="Markdown sonuç dosyası")
    ap.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON, help="JSON sonuç dosyası")
    ap.add_argument(
        "--no-crop-filter",
        action="store_true",
        help="Sorgularda ürün (crop) metadata filtresini devre dışı bırak",
    )
    ap.add_argument(
        "--include-auxiliary",
        action="store_true",
        help="data/guides/ yanında seed_data ve data/crops.py kayıtlarını da indekse dahil et",
    )
    ap.add_argument(
        "--hash-only",
        action="store_true",
        help="Anlamsal model yüklemeden yalnızca HashEmbeddings çalıştır",
    )
    return ap.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass

    args = parse_args(argv)
    questions = load_questions(args.questions)
    use_crop_filter = not args.no_crop_filter

    results: List[Dict[str, Any]] = []

    print(f"[1/2] HashEmbeddings değerlendiriliyor ({len(questions)} soru)...")
    hash_emb = HashEmbeddings()
    hash_res = evaluate_embeddings(
        label="HashEmbeddings (Çevrimdışı N-Gram)",
        model_name=hash_emb.model_id,
        embeddings=hash_emb,
        questions=questions,
        use_crop_filter=use_crop_filter,
        include_auxiliary=args.include_auxiliary,
    )
    results.append(hash_res)
    print(
        f"      -> HashEmbeddings: Hit@1 = {hash_res['hit_at_1_count']}/{len(questions)} "
        f"(%{hash_res['hit_at_1'] * 100:.1f}), Hit@3 = {hash_res['hit_at_3_count']}/{len(questions)} "
        f"(%{hash_res['hit_at_3'] * 100:.1f})"
    )

    semantic_models: List[str] = []
    if not args.hash_only:
        for m_name in [args.semantic_model, *(args.extra_model or [])]:
            cleaned = (m_name or "").strip()
            if cleaned and cleaned not in semantic_models:
                semantic_models.append(cleaned)

    for idx, sem_model_name in enumerate(semantic_models, start=2):
        short_lbl = f"Anlamsal ({sem_model_name.split('/')[-1]})"
        print(f"[{idx}/{1 + len(semantic_models)}] {sem_model_name} değerlendiriliyor...")
        sem_emb, err = _try_load_semantic_embeddings(sem_model_name)
        if sem_emb is None:
            results.append(_unavailable_result(short_lbl, sem_model_name, len(questions), err or "Yüklenemedi"))
        else:
            sem_res = evaluate_embeddings(
                label=short_lbl,
                model_name=sem_model_name,
                embeddings=sem_emb,
                questions=questions,
                use_crop_filter=use_crop_filter,
                include_auxiliary=args.include_auxiliary,
            )
            results.append(sem_res)
            print(
                f"      -> {short_lbl}: Hit@1 = {sem_res['hit_at_1_count']}/{len(questions)} "
                f"(%{sem_res['hit_at_1'] * 100:.1f}), Hit@3 = {sem_res['hit_at_3_count']}/{len(questions)} "
                f"(%{sem_res['hit_at_3'] * 100:.1f})"
            )

    payload: Dict[str, Any] = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "questions_file": str(args.questions.relative_to(ROOT))
        if args.questions.resolve().is_relative_to(ROOT.resolve())
        else str(args.questions),
        "total_questions": len(questions),
        "use_crop_filter": use_crop_filter,
        "include_auxiliary": bool(args.include_auxiliary),
        "models": results,
    }

    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_md.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    args.out_md.write_text(render_markdown_report(payload), encoding="utf-8")

    print(f"\nSonuçlar kaydedildi:\n  - Markdown : {args.out_md}\n  - JSON     : {args.out_json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
