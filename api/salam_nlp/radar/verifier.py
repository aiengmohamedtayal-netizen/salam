"""
verifier.py — Hybrid Retriever + NLI Claim Verification Engine (Top-3 Multi-Evidence Aggregation).

Architecture:
  1. Retriever: intfloat/multilingual-e5-small
     - Encodes query as "query: <text>" with normalized embeddings
     - Computes cosine similarity against pre-computed evidence_embeddings.npy
     - Collects up to top_k = 3 candidates meeting retrieval_threshold (0.84)
     - Abstains if zero candidates meet retrieval_threshold

  2. NLI Verifier: MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7
     - Premise = candidate evidence text, Hypothesis = claim text
     - Evaluates all retrieved candidates (up to 3)
     - Decision policy:
       - Contradiction candidate (contra >= 0.65 and contra > entail) -> select max contra -> "potentially_misleading"
       - Entailment candidate (entail >= 0.75 and entail > contra) -> select max entail -> "verified"
       - Otherwise -> select top similarity candidate -> "circulating" or "needs_verification" with "أولي" confidence

  3. Epistemic Humility:
     - Unverified/abstained claims capped at "أولي" (if score >= 0.84) or "منخفض"
     - Verified claims with score >= 0.90 -> "مؤكد", >= 0.80 -> "مرتفع", >= 0.65 -> "متوسط", else "أولي"

PRIVACY: This module NEVER logs or persists user claim text.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from threading import Lock
from typing import Any

import numpy as np

logger = logging.getLogger("amal.radar.verifier")

DISCLAIMER_AR = (
    "التقييم استرشادي مبني على رصد مؤشرات الشك ومضاهاة قاعدة الأدلة المتاحة "
    "ولا يُغني عن التوثيق المستقل."
)
DISCLAIMER_EN = (
    "This assessment is indicative and based on linguistic risk signals and "
    "available evidence matching. It does not replace independent verification."
)


@dataclass
class VerificationResult:
    api_status: str          # "ok" | "abstained"
    status: str              # "verified" | "potentially_misleading" | "needs_verification" | "circulating"
    confidence: str          # Arabic confidence label
    confidence_en: str       # English confidence label
    indicators: list[str]    # Arabic indicator labels
    indicators_en: list[str] # English indicator labels
    explanation: str
    explanation_en: str
    matched_evidence: dict[str, Any] | None   # {"id", "source"} or None
    sources: list[dict]      # formatted for UI sources array
    disclaimer: str
    disclaimer_en: str
    evidence_context: list[dict[str, Any]] | None = None


_CONFIDENCE_MAP_AR = {
    "منخفض": "منخفض",
    "أولي": "أولي",
    "متوسط": "متوسط",
    "مرتفع": "مرتفع",
    "مؤكد": "مؤكد",
}
_CONFIDENCE_MAP_EN = {
    "منخفض": "Low",
    "أولي": "Preliminary",
    "متوسط": "Moderate",
    "مرتفع": "High",
    "مؤكد": "Confirmed",
}


def _score_to_confidence(score: float, status: str) -> str:
    """
    Epistemic humility confidence mapping.
    Unverified/abstained results are capped at 'أولي' even with high retrieval score.
    """
    if status in ("needs_verification", "circulating"):
        return "أولي" if score >= 0.84 else "منخفض"
    # Verified / potentially_misleading
    if score >= 0.90:
        return "مؤكد"
    if score >= 0.80:
        return "مرتفع"
    if score >= 0.65:
        return "متوسط"
    return "أولي"


class ClaimVerifier:
    """
    Singleton-safe claim verifier with Top-3 multi-evidence retrieval and NLI aggregation.
    Models are loaded once at startup via service.py.
    """

    def __init__(
        self,
        retriever,          # SentenceTransformer instance
        nli_pipeline,       # transformers pipeline instance
        evidence_kb: list[dict],
        evidence_embeddings: np.ndarray,
        config: dict,
        infer_lock: Lock | None = None,
        nli_lock: Lock | None = None,
    ):
        self._retriever = retriever
        self._nli = nli_pipeline
        self._kb = evidence_kb
        self._embs = evidence_embeddings          # shape (N, D), float32, L2-normalized
        self._cfg = config
        self._thresholds = config["thresholds"]
        # Separate locks so slow NLI passes never block concurrent assessment calls sharing the E5 retriever.
        self._infer_lock = infer_lock or Lock()
        self._nli_lock = nli_lock or Lock()

    def verify(
        self,
        text: str,
        indicators_matched: list,   # LinguisticIndicator list from indicators.py
        is_circulating: bool,
    ) -> VerificationResult:
        """
        Run Top-3 multi-evidence retrieval + NLI and return VerificationResult.
        PRIVACY: `text` is used only in-memory; never logged or persisted.
        """
        retrieval_threshold: float = self._thresholds["retrieval_threshold"]
        entail_thresh: float = self._thresholds["entail_verified_threshold"]
        contra_thresh: float = self._thresholds["contra_misleading_threshold"]

        # ── 1. RETRIEVAL ────────────────────────────────────────────────────
        query = f"query: {text}"
        with self._infer_lock:
            q_emb = self._retriever.encode(
                [query],
                normalize_embeddings=True,
                show_progress_bar=False,
            )  # (1, D)
        sims = (q_emb @ self._embs.T)[0]   # (N,)

        # Sort candidate indices descending by similarity
        sorted_indices = np.argsort(sims)[::-1]

        # Collect up to top_k = 3 candidates where similarity >= retrieval_threshold
        candidates: list[tuple[int, float, dict]] = []
        for idx in sorted_indices:
            sim_val = float(sims[idx])
            if sim_val >= retrieval_threshold:
                candidates.append((int(idx), sim_val, self._kb[idx]))
                if len(candidates) >= 3:
                    break

        # ── 2. ABSTENTION CHECK ─────────────────────────────────────────────
        if not candidates:
            best_idx = int(sorted_indices[0])
            best_sim = float(sims[best_idx])
            status = "circulating" if is_circulating else "needs_verification"
            conf_key = _score_to_confidence(best_sim, status)
            return VerificationResult(
                api_status="abstained",
                status=status,
                confidence=conf_key,
                confidence_en=_CONFIDENCE_MAP_EN[conf_key],
                indicators=[i.label_ar for i in indicators_matched],
                indicators_en=[i.label_en for i in indicators_matched],
                explanation=(
                    "لم يتم العثور على أدلة أو مصادر موثقة كافية في قاعدة المعرفة "
                    "المتاحة تُمكّن من إصدار تقييم قاطع. يوصى بمراجعة المصادر الأولية بشكل مستقل."
                ),
                explanation_en=(
                    "No sufficiently matching evidence was found in the available knowledge base "
                    "to issue a definitive assessment. Independent source review is recommended."
                ),
                matched_evidence=None,
                sources=[],
                disclaimer=DISCLAIMER_AR,
                disclaimer_en=DISCLAIMER_EN,
            )

        # ── 3. NLI ACROSS CANDIDATES (UP TO 3) ───────────────────────────────
        evaluated_candidates = []
        with self._nli_lock:
            for cand_idx, sim_val, ev in candidates:
                premise = ev["text"]
                # Premise = evidence (authoritative), Hypothesis = claim (user input)
                nli_out = self._nli(
                    {"text": premise, "text_pair": text},
                    truncation=True,
                    max_length=512,
                )
                label_scores: dict[str, float] = {item["label"].lower(): item["score"] for item in nli_out}

                def _get(partial: str) -> float:
                    for label, score in label_scores.items():
                        if partial in label:
                            return score
                    return 0.0

                entail = _get("entail")
                contra = _get("contradict")
                evaluated_candidates.append({
                    "cand_idx": cand_idx,
                    "sim": sim_val,
                    "ev": ev,
                    "entail": entail,
                    "contra": contra,
                })

        # ── 4. MULTI-EVIDENCE AGGREGATION DECISION ──────────────────────────
        # Check 4a: Any candidate reaches contra >= contra_misleading_threshold and contra > entail
        contra_candidates = [
            c for c in evaluated_candidates
            if c["contra"] >= contra_thresh and c["contra"] > c["entail"]
        ]

        # Check 4b: Any candidate reaches entail >= entail_verified_threshold and entail > contra
        entail_candidates = [
            c for c in evaluated_candidates
            if c["entail"] >= entail_thresh and c["entail"] > c["contra"]
        ]

        if contra_candidates:
            # Select the candidate with highest contradiction score
            selected = max(contra_candidates, key=lambda x: x["contra"])
            ev = selected["ev"]
            status = "potentially_misleading"
            api_status = "ok"
            score = selected["contra"]
            explanation_ar = (
                f"الادعاء يتعارض مع أدلة موثقة من المصدر: «{ev['source']}». "
                "يرجى مراجعة المصادر الأولية قبل مشاركة هذا المحتوى."
            )
            explanation_en = (
                f"The claim contradicts documented evidence from: «{ev['source']}». "
                "Please consult primary sources before sharing this content."
            )
            final_indicators = indicators_matched

        elif entail_candidates:
            # Select the candidate with highest entailment score
            selected = max(entail_candidates, key=lambda x: x["entail"])
            ev = selected["ev"]
            status = "verified"
            api_status = "ok"
            score = selected["entail"]
            explanation_ar = (
                f"الادعاء يتوافق مع أدلة موثقة من المصدر: «{ev['source']}». "
                "تم التحقق من صحة المحتوى استناداً إلى مصادر رسمية ومعتمدة."
            )
            explanation_en = (
                f"The claim aligns with documented evidence from: «{ev['source']}». "
                "Content has been cross-checked against official and accredited sources."
            )
            final_indicators = []  # No risk indicators for verified content

        else:
            # Neither condition strongly met -> select top-similarity evidence (candidates[0])
            selected = evaluated_candidates[0]
            ev = selected["ev"]
            status = "circulating" if is_circulating else "needs_verification"
            api_status = "abstained"
            score = max(selected["entail"], selected["contra"])
            explanation_ar = (
                "لم يتم التوصل إلى نتيجة قاطعة. الأدلة المتاحة لا تؤكد ولا تنفي الادعاء "
                "بشكل كافٍ. يُوصى بمراجعة المصادر الأولية."
            )
            explanation_en = (
                "No conclusive result reached. Available evidence neither strongly supports "
                "nor contradicts the claim. Independent source review is recommended."
            )
            final_indicators = indicators_matched

        conf_key = _score_to_confidence(score, status)

        # ── 5. BUILD SOURCES ─────────────────────────────────────────────────
        sources = []
        if status != "needs_verification" or api_status == "ok":
            seen_sources = set()
            for cand in [selected] + [c for c in evaluated_candidates if c != selected]:
                s_name = cand["ev"]["source"]
                if s_name not in seen_sources:
                    seen_sources.add(s_name)
                    sources.append({
                        "name": s_name,
                        "nameEn": s_name,
                        "relevance": "مصدر مطابق من قاعدة الأدلة",
                        "relevanceEn": "Matched source from evidence knowledge base",
                        "status": "متاح للمراجعة",
                        "statusEn": "Available for review",
                    })

        evidence_context = [
            {
                "id": cand["ev"]["id"],
                "source": cand["ev"]["source"],
                "text": cand["ev"]["text"],
                "sim": round(cand["sim"], 4),
                "entail": round(cand["entail"], 4),
                "contra": round(cand["contra"], 4),
            }
            for cand in [selected] + [c for c in evaluated_candidates if c != selected]
        ]

        return VerificationResult(
            api_status=api_status,
            status=status,
            confidence=conf_key,
            confidence_en=_CONFIDENCE_MAP_EN[conf_key],
            indicators=[i.label_ar for i in final_indicators],
            indicators_en=[i.label_en for i in final_indicators],
            explanation=explanation_ar,
            explanation_en=explanation_en,
            matched_evidence={"id": ev["id"], "source": ev["source"]},
            sources=sources,
            disclaimer=DISCLAIMER_AR,
            disclaimer_en=DISCLAIMER_EN,
            evidence_context=evidence_context,
        )
