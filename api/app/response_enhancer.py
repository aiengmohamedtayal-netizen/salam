"""
response_enhancer.py — AI response refinement layer for AMAL analysis outputs.

Uses the same SovereignEG LLM configuration (`AMAL_SOVEREIGN_API_KEY`) as the AMAL
assistant to transform raw calibrated ML/NLP/CV/Audio analysis results into clear,
empathetic, bilingual (Arabic & English), non-diagnostic explanations and tailored
guidance.

Strict invariants:
- Never overrides calibrated ML predictions, abstention decisions, or NLI verdicts.
- Never logs user input text, OCR text, claim text, or LLM responses.
- Always fails open to the deterministic baseline response if the LLM provider is
  unconfigured, unavailable, times out, or returns unparseable output.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Awaitable, Callable

logger = logging.getLogger("amal.ai_enhancer")

CompletionFn = Callable[..., Awaitable[tuple[str | None, Any]]]

_ANSWER_LABELS: dict[str, tuple[str, dict[str, str]]] = {
    "q_sleep": (
        "جودة النوم / Sleep quality",
        {
            "stable": "نوم منتظم ومريح غالباً (Generally regular restful sleep)",
            "fluctuating": "صعوبة متقطعة في النوم أو استيقاظ متكرر (Intermittent sleep difficulty)",
            "exhausted": "أرق مستمر أو استيقاظ بإجهاد (Persistent insomnia / waking fatigued)",
        },
    ),
    "q_energy": (
        "مستوى الطاقة اليومي / Daily energy",
        {
            "energetic": "طاقة جيدة لإنجاز المهام (Good daily energy)",
            "moderate": "إرهاق أحياناً مع القدرة على الاستمرار (Occasional fatigue, keeps going)",
            "low_energy": "ثقل وصعوبة بالغة في بدء المهام (Heavy fatigue, difficulty starting tasks)",
        },
    ),
    "q_social": (
        "التواصل الاجتماعي / Social connection",
        {
            "connected": "تواصل طبيعي ومريح (Comfortable social connection)",
            "selective": "تفضيل العزلة أحياناً لتجديد الطاقة (Prefers occasional solitude)",
            "withdrawn": "تجنب التواصل والشعور بالغربة (Withdrawn / feeling disconnected)",
        },
    ),
    "q_duration": (
        "المدة الزمنية / Duration",
        {
            "days": "منذ أيام قليلة (A few days)",
            "weeks": "منذ عدة أسابيع (Several weeks)",
            "months": "منذ عدة أشهر (Several months)",
            "long_time": "منذ فترة طويلة وممتدة (Extended period)",
            "uncertain": "غير متأكد (Not sure)",
            "prefer_not": "يفضل عدم الإجابة (Prefer not to say)",
        },
    ),
    "q_frequency": (
        "تكرار الشعور / Frequency",
        {
            "rare": "نادراً (Rarely)",
            "sometimes": "أحياناً (Occasionally)",
            "several_days": "عدة مرات أسبوعياً (Several times a week)",
            "most_days": "معظم أيام الأسبوع (Most days)",
            "daily": "يومياً بشكل شبه مستمر (Almost daily)",
            "uncertain": "غير متأكد (Not sure)",
        },
    ),
    "q_intensity": (
        "شدة التأثير / Intensity",
        {
            "mild": "تأثير بسيط (Mild impact)",
            "moderate": "تأثير متوسط (Moderate impact)",
            "noticeable": "تأثير ملحوظ يغير المزاج (Noticeable impact on mood)",
            "severe": "تأثير كبير وثقيل على التفكير (Significant heavy impact)",
            "hard_to_tell": "يصعب تحديده (Hard to tell)",
        },
    ),
    "q_daily_function": (
        "التأثير على المهام اليومية / Daily function impact",
        {
            "no_effect": "لا يؤثر تقريباً (Hardly affects productivity)",
            "sometimes": "يؤثر في أوقات الذروة فقط (Affects peak times only)",
            "some_tasks": "يجعل بعض المهام أكثر صعوبة (Makes some tasks harder)",
            "significant": "يؤثر بشكل واضح على الإنجاز اليومي (Noticeably impairs daily tasks)",
            "prefer_not": "يفضل عدم الإجابة (Prefer not to say)",
        },
    ),
    "q_concentration": (
        "التركيز والذهن / Concentration",
        {
            "normal": "مستقر وقريب من المعتاد (Stable)",
            "slightly_lower": "أقل قليلاً مع شرود عابر (Slightly lower)",
            "noticeable_lower": "أقل بشكل ملحوظ وصعوبة تركيز (Noticeably lower)",
            "fluctuating": "متذبذب جداً حسب ضغط اليوم (Fluctuating with daily stress)",
            "uncertain": "غير متأكد (Not sure)",
        },
    ),
    "q_sleep_depth": (
        "تجدد الطاقة بعد الراحة / Rest recovery",
        {
            "refreshed": "يستعيد نشاطه غالباً (Usually refreshed)",
            "partially": "جزئياً مع بقاء إرهاق ذهني (Partially, mental fatigue lingers)",
            "unrefreshed": "يستيقظ مثقلاً كأنه لم يرتح (Wakes unrested)",
            "irregular": "روتين الراحة غير منتظم إطلاقاً (Completely irregular rest)",
            "uncertain": "غير متأكد (Not sure)",
        },
    ),
    "q_social_deep": (
        "مشاركة المشاعر اجتماعياً / Sharing feelings",
        {
            "no_change": "يشارك بنفس الوتيرة (Usual pace)",
            "slight_pullback": "تراجع بسيط وتفضيل الوحدة (Slight retreat)",
            "withdrawn_more": "شعور بأن الآخرين قد لا يفهمون (Feels others may not understand)",
            "complete_isolate": "تجنب تام للنقاشات الاجتماعية (Complete social withdrawal)",
            "uncertain": "غير متأكد (Not sure)",
        },
    ),
    "q_emotional_variation": (
        "التقلبات خلال اليوم / Intraday mood variation",
        {
            "rare": "مستقر نسبياً خلال اليوم (Fairly steady)",
            "time_linked": "إرهاق أكبر في أوقات محددة (Linked to specific times of day)",
            "frequent_shifts": "تغيرات مفاجئة ومتكررة (Sudden frequent shifts)",
            "cant_tell": "لا يمكن تحديده بوضوح (Cannot tell clearly)",
        },
    ),
}

_COMMON_SYSTEM_RULES = (
    "You are AMAL (أمل), an empathetic, scientifically careful Arabic/English mental-health awareness AI assistant. "
    "Your job is to refine calibrated machine-learning analysis outputs into clear, warm, helpful, non-diagnostic explanations and practical guidance. "
    "CRITICAL RULES: "
    "1. NEVER diagnose a medical or psychiatric disorder (avoid words like 'diagnosed', 'disorder', 'disease', 'clinical depression', 'تشخيص', 'مرض نفسي', 'مصاب بـ'). "
    "2. NEVER override, contradict, or fabricate model labels, probabilities, confidence scores, or evidence verdicts. "
    "3. Write fluent, natural Arabic (aligned with Egyptian/MSA context when appropriate) and clear, natural English. "
    "4. Respond ONLY with a single valid JSON object matching the requested schema. No markdown fences or commentary outside JSON."
)


def _safe_str(value: Any, fallback: str = "") -> str:
    if isinstance(value, str):
        cleaned = value.strip()
        if cleaned:
            return cleaned
    return fallback


def _sanitize_recommendations(
    raw_items: Any,
    fallback_items: list[dict[str, str]] | None = None,
    *,
    max_items: int = 3,
) -> list[dict[str, str]]:
    cleaned: list[dict[str, str]] = []
    if isinstance(raw_items, list):
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            title_ar = _safe_str(item.get("titleAr"))
            title_en = _safe_str(item.get("titleEn"))
            text_ar = _safe_str(item.get("textAr"))
            text_en = _safe_str(item.get("textEn"))
            if title_ar and text_ar:
                cleaned.append(
                    {
                        "titleAr": title_ar,
                        "titleEn": title_en or title_ar,
                        "textAr": text_ar,
                        "textEn": text_en or text_ar,
                    }
                )
            if len(cleaned) >= max_items:
                break
    if cleaned:
        return cleaned
    return list(fallback_items or [])


def _format_assessment_answers(answers: dict[str, str] | None) -> dict[str, str]:
    if not answers:
        return {}
    formatted: dict[str, str] = {}
    for key, raw_val in answers.items():
        if key.endswith("_custom") or not raw_val:
            continue
        if key == "distress_level":
            formatted["مؤشر الإجهاد التقديري الأولي / Initial context distress estimate"] = f"{raw_val}%"
            continue
        entry = _ANSWER_LABELS.get(key)
        if not entry:
            formatted[key] = str(raw_val)
            continue
        label, options = entry
        if raw_val == "other":
            custom_val = _safe_str(answers.get(f"{key}_custom"))
            formatted[label] = custom_val or "أخرى (Other)"
        else:
            formatted[label] = options.get(str(raw_val), str(raw_val))
    return formatted


async def _request_ai_json(
    user_payload: dict[str, Any],
    request_id: str,
    *,
    kind: str,
    system_prompt: str = _COMMON_SYSTEM_RULES,
    completion_fn: CompletionFn | None = None,
    timeout: float = 25.0,
    temperature: float = 0.35,
) -> dict[str, Any] | None:
    """Invoke the SovereignEG completion helper and parse a JSON object, failing open on any error."""
    from app import main as main_mod

    if not main_mod.settings.sovereign_api_key:
        return None

    requester = completion_fn or main_mod._request_sovereign_completion
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
    ]

    try:
        raw_text, err = await requester(
            messages,
            request_id,
            timeout=timeout,
            temperature=temperature,
        )
        if err is not None or not raw_text:
            logger.info("ai_enhancer_skipped kind=%s reason=upstream request_id=%s", kind, request_id)
            return None
        parsed = main_mod._extract_json_object(raw_text)
        if not isinstance(parsed, dict):
            logger.info("ai_enhancer_skipped kind=%s reason=parse_error request_id=%s", kind, request_id)
            return None
        return parsed
    except Exception:
        logger.info("ai_enhancer_skipped kind=%s reason=exception request_id=%s", kind, request_id)
        return None


def _apply_bilingual_guidance(
    existing_guidance: dict[str, Any] | None,
    ai_json: dict[str, Any],
    language: str,
    *,
    allow_recommendations: bool = True,
) -> dict[str, Any]:
    base = dict(existing_guidance or {})
    fallback_ar = _safe_str(base.get("summaryAr") or base.get("summary"))
    fallback_en = _safe_str(base.get("summaryEn") or base.get("summary"))

    summary_ar = _safe_str(ai_json.get("summaryAr"), fallback_ar)
    summary_en = _safe_str(ai_json.get("summaryEn"), fallback_en)
    chosen = summary_en if language == "en" and summary_en else (summary_ar or summary_en)

    if allow_recommendations:
        recs = _sanitize_recommendations(
            ai_json.get("recommendations"),
            base.get("recommendations") or [],
            max_items=3,
        )
    else:
        recs = []

    return {
        "summary": chosen,
        "summaryAr": summary_ar or None,
        "summaryEn": summary_en or None,
        "recommendations": recs,
    }


async def enhance_text_assessment_response(
    result: dict[str, Any],
    *,
    text: str,
    answers: dict[str, str] | None,
    language: str,
    request_id: str,
    completion_fn: CompletionFn | None = None,
) -> dict[str, Any]:
    """Refine `/api/v1/analysis/text` guidance using SovereignEG while keeping ML indicators intact."""
    status = result.get("status")
    result.setdefault("ai_enhanced", False)
    if status not in ("ok", "abstained"):
        return result

    readable_answers = _format_assessment_answers(answers)
    if status == "abstained":
        payload = {
            "task": "refine_abstained_text_feedback",
            "user_reflection": text[:1500],
            "context_answers": readable_answers,
            "ml_status": "abstained",
            "instructions": (
                "The local Arabic NLP model abstained because fewer than 2 lexicon signals matched reliably. "
                "Acknowledge the user's words warmly in 2 short sentences without predicting or scoring distress, "
                "and gently suggest adding a few more details about how they feel or what has been weighing on them."
            ),
            "output_schema": {
                "summaryAr": "2 concise warm non-predictive sentences in Arabic",
                "summaryEn": "2 concise warm non-predictive sentences in English",
            },
        }
        ai_json = await _request_ai_json(payload, request_id, kind="text_abstained", completion_fn=completion_fn)
        if not ai_json:
            return result
        if not _safe_str(ai_json.get("summaryAr")) and not _safe_str(ai_json.get("summaryEn")):
            return result
        result["guidance"] = _apply_bilingual_guidance(
            result.get("guidance"), ai_json, language, allow_recommendations=False
        )
        result["ai_enhanced"] = True
        return result

    payload = {
        "task": "refine_text_assessment_output",
        "user_reflection": text[:2000],
        "context_answers": readable_answers,
        "ml_analysis": {
            "indicator_level": result.get("indicator_level"),
            "guided_level": result.get("guided_level"),
            "distress_probability": result.get("distress_probability"),
            "confidence_score": result.get("confidence_score"),
            "influenced_spans": result.get("influenced_spans") or [],
            "factors": [
                {
                    "nameAr": f.get("nameAr"),
                    "impactLevel": f.get("impactLevel"),
                    "percentageWeight": f.get("percentageWeight"),
                }
                for f in (result.get("factors") or [])
            ],
        },
        "instructions": (
            "Synthesize the user's reflection, questionnaire context, and calibrated ML results into: "
            "(1) summaryAr & summaryEn (2-3 empathetic, non-diagnostic sentences directly referencing the themes and influential words found, plus mentioning the non-diagnostic exploratory nature); "
            "(2) 3 practical, personalized self-care recommendations tailored to their exact situation (if indicator_level is elevated, include contacting a specialist or Egypt's free mental health helpline 16328 gently in one recommendation)."
        ),
        "output_schema": {
            "summaryAr": "2-3 empathetic non-diagnostic sentences in Arabic",
            "summaryEn": "2-3 empathetic non-diagnostic sentences in English",
            "recommendations": [
                {"titleAr": "...", "titleEn": "...", "textAr": "1-2 concise sentences", "textEn": "1-2 concise sentences"}
            ],
        },
    }

    ai_json = await _request_ai_json(payload, request_id, kind="text", completion_fn=completion_fn)
    if not ai_json:
        return result
    if not _safe_str(ai_json.get("summaryAr")) and not _safe_str(ai_json.get("summaryEn")):
        return result

    result["guidance"] = _apply_bilingual_guidance(
        result.get("guidance"), ai_json, language, allow_recommendations=True
    )
    result["ai_enhanced"] = True
    return result


async def enhance_multimodal_response(
    result: dict[str, Any],
    *,
    text: str,
    language: str,
    request_id: str,
    completion_fn: CompletionFn | None = None,
) -> dict[str, Any]:
    """Refine `/api/v1/analysis/multimodal` summary and recommendations using SovereignEG."""
    result.setdefault("ai_enhanced", False)
    if result.get("status") != "ok":
        return result

    payload = {
        "task": "refine_multimodal_output",
        "post_text": text[:1500],
        "ml_analysis": {
            "modality": result.get("modality"),
            "analyzedModalities": result.get("analyzedModalities"),
            "unprocessedModalities": result.get("unprocessedModalities"),
            "sentimentTone": result.get("sentimentTone"),
            "overallRiskLevel": result.get("overallRiskLevel"),
            "confidenceScore": result.get("confidenceScore"),
            "distressProbability": result.get("distressProbability"),
            "linguisticSignals": result.get("linguisticSignals") or [],
            "trimodalInfo": result.get("trimodalInfo"),
        },
        "instructions": (
            "Produce a concise, empathetic, non-diagnostic interpretation of the multimodal post analysis. "
            "Be honest about which modalities were actually evaluated vs unprocessed. "
            "Provide 2-3 practical supportive recommendations."
        ),
        "output_schema": {
            "summaryAr": "2-3 concise sentences in Arabic",
            "summaryEn": "2-3 concise sentences in English",
            "recommendations": [
                {"titleAr": "...", "titleEn": "...", "textAr": "1-2 concise sentences", "textEn": "1-2 concise sentences"}
            ],
        },
    }

    ai_json = await _request_ai_json(payload, request_id, kind="multimodal", completion_fn=completion_fn)
    if not ai_json:
        return result

    summary_ar = _safe_str(ai_json.get("summaryAr"))
    summary_en = _safe_str(ai_json.get("summaryEn"))
    if not summary_ar and not summary_en:
        return result

    fallback_summary = _safe_str(result.get("summary"))
    result["summaryAr"] = summary_ar or fallback_summary
    result["summaryEn"] = summary_en or fallback_summary
    result["summary"] = (
        result["summaryEn"] if language == "en" else result["summaryAr"]
    )
    recs = _sanitize_recommendations(ai_json.get("recommendations"), [], max_items=3)
    if recs:
        result["recommendations"] = recs
    result["ai_enhanced"] = True
    return result


async def enhance_image_response(
    result: dict[str, Any],
    *,
    language: str,
    request_id: str,
    completion_fn: CompletionFn | None = None,
) -> dict[str, Any]:
    """Refine `/api/v1/analysis/image` output with AI synthesis of facial cues + OCR + NLP."""
    result.setdefault("ai_enhanced", False)
    if result.get("status") != "ok":
        return result

    facial = result.get("facial_analysis") or {}
    ocr = result.get("ocr_analysis") or {}
    text_analysis = result.get("text_analysis") or None

    faces_summary = [
        {
            "expression": f.get("expression"),
            "confidence": f.get("confidence"),
            "detection_confidence": f.get("detection_confidence"),
        }
        for f in (facial.get("faces") or [])
    ]

    payload = {
        "task": "refine_image_analysis_output",
        "facial_analysis": {
            "status": facial.get("status"),
            "face_count": facial.get("face_count", 0),
            "faces": faces_summary,
        },
        "ocr_analysis": {
            "status": ocr.get("status"),
            "has_text": ocr.get("has_text", False),
            "extracted_text": _safe_str(ocr.get("extracted_text"))[:1200],
            "line_count": ocr.get("line_count", 0),
        },
        "ocr_nlp_analysis": (
            {
                "status": text_analysis.get("status"),
                "indicator_level": text_analysis.get("indicator_level"),
                "distress_probability": text_analysis.get("distress_probability"),
                "influenced_spans": text_analysis.get("influenced_spans") or [],
            }
            if isinstance(text_analysis, dict)
            else None
        ),
        "instructions": (
            "Summarize what the visual expression model and OCR text pipeline observed. "
            "STRICT BOUNDARY: State clearly that facial expressions are descriptive visual cues only and do NOT indicate psychological distress or clinical diagnosis; keep facial cues separate from any OCR text indicators. "
            "Provide 2-3 practical, non-diagnostic awareness tips relevant to the extracted text or visual context."
        ),
        "output_schema": {
            "summaryAr": "2-3 clear non-diagnostic sentences in Arabic",
            "summaryEn": "2-3 clear non-diagnostic sentences in English",
            "recommendations": [
                {"titleAr": "...", "titleEn": "...", "textAr": "1-2 concise sentences", "textEn": "1-2 concise sentences"}
            ],
        },
    }

    ai_json = await _request_ai_json(payload, request_id, kind="image", completion_fn=completion_fn)
    if not ai_json:
        return result
    if not _safe_str(ai_json.get("summaryAr")) and not _safe_str(ai_json.get("summaryEn")):
        return result

    result["guidance"] = _apply_bilingual_guidance(None, ai_json, language, allow_recommendations=True)
    result["ai_enhanced"] = True
    return result


async def enhance_voice_response(
    result: dict[str, Any],
    *,
    language: str,
    request_id: str,
    completion_fn: CompletionFn | None = None,
) -> dict[str, Any]:
    """Refine `/api/v1/analysis/voice` output into plain-language bilingual insight & guidance."""
    result.setdefault("ai_enhanced", False)
    status = result.get("status")
    if status not in ("ok", "uncertain"):
        return result

    payload = {
        "task": "refine_voice_analysis_output",
        "voice_analysis": {
            "status": status,
            "predicted_label": result.get("label"),
            "confidence": result.get("confidence"),
            "margin": result.get("margin"),
            "probabilities": result.get("probabilities"),
            "duration_sec": (result.get("input_info") or {}).get("duration_sec"),
            "quality_warnings": (result.get("quality") or {}).get("warnings") or [],
            "acoustic_features": result.get("features") or {},
        },
        "instructions": (
            "Explain the Whisper Small vocal tone indicator and acoustic descriptors in clear, supportive, non-technical Arabic and English. "
            "CRITICAL CONSTRAINTS: "
            "(1) This prototype only has 3 classes (calm, happy, anger_fear) trained on HuBERT pseudo-labels; NEVER claim a 'sad' class or medical diagnosis. "
            "(2) If status is 'uncertain', clearly explain that confidence/margin is low so the user should not rely on a single label. "
            "(3) If quality_warnings are present (e.g., very_low_amplitude, clipping, possible_constant_noise_or_no_pauses), include a practical recording-quality tip. "
            "Provide 2-3 concise, practical recommendations."
        ),
        "output_schema": {
            "summaryAr": "2-3 supportive non-diagnostic sentences in Arabic",
            "summaryEn": "2-3 supportive non-diagnostic sentences in English",
            "recommendations": [
                {"titleAr": "...", "titleEn": "...", "textAr": "1-2 concise sentences", "textEn": "1-2 concise sentences"}
            ],
        },
    }

    ai_json = await _request_ai_json(payload, request_id, kind="voice", completion_fn=completion_fn)
    if not ai_json:
        return result
    if not _safe_str(ai_json.get("summaryAr")) and not _safe_str(ai_json.get("summaryEn")):
        return result

    result["guidance"] = _apply_bilingual_guidance(None, ai_json, language, allow_recommendations=True)
    result["ai_enhanced"] = True
    return result


async def synthesize_multimodal_outputs(
    *,
    modality: str,
    language: str,
    text: str,
    text_result: dict[str, Any] | None,
    image_result: dict[str, Any] | None,
    voice_result: dict[str, Any] | None,
    request_id: str,
    completion_fn: CompletionFn | None = None,
) -> dict[str, Any]:
    """Synthesize combined signals across text, image, and voice results on `/multimodal`."""
    fallback_ar = (
        "تم تجميع نتائج الوسائط المتوفرة بشكل مستقل مع الحفاظ على الحدود العلمية لكل مسار تحليلي."
    )
    fallback_en = (
        "Available modality signals were gathered independently while preserving each pipeline's scientific boundaries."
    )

    compact_image = None
    if isinstance(image_result, dict):
        facial = image_result.get("facial_analysis") or {}
        ocr = image_result.get("ocr_analysis") or {}
        compact_image = {
            "status": image_result.get("status"),
            "face_count": facial.get("face_count", 0),
            "faces": [
                {"expression": f.get("expression"), "confidence": f.get("confidence")}
                for f in (facial.get("faces") or [])
            ],
            "ocr_has_text": ocr.get("has_text", False),
            "ocr_text": _safe_str(ocr.get("extracted_text"))[:800],
            "ocr_text_analysis": image_result.get("text_analysis"),
        }

    compact_voice = None
    if isinstance(voice_result, dict):
        compact_voice = {
            "status": voice_result.get("status"),
            "label": voice_result.get("label"),
            "confidence": voice_result.get("confidence"),
            "probabilities": voice_result.get("probabilities"),
            "quality_warnings": (voice_result.get("quality") or {}).get("warnings") or [],
        }

    payload = {
        "task": "synthesize_multimodal_outputs",
        "modality": modality,
        "post_text": text[:1200] if text else "",
        "text_model_result": text_result,
        "image_model_result": compact_image,
        "voice_model_result": compact_voice,
        "instructions": (
            "Synthesize the observations across all submitted modalities (text, image/OCR, voice) into one unified, compassionate, non-diagnostic report. "
            "Highlight consistency or contrast across signals carefully without claiming facial expressions or voice pseudo-labels are a diagnosis. "
            "Provide 3 actionable self-care or reflection recommendations."
        ),
        "output_schema": {
            "summaryAr": "2-3 cohesive synthesis sentences in Arabic",
            "summaryEn": "2-3 cohesive synthesis sentences in English",
            "crossModalNoteAr": "1 concise sentence in Arabic comparing the modalities observed",
            "crossModalNoteEn": "1 concise sentence in English comparing the modalities observed",
            "recommendations": [
                {"titleAr": "...", "titleEn": "...", "textAr": "1-2 concise sentences", "textEn": "1-2 concise sentences"}
            ],
        },
    }

    ai_json = await _request_ai_json(payload, request_id, kind="multimodal_synthesize", completion_fn=completion_fn)
    if not ai_json:
        return {
            "ai_enhanced": False,
            "summary": fallback_en if language == "en" else fallback_ar,
            "summaryAr": fallback_ar,
            "summaryEn": fallback_en,
            "crossModalNoteAr": None,
            "crossModalNoteEn": None,
            "recommendations": [],
        }

    summary_ar = _safe_str(ai_json.get("summaryAr"), fallback_ar)
    summary_en = _safe_str(ai_json.get("summaryEn"), fallback_en)
    cross_ar = _safe_str(ai_json.get("crossModalNoteAr")) or None
    cross_en = _safe_str(ai_json.get("crossModalNoteEn")) or None
    recs = _sanitize_recommendations(ai_json.get("recommendations"), [], max_items=3)

    return {
        "ai_enhanced": True,
        "summary": summary_en if language == "en" else summary_ar,
        "summaryAr": summary_ar,
        "summaryEn": summary_en,
        "crossModalNoteAr": cross_ar,
        "crossModalNoteEn": cross_en,
        "recommendations": recs,
    }


async def enhance_radar_claim_response(
    result: dict[str, Any],
    *,
    claim_text: str,
    evidence_context: list[dict[str, Any]],
    language: str,
    request_id: str,
    completion_fn: CompletionFn | None = None,
) -> dict[str, Any]:
    """Refine `/api/v1/analysis/claims` explanation grounded strictly in retrieved KB evidence & NLI verdict."""
    result.setdefault("ai_enhanced", False)
    result.setdefault("verificationTips", [])
    result.setdefault("verificationTipsEn", [])

    payload = {
        "task": "refine_radar_claim_explanation",
        "claim_text": claim_text[:1500],
        "nli_verdict": {
            "api_status": result.get("api_status"),
            "status": result.get("status"),
            "confidence": result.get("confidence"),
            "indicators": result.get("indicators") or [],
        },
        "retrieved_evidence": [
            {
                "id": item.get("id"),
                "source": item.get("source"),
                "evidence_text": item.get("text"),
                "retrieval_similarity": item.get("sim"),
                "nli_entailment": item.get("entail"),
                "nli_contradiction": item.get("contra"),
            }
            for item in (evidence_context or [])[:3]
        ],
        "instructions": (
            "Write a clear, neutral, evidence-grounded explanation in Arabic and English that strictly respects the NLI verdict and does NOT invent facts or sources outside `retrieved_evidence`. "
            "- If status is 'potentially_misleading': clearly explain which claim point conflicts with the retrieved evidence and state the accurate scientific fact from the evidence. "
            "- If status is 'verified': explain how the claim aligns with the retrieved evidence and cite the source name. "
            "- If api_status is 'abstained' ('needs_verification' or 'circulating'): honestly state that the local knowledge base lacked strong matching evidence to confirm or refute this specific phrasing, mention any linguistic risk indicators if present, and never guess true/false. "
            "Also provide 2-3 concise practical verification tips (verificationTips & verificationTipsEn) for checking this type of claim."
        ),
        "output_schema": {
            "explanation": "2-4 clear sentences in Arabic",
            "explanationEn": "2-4 clear sentences in English",
            "verificationTips": ["2-3 short verification steps in Arabic"],
            "verificationTipsEn": ["2-3 short verification steps in English"],
        },
    }

    ai_json = await _request_ai_json(
        payload, request_id, kind="radar_claims", completion_fn=completion_fn, temperature=0.25
    )
    if not ai_json:
        return result

    exp_ar = _safe_str(ai_json.get("explanation"))
    exp_en = _safe_str(ai_json.get("explanationEn"))
    if not exp_ar and not exp_en:
        return result

    if exp_ar:
        result["explanation"] = exp_ar
    if exp_en:
        result["explanationEn"] = exp_en

    tips_ar = [
        str(item).strip()
        for item in (ai_json.get("verificationTips") or [])
        if isinstance(item, str) and item.strip()
    ][:3]
    tips_en = [
        str(item).strip()
        for item in (ai_json.get("verificationTipsEn") or [])
        if isinstance(item, str) and item.strip()
    ][:3]
    result["verificationTips"] = tips_ar
    result["verificationTipsEn"] = tips_en
    result["ai_enhanced"] = True
    return result
