"""
service.py — Singleton model loader and inference pipeline for Arabic psychological-awareness assessment.

Models are loaded ONCE at application startup via `initialize_assessment_models()`.
Subsequent requests call `get_assessment_service()` with zero per-request reloading.

PRIVACY: Submitted reflection text stays strictly in-memory during the call and is never logged.
"""
from __future__ import annotations

import logging
from pathlib import Path
from threading import Lock
from typing import Any

from .model import ArabicTextBundleModel, TriModalTorchModel
from .preprocess import (
    has_arabic_content,
    has_repetitive_characters,
    is_out_of_scope_input,
    normalize_for_bundle,
)

logger = logging.getLogger("amal.assessment.service")

_API_ROOT = Path(__file__).resolve().parents[2]
_lock = Lock()
_service: AssessmentModelService | None = None
_load_attempted = False


def _resolve_model_path(raw_path: str) -> Path | None:
    cleaned = (raw_path or "").strip()
    if not cleaned:
        return None
    candidate = Path(cleaned)
    if not candidate.is_absolute():
        candidate = (_API_ROOT / candidate).resolve()
    return candidate


def _map_indicator_level(prob: float) -> str:
    if prob < 0.28:
        return "minimal"
    if prob < 0.50:
        return "low"
    if prob < 0.78:
        return "moderate"
    return "elevated"


def _map_guided_level(prob: float) -> str:
    """Map calibrated probability to AssessmentResultView's 3 standard levels."""
    if prob < 0.45:
        return "low"
    if prob < 0.75:
        return "attention"
    return "elevated"


def _compute_confidence(prob: float, matched_tokens: int) -> float:
    """Compute a calibrated confidence estimate in [0.35, 0.98] from margin and token coverage."""
    margin = abs(prob - 0.5) * 2.0  # 0 at 0.5, 1 at 0.0/1.0
    coverage = min(1.0, matched_tokens / 10.0)
    raw_conf = 0.35 + 0.45 * margin + 0.18 * coverage
    return round(min(0.98, max(0.35, raw_conf)), 4)


def _compute_structured_context_adjustment(answers: dict[str, str] | None) -> tuple[float, list[dict[str, Any]]]:
    """Summarize optional guided-questionnaire selections as supporting context (non-diagnostic)."""
    if not answers:
        return 0.0, []

    scales = {
        "q_sleep": (
            {"stable": 0.0, "fluctuating": 0.5, "exhausted": 1.0},
            "نمط النوم والراحة",
            "Sleep & Rest Pattern",
            "تأثير جودة النوم والراحة المحددة في الاستبيان الموجه.",
            "Self-reported sleep and rest quality from the guided context questions.",
        ),
        "q_energy": (
            {"energetic": 0.0, "moderate": 0.5, "low_energy": 1.0},
            "مستوى الطاقة اليومي",
            "Daily Energy Level",
            "تأثير مستوى الطاقة والقدرة على أداء المهام اليومية.",
            "Self-reported daily energy and task engagement.",
        ),
        "q_social": (
            {"connected": 0.0, "selective": 0.5, "withdrawn": 1.0},
            "التواصل الاجتماعي",
            "Social Connection",
            "تأثير درجة الرغبة في التواصل أو الميل للعزلة.",
            "Self-reported social connection or preference for solitude.",
        ),
    }

    context_scores: list[float] = []
    context_factors: list[dict[str, Any]] = []
    for q_id, (mapping, name_ar, name_en, desc_ar, desc_en) in scales.items():
        val = answers.get(q_id)
        if val in mapping:
            score = mapping[val]
            context_scores.append(score)
            weight = round(20 + score * 65)
            impact_level = "high" if score >= 0.8 else ("medium" if score >= 0.4 else "low")
            impact_label = "مرتفع" if impact_level == "high" else ("متوسط" if impact_level == "medium" else "منخفض")
            context_factors.append(
                {
                    "id": f"ctx_{q_id}",
                    "nameAr": name_ar,
                    "nameEn": name_en,
                    "descriptionAr": desc_ar,
                    "descriptionEn": desc_en,
                    "impact": impact_label,
                    "impactLevel": impact_level,
                    "percentageWeight": weight,
                }
            )

    if not context_scores:
        return 0.0, []
    avg_context = sum(context_scores) / len(context_scores)
    # Mild bounded shift [-0.08, +0.08] around neutral 0.5 so text model stays primary.
    return (avg_context - 0.5) * 0.16, context_factors


def _build_guidance(level: str, language: str) -> dict[str, Any]:
    if level == "elevated":
        summary_ar = (
            "رصد النموذج مؤشرات لغوية متكررة ترتبط بالإجهاد أو الضيق النفسي. "
            "هذه النتيجة استرشادية للتوعية وليست تشخيصاً طبياً؛ يُنصح بمشاركة ما تشعر به مع شخص موثوق أو مختص معتمد."
        )
        summary_en = (
            "The model detected recurring linguistic patterns associated with emotional strain or distress. "
            "This is an exploratory awareness indicator, not a medical diagnosis; consider speaking with a trusted person or licensed specialist."
        )
        recs = [
            {
                "titleAr": "التخفيف الفوري للعبء",
                "titleEn": "Ease Immediate Load",
                "textAr": "قسّم مهامك اليومية إلى خطوات صغيرة وتجنب اتخاذ قرارات ضاغطة في لحظات الإرهاق.",
                "textEn": "Break daily tasks into small steps and postpone non-urgent decisions while feeling drained.",
            },
            {
                "titleAr": "التنفس المهدئ 4-2-6",
                "titleEn": "4-2-6 Calming Breath",
                "textAr": "شهيق هادئ لمدة 4 ثوانٍ، حبس لثانيتين، ثم زفير بطيء لـ 6 ثوانٍ لتقليل التوتر الجسدي.",
                "textEn": "Inhale gently for 4 seconds, hold for 2, and exhale slowly for 6 seconds to calm physical tension.",
            },
            {
                "titleAr": "التواصل مع الدعم المختص",
                "titleEn": "Connect with Support",
                "textAr": "إذا استمر هذا الشعور لأكثر من أسبوعين، تواصل مع مختص نفسي أو خط الدعم المجاني 16328.",
                "textEn": "If these feelings persist for over two weeks, consider reaching out to a specialist or the free support line 16328.",
            },
        ]
    elif level in ("moderate", "attention"):
        summary_ar = (
            "أظهر التحليل وجود إشارات لغوية تعكس قدراً من الضغط أو التفكير المتكرر يستحق الانتباه والاهتمام بالراحة. "
            "هذه النتيجة استرشادية ولا تغني عن التقييم المتخصص عند الحاجة."
        )
        summary_en = (
            "The analysis noticed linguistic cues reflecting accumulated pressure or worry worth mindful attention. "
            "This indicator is exploratory and does not replace professional advice if needed."
        )
        recs = [
            {
                "titleAr": "استراحة ذهنية مجدولة",
                "titleEn": "Scheduled Mental Reset",
                "textAr": "خصّص 15 دقيقة يومياً بعيداً عن الشاشات والضوضاء لإعادة ضبط إيقاع يومك.",
                "textEn": "Set aside 15 screen-free minutes daily to decompress and reset your pace.",
            },
            {
                "titleAr": "تنظيم جودة النوم",
                "titleEn": "Protect Sleep Routine",
                "textAr": "ثبّت موعد النوم قدر الإمكان وخفّف المنبهات في ساعات المساء.",
                "textEn": "Keep a consistent sleep window and reduce stimulants in the evening.",
            },
            {
                "titleAr": "مشاركة داعم قريب",
                "titleEn": "Stay Connected",
                "textAr": "الحديث مع صديق أو فرد من العائلة يساعد على تخفيف تراكم الضغوط.",
                "textEn": "Sharing how your week went with a trusted friend or family member can relieve buildup.",
            },
        ]
    else:
        summary_ar = (
            "تشير المؤشرات اللغوية المستخلصة من النص إلى نبرة متوازنة أو ضغوط ضمن النطاق المعتاد. "
            "النتيجة توعوية استرشادية وتعتمد على الكلمات المكتوبة في هذه الجلسة فقط."
        )
        summary_en = (
            "The extracted linguistic indicators point toward a relatively balanced tone or manageable strain. "
            "This awareness estimate reflects only the text submitted in this session."
        )
        recs = [
            {
                "titleAr": "تعزيز العادات الإيجابية",
                "titleEn": "Sustain Healthy Habits",
                "textAr": "حافظ على انتظام النوم والحركة البدنية الخفيفة للحفاظ على توازنك اليومي.",
                "textEn": "Maintain steady sleep and light movement to support ongoing daily balance.",
            },
            {
                "titleAr": "تدوين المشاعر دورياً",
                "titleEn": "Periodic Reflection",
                "textAr": "متابعة أفكارك كتابةً تساعدك على ملاحظة أي تغيرات مبكراً.",
                "textEn": "Brief periodic journaling helps you notice shifts in stress early on.",
            },
            {
                "titleAr": "استكشاف دليل التوعية",
                "titleEn": "Explore Awareness Guide",
                "textAr": "تصفح تمارين الاسترخاء والمقالات التوعوية في منصة أمل لتعزيز المرونة النفسية.",
                "textEn": "Browse AMAL's awareness exercises and guides to build everyday resilience.",
            },
        ]

    return {
        "summary": summary_en if language == "en" else summary_ar,
        "summaryAr": summary_ar,
        "summaryEn": summary_en,
        "recommendations": recs,
    }


def _build_text_factors(
    attributions: list[tuple[str, float]],
    prob: float,
) -> list[dict[str, Any]]:
    factors: list[dict[str, Any]] = []
    pos_tokens = [tok for tok, score in attributions if score > 0][:5]
    neg_tokens = [tok for tok, score in attributions if score < 0][:4]

    if pos_tokens:
        weight = round(min(95, max(35, prob * 100)))
        impact_level = "high" if prob >= 0.72 else "medium"
        factors.append(
            {
                "id": "nlp_distress_tokens",
                "nameAr": "مفردات دالة على الضغط أو الضيق",
                "nameEn": "Distress-Associated Vocabulary",
                "descriptionAr": f"الكلمات والعبارات الأعلى تأثيراً في رفع المؤشر: {', '.join(pos_tokens)}.",
                "descriptionEn": f"Top terms contributing to elevated strain score: {', '.join(pos_tokens)}.",
                "impact": "مرتفع" if impact_level == "high" else "متوسط",
                "impactLevel": impact_level,
                "percentageWeight": weight,
            }
        )

    if neg_tokens:
        stability_weight = round(min(90, max(25, (1.0 - prob) * 100)))
        factors.append(
            {
                "id": "nlp_protective_tokens",
                "nameAr": "مفردات التوازن والارتياح",
                "nameEn": "Protective & Grounding Vocabulary",
                "descriptionAr": f"الكلمات المرتبطة بالاستقرار أو التفاؤل في النص: {', '.join(neg_tokens)}.",
                "descriptionEn": f"Terms associated with stability or positive tone: {', '.join(neg_tokens)}.",
                "impact": "منخفض" if prob >= 0.5 else "متوسط",
                "impactLevel": "low" if prob >= 0.5 else "medium",
                "percentageWeight": stability_weight,
            }
        )

    return factors


class AssessmentModelService:
    """Coordinates text classification (`arabic_text_cpu_bundle.joblib`) and optional tri-modal PyTorch inference."""

    def __init__(
        self,
        text_bundle: ArabicTextBundleModel,
        trimodal_model: TriModalTorchModel | None = None,
    ) -> None:
        self._text_bundle = text_bundle
        self._trimodal = trimodal_model

    @property
    def has_trimodal(self) -> bool:
        return self._trimodal is not None

    @property
    def device_name(self) -> str:
        if self._trimodal is not None:
            return str(self._trimodal.device)
        return "cpu"

    def analyze_text(
        self,
        text: str,
        language: str = "ar",
        answers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Run full text inference with out-of-scope / abstention checks and XAI spans."""
        result, _ = self._analyze_text_with_svd(text, language=language, answers=answers)
        return result

    def _analyze_text_with_svd(
        self,
        text: str,
        language: str = "ar",
        answers: dict[str, str] | None = None,
    ) -> tuple[dict[str, Any], Any]:
        """Run full text inference and also return the 256-d SVD vector to avoid double encoding."""
        if is_out_of_scope_input(text):
            return ({
                "status": "out_of_scope",
                "indicator_level": None,
                "guided_level": "out_of_scope",
                "confidence_score": None,
                "distress_probability": None,
                "influenced_spans": [],
                "factors": [],
                "guidance": {
                    "summary": (
                        "The entered text appears to be code, markup, or a link outside personal reflection scope."
                        if language == "en"
                        else "النص المدخل يبدو كوداً برمجياً أو رابطاً خارج نطاق التعبير الشخصي والمشاعر."
                    ),
                    "recommendations": [],
                },
                "model_info": None,
            }, None)

        if has_repetitive_characters(text):
            return ({
                "status": "insufficient_input",
                "indicator_level": None,
                "guided_level": "insufficient",
                "confidence_score": None,
                "distress_probability": None,
                "influenced_spans": [],
                "factors": [],
                "guidance": {
                    "summary": (
                        "The text consists of repeated characters without enough linguistic signal."
                        if language == "en"
                        else "النص يحتوي على حروف متكررة دون دلالات لغوية كافية للتحليل."
                    ),
                    "recommendations": [],
                },
                "model_info": None,
            }, None)

        if not has_arabic_content(text):
            return ({
                "status": "out_of_scope",
                "indicator_level": None,
                "guided_level": "out_of_scope",
                "confidence_score": None,
                "distress_probability": None,
                "influenced_spans": [],
                "factors": [],
                "guidance": {
                    "summary": (
                        "The loaded model is trained specifically for Arabic and Egyptian-dialect reflections. Please write in Arabic."
                        if language == "en"
                        else "النموذج المحمّل مدرَّب على النصوص العربية واللهجة المصرية. يرجى كتابة النص باللغة العربية."
                    ),
                    "recommendations": [],
                },
                "model_info": None,
            }, None)

        normalized = normalize_for_bundle(text)
        pred = self._text_bundle.predict(normalized)
        matched_tokens = pred["matched_tokens"]
        is_semantic = bool(pred.get("is_semantic"))
        effective_coverage = len(normalized.split()) if is_semantic else matched_tokens

        if not is_semantic and matched_tokens < 2:
            return ({
                "status": "abstained",
                "indicator_level": None,
                "guided_level": "abstained",
                "confidence_score": None,
                "distress_probability": None,
                "influenced_spans": [],
                "factors": [],
                "guidance": {
                    "summary": (
                        "Not enough recognized Arabic emotional cues were found to produce a reliable estimate. Please add a bit more detail."
                        if language == "en"
                        else "لم تتطابق مفردات كافية مع معجم النموذج لإصدار تقدير موثوق. يرجى إضافة تفاصيل أكثر عن شعورك."
                    ),
                    "recommendations": [],
                },
                "model_info": None,
            }, None)

        base_prob = pred["distress_prob"]
        ctx_shift, ctx_factors = _compute_structured_context_adjustment(answers)
        adjusted_prob = min(0.999, max(0.001, base_prob + ctx_shift))

        indicator_level = _map_indicator_level(adjusted_prob)
        guided_level = _map_guided_level(adjusted_prob)
        confidence_score = _compute_confidence(adjusted_prob, effective_coverage)

        attributions = pred["attributions"]
        # Prefer influential tokens that support the predicted direction, falling back to highest magnitude.
        if adjusted_prob >= 0.5:
            directional = [tok for tok, score in attributions if score > 0]
        else:
            directional = [tok for tok, score in attributions if score < 0]
        influenced_spans = (directional or [tok for tok, _ in attributions])[:6]

        factors = _build_text_factors(attributions, adjusted_prob) + ctx_factors
        guidance = _build_guidance(indicator_level, language)

        trimodal_outputs: dict[str, float] | None = None
        if self._trimodal is not None:
            trimodal_outputs = self._trimodal.predict_from_svd(pred["svd_vector"])

        model_info: dict[str, Any] = {
            "name": str(pred.get("model_name") or "arabic-text-svc-calibrated"),
            "device": self.device_name,
            "matched_tokens": effective_coverage,
        }
        if trimodal_outputs is not None:
            model_info["trimodal_loaded"] = True
            model_info["trimodal_text_head_prob"] = round(trimodal_outputs["text_head_prob"], 4)
            model_info["trimodal_fusion_prob"] = round(trimodal_outputs["fusion_prob"], 4)

        return ({
            "status": "ok",
            "indicator_level": indicator_level,
            "guided_level": guided_level,
            "confidence_score": confidence_score,
            "distress_probability": round(adjusted_prob, 4),
            "influenced_spans": influenced_spans,
            "factors": factors,
            "guidance": guidance,
            "model_info": model_info,
        }, pred["svd_vector"])

    def analyze_multimodal(
        self,
        text: str,
        modality: str,
        language: str = "ar",
        visual_features: list[list[float]] | None = None,
        acoustic_features: list[list[float]] | None = None,
    ) -> dict[str, Any]:
        """
        Run multimodal inference honestly across actually available modalities.

        Raw image/audio files cannot be converted to 49-d / 1024-d feature sequences without
        external extractors not bundled with the checkpoint. We never fabricate visual/audio features.
        """
        has_text = bool(text and text.strip())
        has_vis_seq = visual_features is not None and len(visual_features) > 0
        has_aco_seq = acoustic_features is not None and len(acoustic_features) > 0

        if not has_text and not has_vis_seq and not has_aco_seq:
            raise ValueError("RAW_MEDIA_PREPROCESSING_UNAVAILABLE")

        analyzed_modalities: list[str] = []
        unprocessed_modalities: list[str] = []
        if has_text:
            analyzed_modalities.append("text")
        if modality in ("imageOnly", "multimodal", "imageVoice", "triModal"):
            if has_vis_seq:
                analyzed_modalities.append("visual_features")
            else:
                unprocessed_modalities.append("image")
        if modality in ("voiceOnly", "textVoice", "imageVoice", "triModal"):
            if has_aco_seq:
                analyzed_modalities.append("acoustic_features")
            else:
                unprocessed_modalities.append("audio")

        text_result: dict[str, Any] | None = None
        svd_vec = None
        if has_text:
            text_result, svd_vec = self._analyze_text_with_svd(text=text, language=language, answers=None)
            if text_result["status"] != "ok" and not has_vis_seq and not has_aco_seq:
                return {
                    "status": text_result["status"],
                    "modality": modality,
                    "analyzedModalities": analyzed_modalities,
                    "unprocessedModalities": unprocessed_modalities,
                    "summary": text_result["guidance"]["summary"] if text_result.get("guidance") else "",
                    "sentimentTone": None,
                    "overallRiskLevel": None,
                    "confidenceScore": None,
                    "distressProbability": None,
                    "linguisticSignals": [],
                    "visualNote": self._modality_limitation_note(unprocessed_modalities, language),
                    "trimodalInfo": None,
                }

        trimodal_outputs: dict[str, float] | None = None
        if self._trimodal is not None and (svd_vec is not None or has_vis_seq or has_aco_seq):
            trimodal_outputs = self._trimodal.predict_from_features(
                svd_vector=svd_vec,
                visual_features=visual_features,
                acoustic_features=acoustic_features,
            )
        elif (has_vis_seq or has_aco_seq) and self._trimodal is None:
            raise ValueError("TRIMODAL_CHECKPOINT_UNAVAILABLE")

        if text_result is not None and text_result["status"] == "ok":
            prob = float(text_result["distress_probability"] or 0.0)
            level = text_result["indicator_level"]
            summary = text_result["guidance"]["summary"]
            conf = text_result["confidence_score"]
            signals = text_result["influenced_spans"]
            model_info = dict(text_result["model_info"] or {})
            if trimodal_outputs is not None:
                model_info.update(
                    {
                        "trimodal_loaded": True,
                        "trimodal_outputs": {k: round(v, 4) for k, v in trimodal_outputs.items()},
                    }
                )
        else:
            # Feature-sequence-only PyTorch path (no text)
            prob = float(trimodal_outputs["fusion_prob"])
            level = _map_indicator_level(prob)
            conf = round(min(0.95, max(0.35, 0.35 + abs(prob - 0.5) * 1.2)), 4)
            signals = []
            summary = (
                "Inference completed on the submitted pre-extracted feature sequences using the tri-modal checkpoint."
                if language == "en"
                else "تم إجراء الاستدلال على متسلسلات الخصائص المستخرجة عبر النموذج ثلاثي الوسائط."
            )
            model_info = {
                "name": "salam-trimodal-colab",
                "device": self.device_name,
                "trimodal_loaded": True,
                "trimodal_outputs": {k: round(v, 4) for k, v in trimodal_outputs.items()},
            }

        if language == "en":
            tone_map = {
                "minimal": "Balanced / Calm",
                "low": "Mild / Manageable",
                "moderate": "Strained / Attentive",
                "elevated": "Distressed / Heavy",
            }
            risk_map = {
                "minimal": "Minimal",
                "low": "Low",
                "moderate": "Moderate",
                "elevated": "Elevated",
            }
        else:
            tone_map = {
                "minimal": "متوازنة ومستقرة",
                "low": "هادئة مع ضغوط خفيفة",
                "moderate": "مشحونة وتستحق الانتباه",
                "elevated": "مُثقلة بالضيق النفسي",
            }
            risk_map = {
                "minimal": "مستقر",
                "low": "منخفض",
                "moderate": "متوسط يستحق الانتباه",
                "elevated": "مرتفع يستدعي الدعم",
            }

        return {
            "status": "ok",
            "modality": modality,
            "analyzedModalities": analyzed_modalities,
            "unprocessedModalities": unprocessed_modalities,
            "summary": summary,
            "sentimentTone": tone_map.get(level, level),
            "overallRiskLevel": risk_map.get(level, level),
            "confidenceScore": conf,
            "distressProbability": round(prob, 4),
            "linguisticSignals": signals,
            "visualNote": self._modality_limitation_note(unprocessed_modalities, language),
            "trimodalInfo": model_info,
        }

    @staticmethod
    def _modality_limitation_note(unprocessed_modalities: list[str], language: str) -> str | None:
        if not unprocessed_modalities:
            return None
        joined = ", ".join(unprocessed_modalities)
        if language == "en":
            return (
                f"Unprocessed raw modalities ({joined}): visual (49-d facial landmark) and acoustic (1024-d speech embedding) "
                "encoders require upstream feature-extraction models not bundled here. No fake features were generated; "
                "only the actually provided/evaluated modalities were scored."
            )
        return (
            f"الوسائط غير المعالجة ({joined}): مشفّرا الصورة (49 بُعداً) والصوت (1024 بُعداً) يتطلبان مستخرِجات خصائص خارجية غير مرفقة؛ "
            "لم يتم توليد أي خصائص وهمية، ويعكس التقييم الوسائط المُعالَجة فعلياً فقط."
        )


def initialize_assessment_models(
    text_model_path: str | None = None,
    trimodal_model_path: str | None = None,
    device_preference: str | None = None,
) -> None:
    """Load assessment models into the global singleton once. Logs errors without raising."""
    global _service, _load_attempted

    from app.config import settings

    with _lock:
        if _load_attempted:
            return
        _load_attempted = True

    raw_text_path = settings.text_model_path if text_model_path is None else text_model_path
    raw_trimodal_path = settings.trimodal_model_path if trimodal_model_path is None else trimodal_model_path
    pref_device = settings.model_device if device_preference is None else device_preference

    resolved_text = _resolve_model_path(raw_text_path)
    if resolved_text is None or not resolved_text.is_file():
        logger.warning("assessment_service: text model artifact not configured or missing")
        return

    try:
        from .model import resolve_torch_device
        from salam_nlp.radar.service import get_shared_retriever

        shared_encoder = None
        shared_lock = None
        shared_encoder_name = "intfloat/multilingual-e5-small"
        device_str = str(resolve_torch_device(pref_device))
        shared = get_shared_retriever(shared_encoder_name, device_str)
        if shared is not None:
            shared_encoder, shared_lock = shared

        text_bundle = ArabicTextBundleModel(
            resolved_text,
            preferred_device=pref_device,
            shared_encoder=shared_encoder,
            infer_lock=shared_lock,
            shared_encoder_name=shared_encoder_name if shared_encoder is not None else None,
        )
        trimodal: TriModalTorchModel | None = None
        resolved_trimodal = _resolve_model_path(raw_trimodal_path)
        if resolved_trimodal is not None and resolved_trimodal.is_file():
            trimodal = TriModalTorchModel(resolved_trimodal, preferred_device=pref_device)
        elif resolved_trimodal is not None:
            logger.warning("assessment_service: optional trimodal checkpoint not found; continuing with text bundle")

        with _lock:
            _service = AssessmentModelService(text_bundle=text_bundle, trimodal_model=trimodal)
        logger.info(
            "assessment_service: ready (trimodal=%s, device=%s)",
            trimodal is not None,
            _service.device_name,
        )
    except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
        logger.error("assessment_service: failed to load — %s", type(exc).__name__)


def get_assessment_service() -> AssessmentModelService | None:
    """Return the loaded singleton, or None if unavailable."""
    return _service


def reset_assessment_service() -> None:
    """Reset the singleton state (used in unit tests)."""
    global _service, _load_attempted
    with _lock:
        _service = None
        _load_attempted = False
