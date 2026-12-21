"""
service.py — Singleton model loader for the Radar Verification Engine.

Models are loaded ONCE at application startup via `initialize_radar()`.
Subsequent requests call `get_radar_service()` which returns the cached
singleton — zero per-request model loading.

Fail-safe: If model weights cannot be loaded (network error, missing files),
the service sets `_service = None` and the FastAPI handler returns 503.

PRIVACY: No user text is logged or stored anywhere in this module.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from .verifier import ClaimVerifier

logger = logging.getLogger("amal.radar.service")

_ARTIFACTS_DIR = Path(__file__).parent / "artifacts"

_lock = Lock()
_service: "RadarService | None" = None
_load_attempted = False
_shared_retriever_info: tuple[object, Lock, str, str] | None = None


class RadarService:
    """
    Public interface for claim verification.  Wraps ClaimVerifier with
    preprocessing and indicator detection.
    """

    def __init__(self, verifier: "ClaimVerifier"):
        self._verifier = verifier

    def run(self, text: str, language: str = "ar") -> dict:
        """
        Full pipeline: normalize → detect indicators → verify → serialize.
        Returns a dict suitable for direct JSON serialization in the API handler.

        PRIVACY: `text` stays in this call stack only. Never written anywhere.
        """
        from .preprocess import normalize_arabic_minimal
        from .indicators import detect_indicators, is_circulating_phrasing

        norm_text = normalize_arabic_minimal(text)
        indicators_matched = detect_indicators(norm_text)
        is_circulating = is_circulating_phrasing(norm_text)

        result = self._verifier.verify(
            text=norm_text,
            indicators_matched=indicators_matched,
            is_circulating=is_circulating,
        )

        return {
            "api_status": result.api_status,
            "status": result.status,
            "confidence": result.confidence,
            "confidenceEn": result.confidence_en,
            # claimText intentionally NOT included — privacy constraint
            "indicators": result.indicators,
            "indicatorsEn": result.indicators_en,
            "explanation": result.explanation,
            "explanationEn": result.explanation_en,
            "matchedEvidence": result.matched_evidence,
            "sources": result.sources,
            "disclaimer": result.disclaimer,
            "disclaimerEn": result.disclaimer_en,
            "_evidence_context": result.evidence_context or [],
        }


def initialize_radar() -> None:
    """
    Load models into the global singleton.  Call once from FastAPI lifespan.
    Thread-safe. Logs failure but does NOT raise — the endpoint returns 503 instead.
    """
    global _service, _load_attempted

    with _lock:
        if _load_attempted:
            return
        _load_attempted = True

    logger.info("radar_service: loading artifacts from %s", _ARTIFACTS_DIR)
    try:
        # Load config
        config_path = _ARTIFACTS_DIR / "radar_config.json"
        with config_path.open(encoding="utf-8") as f:
            config = json.load(f)

        # Load knowledge base
        kb_path = _ARTIFACTS_DIR / "evidence_kb.json"
        with kb_path.open(encoding="utf-8") as f:
            evidence_kb: list[dict] = json.load(f)

        # Load pre-computed embeddings
        emb_path = _ARTIFACTS_DIR / "evidence_embeddings.npy"
        evidence_embeddings = np.load(str(emb_path)).astype(np.float32)

        # Validate KB / embeddings alignment
        if len(evidence_kb) != evidence_embeddings.shape[0]:
            raise ValueError(
                f"KB has {len(evidence_kb)} entries but embeddings have "
                f"{evidence_embeddings.shape[0]} rows — mismatch."
            )

        # Import heavy deps late so the module is importable even without torch
        import torch
        from sentence_transformers import SentenceTransformer
        from transformers import AutoModelForSequenceClassification, AutoTokenizer, pipeline as hf_pipeline

        device = "cuda" if torch.cuda.is_available() else "cpu"
        logger.info("radar_service: using device=%s", device)

        retriever_name = config["retriever_model"]
        nli_name = config["nli_model"]

        logger.info("radar_service: loading retriever '%s'", retriever_name)
        try:
            retriever = SentenceTransformer(retriever_name, device=device, local_files_only=True)
        except Exception:
            retriever = SentenceTransformer(retriever_name, device=device)

        logger.info("radar_service: loading NLI model '%s'", nli_name)
        try:
            nli_tokenizer = AutoTokenizer.from_pretrained(nli_name, local_files_only=True)
            nli_model = AutoModelForSequenceClassification.from_pretrained(nli_name, local_files_only=True)
            nli_pipe = hf_pipeline(
                "text-classification",
                model=nli_model,
                tokenizer=nli_tokenizer,
                device=0 if device == "cuda" else -1,
                top_k=None,
            )
        except Exception:
            nli_pipe = hf_pipeline(
                "text-classification",
                model=nli_name,
                device=0 if device == "cuda" else -1,
                top_k=None,   # return all labels with scores
            )

        from .verifier import ClaimVerifier
        shared_retriever_lock = Lock()
        nli_lock = Lock()
        verifier = ClaimVerifier(
            retriever=retriever,
            nli_pipeline=nli_pipe,
            evidence_kb=evidence_kb,
            evidence_embeddings=evidence_embeddings,
            config=config,
            infer_lock=shared_retriever_lock,
            nli_lock=nli_lock,
        )

        with _lock:
            global _service, _shared_retriever_info
            _service = RadarService(verifier)
            _shared_retriever_info = (retriever, shared_retriever_lock, retriever_name, device)

        logger.info("radar_service: ready ✓ (KB=%d entries, emb=%s)", len(evidence_kb), evidence_embeddings.shape)

    except Exception as exc:
        logger.error("radar_service: failed to load — %s", type(exc).__name__)
        # _service stays None; callers check get_radar_service() for None


def get_radar_service() -> "RadarService | None":
    """Return the loaded singleton, or None if models failed to load."""
    return _service


def get_shared_retriever(model_name: str, device: str) -> tuple[object, Lock] | None:
    """Return `(retriever, infer_lock)` if Radar already loaded the matching SentenceTransformer."""
    info = _shared_retriever_info
    if info is None:
        return None
    retriever, infer_lock, loaded_name, loaded_device = info
    if loaded_name == model_name and loaded_device == device:
        return retriever, infer_lock
    return None
