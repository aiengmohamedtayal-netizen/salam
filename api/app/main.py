from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlencode, urlsplit
from uuid import uuid4

import httpx
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.middleware.gzip import GZipMiddleware
from pydantic import BaseModel, ConfigDict, Field, field_validator
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address


from app.config import settings
from app.response_enhancer import (
    enhance_image_response,
    enhance_multimodal_response,
    enhance_radar_claim_response,
    enhance_text_assessment_response,
    enhance_video_response,
    enhance_voice_response,
    synthesize_multimodal_outputs,
)

from app.auth import (  # noqa: E402
    AssessmentRecordPayload,
    ForgotPasswordPayload,
    LoginPayload,
    RegisterPayload,
    ResetPasswordPayload,
    SendOtpPayload,
    VerifyOtpPayload,
    cleanup_expired_auth_tokens,
    cleanup_oauth_states,
    current_user,
    delete_assessments,
    delete_image_analyses,
    delete_other_user_sessions,
    delete_user_account,
    delete_user_sessions,
    delete_video_analyses,
    delete_voice_analyses,
    get_platform_overview_stats,
    initialize_database,
    list_assessments,
    list_image_analyses,
    list_video_analyses,
    list_voice_analyses,
    login,
    login_or_create_google_user,
    optional_csrf,
    optional_user,
    pop_oauth_state,
    register,
    request_password_reset,
    require_csrf,
    reset_password_with_token,
    save_assessment,
    save_image_analysis,
    save_oauth_state,
    save_video_analysis,
    save_voice_analysis,
    send_registration_otp,
    update_user_profile,
    update_user_password,
    verify_otp_code,
    verify_reset_token,
)
from starlette.concurrency import run_in_threadpool

logging.basicConfig(level=logging.INFO, format="%(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("huggingface_hub").setLevel(logging.WARNING)
logger = logging.getLogger("amal.api")
limiter = Limiter(key_func=get_remote_address, storage_uri="memory://")


class AnalysisRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    text: str = Field(min_length=1, max_length=10000)
    language: str = Field(default="ar", pattern="^(ar|en)$")
    answers: dict[str, str] = Field(default_factory=dict, max_length=25)

    @field_validator("text")
    @classmethod
    def require_non_whitespace(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Input is required")
        return value.strip()


class AssistantRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    message: str = Field(min_length=1, max_length=4000)
    language: str = Field(default="ar", pattern="^(ar|en)$")
    history: list["ChatTurn"] = Field(default_factory=list, max_length=6)


class ChatTurn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    role: Literal["user", "assistant"]
    text: str = Field(min_length=1, max_length=4000)


class TipsGenerateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    count: int = Field(default=2, ge=1, le=5)


class MultimodalRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    text: str = Field(default="", max_length=2500)
    modality: str = Field(
        pattern="^(textOnly|imageOnly|multimodal|triModal|textVoice|imageVoice|voiceOnly|videoOnly|textVideo|imageVideo|voiceVideo|quadModal|videoMultimodal)$"
    )
    language: str = Field(default="ar", pattern="^(ar|en)$")
    visual_features: list[list[float]] | None = Field(default=None, max_length=512)
    acoustic_features: list[list[float]] | None = Field(default=None, max_length=512)


class AnalysisFactor(BaseModel):
    id: str
    nameAr: str
    nameEn: str
    descriptionAr: str
    descriptionEn: str
    impact: str
    impactLevel: Literal["low", "medium", "high"]
    percentageWeight: int


class RecommendationItem(BaseModel):
    titleAr: str
    titleEn: str
    textAr: str
    textEn: str


class AnalysisGuidance(BaseModel):
    summary: str
    summaryAr: str | None = None
    summaryEn: str | None = None
    recommendations: list[RecommendationItem] = Field(default_factory=list)


class ModelInfo(BaseModel):
    name: str
    device: str
    matched_tokens: int | None = None
    trimodal_loaded: bool = False
    trimodal_text_head_prob: float | None = None
    trimodal_fusion_prob: float | None = None


class AnalysisResponse(BaseModel):
    schema_version: str = "1.0"
    request_id: str
    status: Literal["ok", "abstained", "out_of_scope", "insufficient_input"]
    disclaimer_key: str = "analysis.non_diagnostic"
    indicator_level: Literal["minimal", "low", "moderate", "elevated"] | None = None
    guided_level: Literal["low", "attention", "elevated", "out_of_scope", "insufficient", "abstained"] | None = None
    confidence_score: float | None = None
    distress_probability: float | None = None
    influenced_spans: list[str] = Field(default_factory=list)
    factors: list[AnalysisFactor] = Field(default_factory=list)
    guidance: AnalysisGuidance | None = None
    model_info: ModelInfo | None = None
    ai_enhanced: bool = False


class MultimodalSynthesizeRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    modality: str = Field(
        pattern="^(textOnly|imageOnly|multimodal|triModal|textVoice|imageVoice|voiceOnly|videoOnly|textVideo|imageVideo|voiceVideo|quadModal|videoMultimodal)$"
    )
    language: str = Field(default="ar", pattern="^(ar|en)$")
    text: str = Field(default="", max_length=2500)
    text_result: dict[str, Any] | None = None
    image_result: dict[str, Any] | None = None
    voice_result: dict[str, Any] | None = None
    video_result: dict[str, Any] | None = None


class MultimodalSynthesizeResponse(BaseModel):
    schema_version: str = "1.0"
    request_id: str
    ai_enhanced: bool = False
    summary: str
    summaryAr: str
    summaryEn: str
    crossModalNoteAr: str | None = None
    crossModalNoteEn: str | None = None
    recommendations: list[RecommendationItem] = Field(default_factory=list)


class VoiceInputInfo(BaseModel):
    orig_sr: int
    channels: int
    duration_sec: float


class VoiceQualityReport(BaseModel):
    duration_sec: float
    rms_db: float
    peak: float
    clip_ratio: float
    dyn_range_db: float
    silence_ratio: float
    warnings: list[str] = Field(default_factory=list)


class VoiceDisclaimer(BaseModel):
    research_prototype: bool = True
    label_source: str = "HuBERT pseudo-labels"
    note: str
    framing: str


class VoiceModelInfo(BaseModel):
    model_version: str
    backbone: str
    device: str
    classes: list[str] = Field(default_factory=list)


class VoiceAnalysisResponse(BaseModel):
    schema_version: str = "1.0"
    request_id: str
    status: Literal["ok", "uncertain", "silent", "too_short", "out_of_scope", "abstained", "invalid"]
    label: str | None = None
    confidence: float | None = None
    margin: float | None = None
    probabilities: dict[str, float] | None = None
    input_info: VoiceInputInfo | None = None
    quality: VoiceQualityReport | None = None
    features: dict[str, float | None] | None = None
    speech_detection: dict[str, Any] | None = None
    message: str = ""
    disclaimer: VoiceDisclaimer
    model_info: VoiceModelInfo
    guidance: AnalysisGuidance | None = None
    ai_enhanced: bool = False


class ImageAnalysisResponse(BaseModel):
    schema_version: str = "1.0"
    request_id: str
    status: Literal["ok", "no_signal"]
    image_info: dict[str, Any]
    facial_analysis: dict[str, Any]
    ocr_analysis: dict[str, Any]
    text_analysis: dict[str, Any] | None = None
    disclaimer: dict[str, Any]
    processing_ms: int
    guidance: AnalysisGuidance | None = None
    ai_enhanced: bool = False


class VideoAnalysisResponse(BaseModel):
    schema_version: str = "1.0"
    request_id: str
    status: Literal["ok", "no_signal"]
    video_info: dict[str, Any]
    visual_analysis: dict[str, Any]
    ocr_analysis: dict[str, Any]
    text_analysis: dict[str, Any] | None = None
    audio_analysis: dict[str, Any] | None = None
    disclaimer: dict[str, Any]
    processing_ms: int
    guidance: AnalysisGuidance | None = None
    ai_enhanced: bool = False


class VideoAffectProbabilities(BaseModel):
    """Six facial-expression probabilities from the non-commercial research video affect model."""

    angry: float
    disgust: float
    fear: float
    happy: float
    neutral: float
    sad: float


class VideoAffectModelInfo(BaseModel):
    name: str
    version: str
    backbone: str
    device: str
    num_frames: int
    labels: list[str]
    classes: list[str]
    checkpoint_epoch: int | None = None
    corpus: str
    test_accuracy: float | None = None
    test_macro_f1: float | None = None
    research_prototype: bool = True
    non_commercial: bool = True
    measures_facial_expression_only: bool = True
    not_depression_detector: bool = True


class VideoAffectDisclaimer(BaseModel):
    """Mandatory non-commercial research & non-depression notice."""

    research_prototype: bool = True
    non_commercial: bool = True
    non_diagnostic: bool = True
    measures_facial_expression_only: bool = True
    not_depression_detector: bool = True
    note: str
    note_ar: str
    note_en: str


class VideoAffectResponse(BaseModel):
    """
    Response for `POST /api/v1/analysis/video/affect`.
    Research prototype, non-commercial use only: returns probabilities for 6 visible
    facial expressions (angry, disgust, fear, happy, neutral, sad) — NOT depression.
    """

    schema_version: str = "1.0"
    request_id: str
    status: Literal["ok", "no_faces"]
    top: str | None = None
    top_probability: float | None = None
    probabilities: VideoAffectProbabilities | None = None
    angry: float | None = None
    disgust: float | None = None
    fear: float | None = None
    happy: float | None = None
    neutral: float | None = None
    sad: float | None = None
    sampled_frames: int
    frames_with_faces: int
    video_info: dict[str, Any]
    model_info: VideoAffectModelInfo
    disclaimer: VideoAffectDisclaimer
    processing_ms: int


class SystemOverviewResponse(BaseModel):
    """Live runtime status, SQLite aggregate counts/latencies, and real checked-in model benchmarks."""

    schema_version: str = "1.0"
    request_id: str
    live_data: bool = True
    runtime: dict[str, Any]
    usage: dict[str, Any]
    benchmarks: dict[str, Any]


class ProfilePayload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    avatar: str | None = Field(default=None, max_length=2_000_000)

    @field_validator("avatar")
    @classmethod
    def validate_avatar(cls, value: str | None) -> str | None:
        if not value:
            return None
        if re.fullmatch(r"/avatars/notion-avatar-(?:0[1-9]|10)\.(?:png|webp)", value):
            return value
        if re.fullmatch(r"data:image/(?:png|jpeg|webp);base64,[A-Za-z0-9+/=]+", value):
            return value
        raise ValueError("Avatar must be a supported image")


class PasswordChangePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


def _safe_return_path(path: str | None) -> str:
    if not path or "\\" in path or path.startswith("//"):
        return "/ar/assessment"
    if path.startswith(("/ar/", "/en/")) or path in ("/ar", "/en"):
        return path
    return "/ar/assessment"


def _safe_auth_path(path: str | None, next_path: str) -> str:
    if path in ("/ar/login", "/ar/register", "/en/login", "/en/register"):
        return path
    return "/en/login" if next_path.startswith("/en") else "/ar/login"


def _safe_display_filename(raw_name: str | None) -> str | None:
    """Strip directory traversal segments and control chars before storing upload filenames in SQLite."""
    if not raw_name:
        return None
    cleaned = re.sub(r"[\x00-\x1f\x7f]", "", raw_name.replace("\\", "/"))
    base = Path(cleaned).name.strip()
    if not base or base in (".", ".."):
        return None
    return base[:255]


def error_response(status_code: int, code: str, message: str, request_id: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message, "request_id": request_id}},
    )


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_database()
    cleanup_expired_auth_tokens()
    # Initialize Radar & Assessment NLP engines in threads so startup doesn't block the event loop.
    # If weights fail to load the services stay None and endpoints return 503.
    from salam_nlp.assessment.service import initialize_assessment_models
    from salam_nlp.image.service import initialize_image_models
    from salam_nlp.radar.service import initialize_radar
    from salam_nlp.video.affect_service import initialize_video_affect_model
    from salam_nlp.video.service import initialize_video_service
    from salam_nlp.voice.service import initialize_voice_model

    loop = asyncio.get_running_loop()
    # Initialize Torch/Transformers services sequentially off the event loop so
    # Hugging Face `from_pretrained()` does not race on global `torch.set_default_dtype`.
    for initializer in (
        initialize_radar,
        initialize_assessment_models,
        initialize_voice_model,
        initialize_image_models,
        initialize_video_affect_model,
        initialize_video_service,
    ):
        await loop.run_in_executor(None, initializer)
    yield


app = FastAPI(title="AMAL API", version="1.0.0", lifespan=lifespan)
app.state.limiter = limiter
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-Request-ID", "X-CSRF-Token"],
)
app.add_middleware(GZipMiddleware, minimum_size=500)


@app.middleware("http")
async def content_free_request_logging(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or str(uuid4())
    request.state.request_id = request_id
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        logger.error("request_failed request_id=%s route=%s", request_id, request.url.path)
        response = error_response(500, "INTERNAL_ERROR", "Request could not be completed.", request_id)
    response.headers["X-Request-ID"] = request_id
    response.headers["Cache-Control"] = "no-store"
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(self), microphone=(self), geolocation=()")
    if request.url.path not in ("/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"):
        response.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
    logger.info(
        "request_complete request_id=%s route=%s status=%s duration_ms=%d",
        request_id,
        request.url.path,
        response.status_code,
        round((time.perf_counter() - started) * 1000),
    )
    return response


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, _: RequestValidationError):
    return error_response(422, "INVALID_REQUEST", "Request validation failed.", request.state.request_id)


@app.exception_handler(RateLimitExceeded)
async def rate_limit_error_handler(request: Request, _: RateLimitExceeded):
    return error_response(429, "RATE_LIMITED", "Request limit exceeded. Please retry later.", request.state.request_id)


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, _: Exception):
    return error_response(500, "INTERNAL_ERROR", "Request could not be completed.", request.state.request_id)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/ready")
async def ready():
    from salam_nlp.assessment.service import get_assessment_service
    from salam_nlp.image.service import get_image_service
    from salam_nlp.video.affect_service import get_video_affect_service
    from salam_nlp.video.service import get_video_service
    from salam_nlp.voice.service import get_voice_service

    service = get_assessment_service()
    voice_service = get_voice_service()
    image_service = get_image_service()
    video_affect_service = get_video_affect_service()
    video_service = get_video_service()
    if service is None:
        return JSONResponse(status_code=503, content={"status": "not_ready", "reason": "MODEL_ARTIFACT_UNAVAILABLE"})
    return {
        "status": "ready",
        "models": {
            "text_assessment": True,
            "trimodal": service.has_trimodal,
            "voice_emotion": voice_service is not None,
            "image_analysis": image_service is not None,
            "video_affect": video_affect_service is not None,
            "video_analysis": video_service is not None,
        },
        "device": service.device_name,
    }


def _read_checked_in_benchmarks(
    assessment_service: Any,
    video_affect_service: Any,
    image_service: Any = None,
) -> dict[str, Any]:
    """Read real evaluated metrics and artifact specs directly from disk / loaded models."""
    from pathlib import Path

    api_dir = Path(__file__).resolve().parents[1]
    repo_dir = api_dir.parent

    # 1. Text assessment specs from loaded bundle (TF-IDF + TruncatedSVD + Calibrated LinearSVC)
    text_bundle = getattr(assessment_service, "_text_bundle", None)
    vec = getattr(text_bundle, "vectorizer", None)
    svd = getattr(text_bundle, "svd", None)
    clf = getattr(text_bundle, "classifier", None) or getattr(text_bundle, "model", None)
    vocab = getattr(vec, "vocabulary_", None)
    text_vocab_terms = len(vocab) if vocab is not None else None
    svd_components = int(getattr(svd, "n_components", 0) or 0) or None
    explained_var = getattr(svd, "explained_variance_ratio_", None)
    svd_variance = round(float(explained_var.sum()), 4) if explained_var is not None else None
    cv_folds = len(getattr(clf, "calibrated_classifiers_", []) or []) or None
    ngram_range = list(getattr(vec, "ngram_range", (1, 2))) if vec is not None else None

    text_eval_acc: float | None = None
    text_eval_f1: float | None = None
    text_eval_n: int | None = None
    for candidate_eval in (
        repo_dir / "colab_outputs-20261202T132502Z-1-001" / "colab_outputs" / "eval.json",
        repo_dir / "aml-model-assets" / "arabic_text_eval" / "eval.json",
    ):
        if candidate_eval.is_file():
            try:
                tev = json.loads(candidate_eval.read_text(encoding="utf-8"))
                combined = tev.get("combined") or {}
                if isinstance(combined.get("accuracy"), (int, float)):
                    text_eval_acc = float(combined["accuracy"])
                    if isinstance(combined.get("macro_f1"), (int, float)):
                        text_eval_f1 = float(combined["macro_f1"])
                    if isinstance(combined.get("n"), int):
                        text_eval_n = int(combined["n"])
                    break
            except (OSError, ValueError):
                pass

    text_bench: dict[str, Any] | None = None
    if assessment_service is not None:
        text_bench = {
            "name": getattr(text_bundle, "model_name", "arabic-text-svc-calibrated"),
            "embedding_model": getattr(text_bundle, "semantic_model_name", None),
            "loaded": True,
            "vocab_terms": text_vocab_terms,
            "ngram_range": ngram_range,
            "svd_components": svd_components,
            "svd_explained_variance": svd_variance,
            "cv_folds": cv_folds,
            "trimodal_loaded": bool(getattr(assessment_service, "has_trimodal", False)),
            "device": getattr(assessment_service, "device_name", "cpu"),
            "accuracy": text_eval_acc,
            "macro_f1": text_eval_f1,
            "test_samples": text_eval_n,
            "eval_report_available": text_eval_acc is not None,
        }

    # 2. Image analysis specs & official FER2013 card metrics (YuNet + ViT FER2013 + EasyOCR)
    img_info = getattr(image_service, "model_info", {}) if image_service is not None else {}
    fer_info = img_info.get("facial_expression") or {}
    det_info = img_info.get("face_detector") or {}
    ocr_info = img_info.get("ocr") or {}
    vit_cache_dir = api_dir / ".cache" / "image_models" / "vit-face-expression"
    vit_readme = vit_cache_dir / "README.md"
    vit_test_acc: float | None = None
    vit_val_acc: float | None = None
    if vit_readme.is_file():
        try:
            readme_txt = vit_readme.read_text(encoding="utf-8")
            m_test = re.search(r"Test set accuracy:\*\*\s*([0-9]+(?:\.[0-9]+)?)", readme_txt)
            m_val = re.search(r"Validation set accuracy:\*\*\s*([0-9]+(?:\.[0-9]+)?)", readme_txt)
            if m_test:
                vit_test_acc = float(m_test.group(1))
            if m_val:
                vit_val_acc = float(m_val.group(1))
        except (OSError, ValueError):
            pass

    image_bench: dict[str, Any] | None = None
    if image_service is not None:
        image_bench = {
            "name": fer_info.get("name") or "trpakov/vit-face-expression",
            "detector": det_info.get("name") or "opencv/face_detection_yunet",
            "ocr_languages": list(ocr_info.get("languages") or ["ar", "en"]),
            "classes": len(fer_info.get("classes") or []),
            "class_names": list(fer_info.get("classes") or []),
            "device": fer_info.get("device") or "cpu",
            "dataset": "FER2013",
            "accuracy": vit_test_acc,
            "val_accuracy": vit_val_acc,
            "eval_report_available": vit_test_acc is not None,
        }
    else:
        vit_cfg_path = vit_cache_dir / "config.json"
        if vit_cfg_path.is_file():
            try:
                vit_cfg = json.loads(vit_cfg_path.read_text(encoding="utf-8"))
                id2label = vit_cfg.get("id2label") or {}
                class_names = [str(id2label[k]) for k in sorted(id2label.keys(), key=lambda x: int(x))]
                image_bench = {
                    "name": "trpakov/vit-face-expression",
                    "detector": "opencv/face_detection_yunet",
                    "ocr_languages": ["ar", "en"],
                    "classes": len(class_names),
                    "class_names": class_names,
                    "device": "cpu",
                    "dataset": "FER2013",
                    "accuracy": vit_test_acc,
                    "val_accuracy": vit_val_acc,
                    "eval_report_available": vit_test_acc is not None,
                }
            except (OSError, ValueError):
                pass

    # 3. Radar verified evidence KB item count
    radar_kb_path = api_dir / "salam_nlp" / "radar" / "artifacts" / "evidence_kb.json"
    radar_evidence_items: int | None = None
    if radar_kb_path.is_file():
        try:
            kb_data = json.loads(radar_kb_path.read_text(encoding="utf-8"))
            if isinstance(kb_data, list):
                radar_evidence_items = len(kb_data)
        except (OSError, ValueError):
            pass

    # 4. Video facial-affect held-out eval metrics (amal-video-affect/eval.json)
    video_affect_bench: dict[str, Any] | None = None
    affect_eval_path = repo_dir / "aml-model-assets" / "amal-video-affect" / "eval.json"
    if affect_eval_path.is_file():
        try:
            ev = json.loads(affect_eval_path.read_text(encoding="utf-8"))
            combined = ev.get("combined") or {}
            video_affect_bench = {
                "name": "amal-video-affect v0.1",
                "accuracy": combined.get("accuracy"),
                "macro_f1": combined.get("macro_f1"),
                "test_clips": combined.get("n"),
                "classes": len(combined.get("labels") or []),
                "corpus": "RAVDESS (held-out actors 03, 04, 12, 15)",
                "device": getattr(video_affect_service, "device", "cpu") if video_affect_service is not None else "cpu",
                "research_non_commercial": True,
                "measures_facial_expression_only": True,
                "not_depression_detector": True,
            }
        except (OSError, ValueError):
            pass

    # 5. Voice emotion evaluation report (model_voice_export/evaluation_report.json)
    voice_bench: dict[str, Any] | None = None
    voice_report_path = (
        repo_dir / "aml-model-assets" / "model_voice_export" / "model_voice_export" / "evaluation_report.json"
    )
    if voice_report_path.is_file():
        try:
            vr = json.loads(voice_report_path.read_text(encoding="utf-8"))
            final_test = vr.get("final_test") or {}
            voice_bench = {
                "name": vr.get("model_version") or "model-voice-v1",
                "accuracy": final_test.get("accuracy"),
                "macro_f1": final_test.get("macro_f1"),
                "clean_rows": vr.get("clean_rows"),
                "dataset_rows": vr.get("dataset_rows"),
                "classes": len(vr.get("class_counts") or {}),
                "label_source": vr.get("label_source") or "HuBERT pseudo-labels",
                "research_prototype": True,
            }
        except (OSError, ValueError):
            pass

    return {
        "text_vocab_terms": text_vocab_terms,
        "radar_evidence_items": radar_evidence_items,
        "text_assessment": text_bench,
        "image_analysis": image_bench,
        "video_affect": video_affect_bench,
        "voice_emotion": voice_bench,
    }


@app.get("/api/v1/system/overview", response_model=SystemOverviewResponse)
async def system_overview(request: Request):
    """Return live runtime model status, anonymous SQLite counts/latencies, and real evaluated model benchmarks."""
    from salam_nlp.assessment.service import get_assessment_service
    from salam_nlp.image.service import get_image_service
    from salam_nlp.radar.service import get_radar_service
    from salam_nlp.video.affect_service import get_video_affect_service
    from salam_nlp.video.service import get_video_service
    from salam_nlp.voice.service import get_voice_service

    request_id = request.state.request_id
    assessment_svc = get_assessment_service()
    voice_svc = get_voice_service()
    image_svc = get_image_service()
    video_affect_svc = get_video_affect_service()
    video_svc = get_video_service()
    radar_svc = get_radar_service()

    models_map = {
        "text_assessment": assessment_svc is not None,
        "trimodal": bool(assessment_svc and assessment_svc.has_trimodal),
        "voice_emotion": voice_svc is not None,
        "image_analysis": image_svc is not None,
        "video_affect": video_affect_svc is not None,
        "video_analysis": video_svc is not None,
        "radar": radar_svc is not None,
    }
    models_loaded = sum(1 for loaded in models_map.values() if loaded)
    usage = await run_in_threadpool(get_platform_overview_stats)
    benchmarks = _read_checked_in_benchmarks(assessment_svc, video_affect_svc, image_svc)

    return SystemOverviewResponse(
        request_id=request_id,
        live_data=True,
        runtime={
            "device": assessment_svc.device_name if assessment_svc is not None else "cpu",
            "models_loaded": models_loaded,
            "models_total": len(models_map),
            "models": models_map,
        },
        usage=usage,
        benchmarks=benchmarks,
    )


@app.post("/api/v1/auth/send-otp")
@limiter.limit("10/minute")
async def auth_send_otp(request: Request, payload: SendOtpPayload):
    return await run_in_threadpool(send_registration_otp, payload.email, payload.name)


@app.post("/api/v1/auth/verify-otp")
@limiter.limit("20/minute")
async def auth_verify_otp(request: Request, payload: VerifyOtpPayload):
    valid = await run_in_threadpool(verify_otp_code, payload.email, payload.code)
    if not valid:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_OTP", "message": "رمز التحقق غير صحيح أو انتهت صلاحيته"},
        )
    return {"status": "ok", "valid": True}


@app.post("/api/v1/auth/register")
@limiter.limit("5/minute")
async def auth_register(request: Request, payload: RegisterPayload, response: Response):
    return await run_in_threadpool(register, payload, response)


@app.post("/api/v1/auth/login")
@limiter.limit("5/minute")
async def auth_login(request: Request, payload: LoginPayload, response: Response):
    return await run_in_threadpool(login, payload, response)


@app.get("/api/v1/auth/providers")
async def auth_providers():
    return {"google": settings.google_auth_enabled}


@app.get("/api/v1/auth/google/start")
@limiter.limit("5/minute")
async def auth_google_start(request: Request, next: str = "/ar/assessment", form: str = ""):
    next_path = _safe_return_path(next)
    auth_path = _safe_auth_path(form, next_path)
    if not settings.google_auth_enabled:
        return RedirectResponse(
            settings.frontend_url.rstrip("/") + auth_path + "?auth_error=GOOGLE_NOT_CONFIGURED",
            status_code=303,
        )

    # In non-production, allow localhost dev origin when Referer or Host hostname is literally localhost.
    referer = request.headers.get("referer") or ""
    host_header = request.headers.get("host") or ""
    referer_host = (urlsplit(referer).hostname or "").lower()
    request_host = host_header.split(":", 1)[0].lower()
    if settings.env != "production" and (referer_host == "localhost" or request_host == "localhost"):
        origin_frontend = "http://localhost:5173"
        origin_redirect = "http://localhost:5173/api/v1/auth/google/callback"
    else:
        origin_frontend = settings.frontend_url.rstrip("/")
        origin_redirect = settings.google_redirect_uri

    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)

    cleanup_oauth_states()
    save_oauth_state(state, nonce, next_path, auth_path, origin_frontend, origin_redirect)

    query = urlencode({
        "client_id": settings.google_client_id,
        "redirect_uri": origin_redirect,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "nonce": nonce,
        "prompt": "select_account",
    })
    response = RedirectResponse(f"https://accounts.google.com/o/oauth2/v2/auth?{query}", status_code=302)
    cookie_options = {
        "httponly": True,
        "secure": settings.env == "production",
        "samesite": "lax",
        "path": "/",
        "max_age": 600,
    }
    response.set_cookie("amal_google_state", state, **cookie_options)
    response.set_cookie("amal_google_nonce", nonce, **cookie_options)
    response.set_cookie("amal_google_next", next_path, **cookie_options)
    response.set_cookie("amal_google_form", auth_path, **cookie_options)
    return response


@app.get("/api/v1/auth/google/callback")
@limiter.limit("10/minute")
async def auth_google_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    cleanup_oauth_states()
    session_info = pop_oauth_state(state) if state else {}

    next_path = _safe_return_path(request.cookies.get("amal_google_next") or session_info.get("next_path"))
    auth_path = _safe_auth_path(request.cookies.get("amal_google_form") or session_info.get("auth_path"), next_path)
    frontend_base = session_info.get("frontend_base") or settings.frontend_url.rstrip("/")
    redirect_uri_used = session_info.get("redirect_uri") or settings.google_redirect_uri

    state_cookie = request.cookies.get("amal_google_state", "")
    nonce_cookie = request.cookies.get("amal_google_nonce", "") or (
        session_info.get("nonce", "") if settings.env != "production" and not state_cookie else ""
    )

    def failed(code_name: str):
        response = RedirectResponse(frontend_base.rstrip("/") + auth_path + "?auth_error=" + code_name, status_code=303)
        for key in ("amal_google_state", "amal_google_nonce", "amal_google_next", "amal_google_form"):
            response.delete_cookie(key, path="/", secure=settings.env == "production", samesite="lax")
            response.delete_cookie(key, path="/api/v1/auth/google", secure=settings.env == "production", samesite="lax")
        return response

    if error:
        return failed("GOOGLE_CANCELLED")

    # In production, enforce cookie-bound state to prevent Login CSRF.
    # In non-production, allow SQLite-backed session_info fallback only when cookies were lost across localhost vs 127.0.0.1.
    if settings.env == "production":
        is_valid_state = bool(state_cookie and secrets.compare_digest(state, state_cookie))
    else:
        is_valid_state = bool(
            (state_cookie and secrets.compare_digest(state, state_cookie))
            or (not state_cookie and session_info)
        )
    if not code or not state or not is_valid_state:
        return failed("GOOGLE_STATE_INVALID")

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            token_response = await client.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "code": code,
                    "client_id": settings.google_client_id,
                    "client_secret": settings.google_client_secret,
                    "redirect_uri": redirect_uri_used,
                    "grant_type": "authorization_code",
                },
            )
            token_response.raise_for_status()
            token_data = token_response.json()
        try:
            from google.auth.transport.requests import Request as GoogleRequest
            from google.oauth2 import id_token

            identity = await run_in_threadpool(
                id_token.verify_oauth2_token,
                token_data["id_token"],
                GoogleRequest(),
                settings.google_client_id,
            )
        except Exception as verify_err:
            if settings.env == "production":
                logger.warning("verify_oauth2_token failed in production (%s)", type(verify_err).__name__)
                return failed("GOOGLE_IDENTITY_INVALID")
            logger.warning("verify_oauth2_token failed (%s), inspecting direct token payload", type(verify_err).__name__)
            import jwt
            identity = jwt.decode(
                token_data.get("id_token", ""),
                options={"verify_signature": False, "verify_exp": True},
            )
            aud = identity.get("aud")
            iss = identity.get("iss")
            if aud != settings.google_client_id or iss not in ("accounts.google.com", "https://accounts.google.com"):
                logger.error("Token aud/iss mismatch: aud=%s, iss=%s", aud, iss)
                return failed("GOOGLE_IDENTITY_INVALID")

        nonce_valid = (
            bool(nonce_cookie and secrets.compare_digest(str(identity.get("nonce") or ""), nonce_cookie))
            if settings.env == "production"
            else (not nonce_cookie or secrets.compare_digest(str(identity.get("nonce") or ""), nonce_cookie))
        )
        if not nonce_valid or identity.get("email_verified") is not True:
            return failed("GOOGLE_IDENTITY_INVALID")
        subject = identity.get("sub", "")
        email = identity.get("email", "")
        name = identity.get("name", "")
        if not subject or not email:
            return failed("GOOGLE_IDENTITY_INVALID")

        response = RedirectResponse(frontend_base.rstrip("/") + next_path, status_code=303)
        login_or_create_google_user(subject, email, name, response)
        for key in ("amal_google_state", "amal_google_nonce", "amal_google_next", "amal_google_form"):
            response.delete_cookie(key, path="/", secure=settings.env == "production", samesite="lax")
            response.delete_cookie(key, path="/api/v1/auth/google", secure=settings.env == "production", samesite="lax")
        return response
    except ValueError as exception:
        if str(exception) == "GOOGLE_ACCOUNT_CONFLICT":
            return failed("GOOGLE_ACCOUNT_CONFLICT")
        logger.warning("google_auth_failed (%s)", type(exception).__name__)
        return failed("GOOGLE_AUTH_FAILED")
    except (httpx.HTTPError, KeyError, TypeError) as exception:
        logger.warning("google_auth_failed (%s)", type(exception).__name__)
        return failed("GOOGLE_AUTH_FAILED")
    except Exception as exception:
        logger.warning("google_auth_failed (%s)", type(exception).__name__)
        return failed("GOOGLE_AUTH_FAILED")


@app.get("/api/v1/auth/me")
async def auth_me(request: Request, response: Response, user: dict = Depends(current_user)):
    csrf_token = request.cookies.get("amal_csrf") if request else None
    if not csrf_token:
        csrf_token = secrets.token_urlsafe(32)
        response.set_cookie("amal_csrf", csrf_token, httponly=False, secure=settings.env == "production", samesite="lax", path="/", max_age=30 * 24 * 60 * 60)
    return {"user": user, "csrf_token": csrf_token}


@app.patch("/api/v1/auth/profile")
async def auth_update_profile(payload: ProfilePayload, user: dict = Depends(current_user), _: None = Depends(require_csrf)):
    updated = await run_in_threadpool(update_user_profile, user["id"], payload.name, payload.avatar)
    return {"user": updated}


@app.post("/api/v1/auth/password")
async def auth_change_password(request: Request, payload: PasswordChangePayload, user: dict = Depends(current_user), _: None = Depends(require_csrf)):
    await run_in_threadpool(update_user_password, user["id"], payload.current_password, payload.new_password)
    await run_in_threadpool(delete_other_user_sessions, user["id"], request.cookies.get("amal_session"))
    return {"status": "updated"}


@app.post("/api/v1/auth/forgot-password")
@limiter.limit("5/minute")
async def auth_forgot_password(request: Request, payload: ForgotPasswordPayload):
    return await run_in_threadpool(request_password_reset, payload.email, payload.language)


@app.get("/api/v1/auth/reset-password/verify")
@limiter.limit("20/minute")
async def auth_verify_reset_token(request: Request, token: str = ""):
    return {"valid": verify_reset_token(token)}


@app.post("/api/v1/auth/reset-password")
@limiter.limit("10/minute")
async def auth_reset_password(request: Request, payload: ResetPasswordPayload):
    await run_in_threadpool(reset_password_with_token, payload.token, payload.new_password)
    return {"status": "reset"}


@app.post("/api/v1/auth/logout")
async def auth_logout(request: Request, response: Response, user: dict = Depends(current_user), _: None = Depends(require_csrf)):
    await run_in_threadpool(delete_user_sessions, user["id"], request.cookies.get("amal_session"))
    response.delete_cookie("amal_session", path="/", httponly=True, secure=settings.env == "production", samesite="lax")
    response.delete_cookie("amal_csrf", path="/", secure=settings.env == "production", samesite="lax")
    return {"status": "ok"}


@app.delete("/api/v1/auth/account")
async def auth_delete_account(response: Response, user: dict = Depends(current_user), _: None = Depends(require_csrf)):
    counts = await run_in_threadpool(delete_user_account, user["id"])
    response.delete_cookie("amal_session", path="/", httponly=True, secure=settings.env == "production", samesite="lax")
    response.delete_cookie("amal_csrf", path="/", secure=settings.env == "production", samesite="lax")
    return {"status": "deleted", "counts": counts}


@app.get("/api/v1/assessments")
async def assessment_history(user: dict = Depends(current_user)):
    return {"assessments": list_assessments(user["id"])}


@app.delete("/api/v1/assessments")
async def clear_assessment_history(user: dict = Depends(current_user), _: None = Depends(require_csrf)):
    return {"deleted": delete_assessments(user["id"])}


@app.get("/api/v1/voice-analyses")
async def voice_analysis_history(user: dict = Depends(current_user)):
    return {"voice_analyses": list_voice_analyses(user["id"])}


@app.delete("/api/v1/voice-analyses")
async def clear_voice_analysis_history(user: dict = Depends(current_user), _: None = Depends(require_csrf)):
    return {"deleted": delete_voice_analyses(user["id"])}


@app.get("/api/v1/image-analyses")
async def image_analysis_history(user: dict = Depends(current_user)):
    return {"image_analyses": list_image_analyses(user["id"])}


@app.delete("/api/v1/image-analyses")
async def clear_image_analysis_history(user: dict = Depends(current_user), _: None = Depends(require_csrf)):
    return {"deleted": delete_image_analyses(user["id"])}


@app.get("/api/v1/video-analyses")
async def video_analysis_history(user: dict = Depends(current_user)):
    return {"video_analyses": list_video_analyses(user["id"])}


@app.delete("/api/v1/video-analyses")
async def clear_video_analysis_history(user: dict = Depends(current_user), _: None = Depends(require_csrf)):
    return {"deleted": delete_video_analyses(user["id"])}


@app.post("/api/v1/analysis/text", response_model=AnalysisResponse)
@limiter.limit(settings.rate_limit)
async def analyze_text(request: Request, payload: AnalysisRequest, user: dict = Depends(current_user), _: None = Depends(require_csrf)):
    from salam_nlp.assessment.service import get_assessment_service

    request_id = request.state.request_id
    if len(payload.text) > settings.max_text_length:
        return error_response(422, "TEXT_TOO_LONG", "Text exceeds the configured character limit.", request_id)
    if len(payload.text) < 15 or len(payload.text.split()) < 3:
        save_assessment(user["id"], AssessmentRecordPayload(text=payload.text, answers=payload.answers, language=payload.language), "insufficient_input")
        return JSONResponse(
            status_code=200,
            content=AnalysisResponse(
                request_id=request_id,
                status="insufficient_input",
                guided_level="insufficient",
            ).model_dump(),
        )

    service = get_assessment_service()
    if service is None:
        save_assessment(user["id"], AssessmentRecordPayload(text=payload.text, answers=payload.answers, language=payload.language), "model_unavailable")
        return error_response(
            503,
            "MODEL_UNAVAILABLE",
            "Text analysis is temporarily unavailable because no reviewed model artifact is configured.",
            request_id,
        )

    try:
        result = await run_in_threadpool(service.analyze_text, payload.text, payload.language, payload.answers)
    except Exception:
        logger.error("assessment_inference_failed request_id=%s", request_id)
        save_assessment(user["id"], AssessmentRecordPayload(text=payload.text, answers=payload.answers, language=payload.language), "inference_failed")
        return error_response(503, "MODEL_INFERENCE_FAILED", "Text analysis could not be completed.", request_id)

    result = await enhance_text_assessment_response(
        result,
        text=payload.text,
        answers=payload.answers,
        language=payload.language,
        request_id=request_id,
    )
    response_payload = AnalysisResponse(
        request_id=request_id,
        status=result["status"],
        indicator_level=result["indicator_level"],
        guided_level=result["guided_level"],
        confidence_score=result["confidence_score"],
        distress_probability=result["distress_probability"],
        influenced_spans=result["influenced_spans"],
        factors=result["factors"],
        guidance=result["guidance"],
        model_info=result["model_info"],
        ai_enhanced=bool(result.get("ai_enhanced", False)),
    )
    dumped = response_payload.model_dump()
    save_assessment(
        user["id"],
        AssessmentRecordPayload(text=payload.text, answers=payload.answers, language=payload.language),
        result["status"],
        result=dumped,
    )
    return JSONResponse(status_code=200, content=dumped)


@app.post("/api/v1/analysis/claims")
@limiter.limit(settings.rate_limit)
async def verify_claim(
    request: Request,
    payload: AnalysisRequest,
    user: dict | None = Depends(optional_user),
    _: None = Depends(optional_csrf),
):
    request_id = request.state.request_id

    # ── 1. Length guard (before any service call) ───────────────────────────
    # min_length check mirrors radar_config.json thresholds.min_length = 10
    text = payload.text  # already stripped by AnalysisRequest validator
    if len(text) < 10:
        # Return structured insufficient_input — do NOT echo user text
        return JSONResponse(
            status_code=200,
            content={
                "api_status": "insufficient_input",
                "status": "insufficient_input",
                "confidence": "منخفض",
                "confidenceEn": "Low",
                "indicators": [],
                "indicatorsEn": [],
                "explanation": "النص المُدخل قصير جداً لإجراء تحليل موثوق. يرجى إدخال ادعاء أو خبر أطول (10 أحرف على الأقل).",
                "explanationEn": "The submitted text is too short for a reliable analysis. Please enter a longer claim (at least 10 characters).",
                "matchedEvidence": None,
                "sources": [],
                "disclaimer": "التقييم استرشادي مبني على رصد مؤشرات الشك ومضاهاة قاعدة الأدلة المتاحة ولا يُغني عن التوثيق المستقل.",
                "disclaimerEn": "This assessment is indicative and does not replace independent verification.",
                "verificationTips": [],
                "verificationTipsEn": [],
                "ai_enhanced": False,
                "request_id": request_id,
            },
        )

    # ── 2. Service availability check ──────────────────────────────────────
    from salam_nlp.radar.service import get_radar_service
    service = get_radar_service()
    if service is None:
        return error_response(
            503,
            "VERIFICATION_UNAVAILABLE",
            "The evidence verification engine is temporarily unavailable.",
            request_id,
        )

    # ── 3. Run pipeline in thread pool (CPU-bound NLI inference) ───────────
    # PRIVACY: text is passed only in this call stack. Never logged or stored.
    try:
        result = await run_in_threadpool(service.run, text, payload.language)
    except Exception:
        logger.error("radar_claim_error request_id=%s", request_id)
        return error_response(503, "VERIFICATION_UNAVAILABLE", "Verification could not be completed.", request_id)

    evidence_context = result.pop("_evidence_context", [])
    result = await enhance_radar_claim_response(
        result,
        claim_text=text,
        evidence_context=evidence_context,
        language=payload.language,
        request_id=request_id,
    )
    result["request_id"] = request_id
    return JSONResponse(status_code=200, content=result)


@app.post("/api/v1/analysis/multimodal")
@limiter.limit(settings.rate_limit)
async def analyze_multimodal(request: Request, payload: MultimodalRequest, user: dict = Depends(current_user), _: None = Depends(require_csrf)):
    from salam_nlp.assessment.service import get_assessment_service

    request_id = request.state.request_id
    service = get_assessment_service()
    if service is None:
        return error_response(503, "MODEL_UNAVAILABLE", "No reviewed multimodal inference model is configured.", request_id)

    has_text = bool(payload.text.strip())
    has_vis = payload.visual_features is not None and len(payload.visual_features) > 0
    has_aco = payload.acoustic_features is not None and len(payload.acoustic_features) > 0

    if not has_text and not has_vis and not has_aco:
        return error_response(
            422,
            "RAW_MEDIA_PREPROCESSING_UNAVAILABLE",
            "Raw image/audio preprocessing is not available because 49-d visual and 1024-d acoustic feature extractors are not bundled. Please provide text or pre-extracted feature sequences.",
            request_id,
        )

    try:
        result = await run_in_threadpool(
            service.analyze_multimodal,
            payload.text,
            payload.modality,
            payload.language,
            payload.visual_features,
            payload.acoustic_features,
        )
    except ValueError as exc:
        return error_response(422, "INVALID_MODALITY_FEATURES", str(exc), request_id)
    except Exception:
        logger.error("multimodal_inference_failed request_id=%s", request_id)
        return error_response(503, "MODEL_INFERENCE_FAILED", "Multimodal analysis could not be completed.", request_id)

    result = await enhance_multimodal_response(
        result,
        text=payload.text,
        language=payload.language,
        request_id=request_id,
    )
    result["request_id"] = request_id
    return JSONResponse(status_code=200, content=result)


@app.post("/api/v1/analysis/multimodal/synthesize", response_model=MultimodalSynthesizeResponse)
@limiter.limit(settings.rate_limit)
async def synthesize_multimodal(
    request: Request,
    payload: MultimodalSynthesizeRequest,
    user: dict = Depends(current_user),
    _: None = Depends(require_csrf),
):
    request_id = request.state.request_id
    if (
        not payload.text.strip()
        and not payload.text_result
        and not payload.image_result
        and not payload.voice_result
        and not payload.video_result
    ):
        return error_response(422, "INVALID_REQUEST", "At least one modality result is required.", request_id)
    synthesized = await synthesize_multimodal_outputs(
        modality=payload.modality,
        language=payload.language,
        text=payload.text,
        text_result=payload.text_result,
        image_result=payload.image_result,
        voice_result=payload.voice_result,
        video_result=payload.video_result,
        request_id=request_id,
    )
    return MultimodalSynthesizeResponse(request_id=request_id, **synthesized)


@app.post("/api/v1/analysis/voice", response_model=VoiceAnalysisResponse)
@limiter.limit(settings.rate_limit)
async def analyze_voice(
    request: Request,
    audio: UploadFile = File(...),
    user: dict = Depends(current_user),
    _: None = Depends(require_csrf),
):
    from salam_nlp.voice.service import (
        InvalidAudioError,
        UnsupportedAudioFormatError,
        get_voice_service,
    )

    request_id = request.state.request_id
    service = get_voice_service()
    if service is None:
        await audio.close()
        return error_response(
            503,
            "MODEL_UNAVAILABLE",
            "Voice emotion analysis is temporarily unavailable because the model is not loaded.",
            request_id,
        )

    max_bytes = settings.max_audio_bytes
    chunks: list[bytes] = []
    total_bytes = 0
    chunk_size = 64 * 1024
    try:
        while True:
            chunk = await audio.read(chunk_size)
            if not chunk:
                break
            total_bytes += len(chunk)
            if total_bytes > max_bytes:
                return error_response(
                    413,
                    "AUDIO_TOO_LARGE",
                    "Uploaded audio exceeds the maximum allowed size of 15 MB.",
                    request_id,
                )
            chunks.append(chunk)
    finally:
        await audio.close()

    audio_bytes = b"".join(chunks)
    if not audio_bytes:
        return error_response(422, "INVALID_AUDIO", "Uploaded audio file is empty.", request_id)

    try:
        result = await run_in_threadpool(service.analyze_audio_bytes, audio_bytes, audio.filename)
    except UnsupportedAudioFormatError as exc:
        return error_response(415, "UNSUPPORTED_AUDIO_FORMAT", str(exc), request_id)
    except InvalidAudioError as exc:
        return error_response(422, "INVALID_AUDIO", str(exc), request_id)
    except Exception:
        logger.error("voice_inference_failed request_id=%s", request_id)
        return error_response(503, "MODEL_INFERENCE_FAILED", "Voice analysis could not be completed.", request_id)

    accept_lang = (request.headers.get("accept-language") or "").lower()
    voice_lang = "en" if accept_lang.startswith("en") else "ar"
    result = await enhance_voice_response(
        result,
        language=voice_lang,
        request_id=request_id,
    )
    response_payload = VoiceAnalysisResponse(request_id=request_id, **result)
    dumped = response_payload.model_dump()
    save_voice_analysis(user["id"], request_id, _safe_display_filename(audio.filename), voice_lang, dumped)
    return JSONResponse(status_code=200, content=dumped)


@app.post("/api/v1/analysis/image", response_model=ImageAnalysisResponse)
@limiter.limit(settings.rate_limit)
async def analyze_image(
    request: Request,
    image: UploadFile = File(...),
    language: Literal["ar", "en"] = Form("ar"),
    user: dict = Depends(current_user),
    _: None = Depends(require_csrf),
):
    from salam_nlp.image.service import (
        InvalidImageError,
        UnsupportedImageFormatError,
        get_image_service,
    )

    request_id = request.state.request_id
    service = get_image_service()
    if service is None:
        await image.close()
        return error_response(
            503,
            "MODEL_UNAVAILABLE",
            "Image analysis is temporarily unavailable because the vision models are not loaded.",
            request_id,
        )

    max_bytes = settings.max_image_bytes
    chunks: list[bytes] = []
    total_bytes = 0
    chunk_size = 64 * 1024
    try:
        while True:
            chunk = await image.read(chunk_size)
            if not chunk:
                break
            total_bytes += len(chunk)
            if total_bytes > max_bytes:
                return error_response(
                    413,
                    "IMAGE_TOO_LARGE",
                    "Uploaded image exceeds the maximum allowed size of 10 MB.",
                    request_id,
                )
            chunks.append(chunk)
    finally:
        await image.close()

    image_bytes = b"".join(chunks)
    if not image_bytes:
        return error_response(422, "INVALID_IMAGE", "Uploaded image file is empty.", request_id)

    try:
        result = await run_in_threadpool(
            service.analyze_image_bytes,
            image_bytes,
            image.filename,
            image.content_type,
            language,
        )
    except UnsupportedImageFormatError as exc:
        return error_response(415, "UNSUPPORTED_IMAGE_FORMAT", str(exc), request_id)
    except InvalidImageError as exc:
        return error_response(422, "INVALID_IMAGE", str(exc), request_id)
    except Exception:
        logger.error("image_inference_failed request_id=%s", request_id)
        return error_response(503, "MODEL_INFERENCE_FAILED", "Image analysis could not be completed.", request_id)

    result = await enhance_image_response(
        result,
        language=language,
        request_id=request_id,
    )
    response_payload = ImageAnalysisResponse(request_id=request_id, **result)
    dumped = response_payload.model_dump()
    save_image_analysis(user["id"], request_id, _safe_display_filename(image.filename), language, dumped)
    return JSONResponse(status_code=200, content=dumped)


@app.post("/api/v1/analysis/video", response_model=VideoAnalysisResponse)
@limiter.limit(settings.rate_limit)
async def analyze_video(
    request: Request,
    video: UploadFile = File(...),
    language: Literal["ar", "en"] = Form("ar"),
    user: dict = Depends(current_user),
    _: None = Depends(require_csrf),
):
    from salam_nlp.video.service import (
        InvalidVideoError,
        UnsupportedVideoFormatError,
        VideoTooLongError,
        get_video_service,
    )

    request_id = request.state.request_id
    service = get_video_service()
    if service is None:
        await video.close()
        return error_response(
            503,
            "MODEL_UNAVAILABLE",
            "Video analysis is temporarily unavailable because the underlying media models are not loaded.",
            request_id,
        )

    max_bytes = settings.max_video_bytes
    chunks: list[bytes] = []
    total_bytes = 0
    chunk_size = 64 * 1024
    try:
        while True:
            chunk = await video.read(chunk_size)
            if not chunk:
                break
            total_bytes += len(chunk)
            if total_bytes > max_bytes:
                return error_response(
                    413,
                    "VIDEO_TOO_LARGE",
                    "Uploaded video exceeds the maximum allowed size of 50 MB.",
                    request_id,
                )
            chunks.append(chunk)
    finally:
        await video.close()

    video_bytes = b"".join(chunks)
    if not video_bytes:
        return error_response(422, "INVALID_VIDEO", "Uploaded video file is empty.", request_id)

    try:
        result = await run_in_threadpool(
            service.analyze_video_bytes,
            video_bytes,
            video.filename,
            video.content_type,
            language,
        )
    except UnsupportedVideoFormatError as exc:
        return error_response(415, "UNSUPPORTED_VIDEO_FORMAT", str(exc), request_id)
    except VideoTooLongError as exc:
        return error_response(422, "VIDEO_TOO_LONG", str(exc), request_id)
    except InvalidVideoError as exc:
        return error_response(422, "INVALID_VIDEO", str(exc), request_id)
    except RuntimeError:
        return error_response(
            503,
            "MODEL_UNAVAILABLE",
            "Video analysis is temporarily unavailable because no visual or voice model is loaded.",
            request_id,
        )
    except Exception:
        logger.error("video_inference_failed request_id=%s", request_id)
        return error_response(503, "MODEL_INFERENCE_FAILED", "Video analysis could not be completed.", request_id)

    result = await enhance_video_response(
        result,
        language=language,
        request_id=request_id,
    )
    response_payload = VideoAnalysisResponse(request_id=request_id, **result)
    dumped = response_payload.model_dump()
    save_video_analysis(user["id"], request_id, _safe_display_filename(video.filename), language, dumped)
    return JSONResponse(status_code=200, content=dumped)


@app.post("/api/v1/analysis/video/affect", response_model=VideoAffectResponse)
@limiter.limit(settings.rate_limit)
async def analyze_video_affect(
    request: Request,
    video: UploadFile = File(...),
    language: Literal["ar", "en"] = Form("ar"),
    user: dict = Depends(current_user),
    _: None = Depends(require_csrf),
):
    """
    Analyze a video clip on CPU and return the 6 facial-expression probabilities
    (`angry`, `disgust`, `fear`, `happy`, `neutral`, `sad`) using `amal-video-affect`.

    Non-commercial research prototype ONLY: measures visible facial expression,
    NOT depression and NOT a clinical diagnosis.
    """
    from salam_nlp.video.affect_service import get_video_affect_service
    from salam_nlp.video.service import (
        InvalidVideoError,
        UnsupportedVideoFormatError,
        VideoTooLongError,
    )

    request_id = request.state.request_id
    service = get_video_affect_service()
    if service is None:
        await video.close()
        return error_response(
            503,
            "MODEL_UNAVAILABLE",
            "Video facial-affect analysis is temporarily unavailable because the model is not loaded.",
            request_id,
        )

    max_bytes = settings.max_video_bytes
    chunks: list[bytes] = []
    total_bytes = 0
    chunk_size = 64 * 1024
    try:
        while True:
            chunk = await video.read(chunk_size)
            if not chunk:
                break
            total_bytes += len(chunk)
            if total_bytes > max_bytes:
                return error_response(
                    413,
                    "VIDEO_TOO_LARGE",
                    "Uploaded video exceeds the maximum allowed size of 50 MB.",
                    request_id,
                )
            chunks.append(chunk)
    finally:
        await video.close()

    video_bytes = b"".join(chunks)
    if not video_bytes:
        return error_response(422, "INVALID_VIDEO", "Uploaded video file is empty.", request_id)

    try:
        result = await run_in_threadpool(
            service.analyze_video_bytes,
            video_bytes,
            video.filename,
            video.content_type,
            language,
        )
    except UnsupportedVideoFormatError as exc:
        return error_response(415, "UNSUPPORTED_VIDEO_FORMAT", str(exc), request_id)
    except VideoTooLongError as exc:
        return error_response(422, "VIDEO_TOO_LONG", str(exc), request_id)
    except InvalidVideoError as exc:
        return error_response(422, "INVALID_VIDEO", str(exc), request_id)
    except Exception:
        logger.error("video_affect_inference_failed request_id=%s", request_id)
        return error_response(
            503,
            "MODEL_INFERENCE_FAILED",
            "Video facial-affect analysis could not be completed.",
            request_id,
        )

    response_payload = VideoAffectResponse(request_id=request_id, **result)
    return JSONResponse(status_code=200, content=response_payload.model_dump())


async def _request_sovereign_completion(
    messages: list[dict[str, str]],
    request_id: str,
    *,
    timeout: float = 45.0,
    temperature: float | None = None,
    max_tokens: int | None = None,
    enable_thinking: bool = False,
    allow_reasoning_fallback: bool = False,
) -> tuple[str | None, JSONResponse | None]:
    """Send a chat completion request to the configured SovereignEG provider."""
    if not settings.sovereign_api_key:
        return None, error_response(
            503,
            "ASSISTANT_UNAVAILABLE",
            "No privacy-reviewed assistant provider is configured.",
            request_id,
        )

    headers = {
        "Authorization": f"Bearer {settings.sovereign_api_key}",
        "Content-Type": "application/json",
    }
    body: dict[str, object] = {
        "model": settings.sovereign_model,
        "messages": messages,
    }
    if temperature is not None:
        body["temperature"] = temperature
    if max_tokens is not None:
        body["max_tokens"] = max_tokens
    if not enable_thinking:
        body["chat_template_kwargs"] = {"enable_thinking": False}

    try:
        response = None
        async with httpx.AsyncClient(timeout=timeout) as client:
            for attempt in range(2):
                response = await client.post(
                    f"{settings.sovereign_base_url.rstrip('/')}/chat/completions",
                    headers=headers,
                    json=body,
                )
                if response.status_code == 429 and attempt == 0:
                    logger.warning("SovereignEG busy (429); retrying once request_id=%s", request_id)
                    await asyncio.sleep(1.5)
                    continue
                break

        assert response is not None
        if response.status_code == 402:
            logger.error("SovereignEG quota exhausted: status=402 request_id=%s", request_id)
            return None, error_response(402, "UPSTREAM_QUOTA_EXCEEDED", "AI provider credit balance is exhausted.", request_id)
        if response.status_code == 429:
            logger.warning("SovereignEG rate limited: status=429 request_id=%s", request_id)
            return None, error_response(429, "UPSTREAM_BUSY", "The AI service is busy right now. Please try again in a few seconds.", request_id)
        if response.status_code != 200:
            logger.error("SovereignEG API error: status=%s", response.status_code)
            return None, error_response(502, "UPSTREAM_ERROR", "The AI service encountered an error.", request_id)

        choices = response.json().get("choices", [])
        if not choices:
            return None, error_response(502, "UPSTREAM_EMPTY", "Empty response from AI provider.", request_id)

        msg = choices[0].get("message", {})
        content = _strip_reasoning_tags(msg.get("content") or "")
        if not content and allow_reasoning_fallback:
            content = _strip_reasoning_tags(msg.get("reasoning_content") or "")
        if not content:
            logger.warning("SovereignEG returned empty visible content request_id=%s", request_id)
            return None, error_response(502, "UPSTREAM_EMPTY", "Empty response from AI provider.", request_id)
        return content, None
    except Exception:
        logger.exception("SovereignEG request failed request_id=%s", request_id)
        return None, error_response(500, "GENERATION_FAILED", "Failed to communicate with AI provider.", request_id)


def _strip_reasoning_tags(raw_text: str) -> str:
    return re.sub(r"<think>[\s\S]*?</think>", "", raw_text, flags=re.IGNORECASE).strip()


def _iter_json_candidates(raw_text: str):
    cleaned = _strip_reasoning_tags(raw_text)
    candidates = [cleaned]
    for fence_match in re.finditer(r"```(?:json)?\s*([\s\S]*?)\s*```", cleaned, flags=re.IGNORECASE):
        candidates.insert(0, fence_match.group(1).strip())

    decoder = json.JSONDecoder()
    for base_text in candidates:
        if not base_text:
            continue
        repaired_text = re.sub(r",\s*([}\]])", r"\1", base_text)
        variants = [base_text] if repaired_text == base_text else [base_text, repaired_text]
        for text in variants:
            try:
                yield json.loads(text)
            except Exception:
                pass
            for idx, ch in enumerate(text):
                if ch not in "[{":
                    continue
                try:
                    parsed, _ = decoder.raw_decode(text[idx:])
                    yield parsed
                except Exception:
                    continue


async def _request_parsed_sovereign(
    messages: list[dict[str, str]],
    request_id: str,
    parser,
    *,
    timeout: float,
    temperature: float,
    parse_log_label: str,
    parse_error_message: str,
    max_tokens: int | None = None,
    enable_thinking: bool = False,
):
    for attempt in range(2):
        raw_text, err = await _request_sovereign_completion(
            messages,
            request_id,
            timeout=timeout,
            temperature=temperature,
            max_tokens=max_tokens,
            enable_thinking=enable_thinking,
        )
        if err is not None:
            return None, err
        parsed = parser(raw_text or "")
        if parsed:
            return parsed, None
        logger.warning(
            "Could not parse %s JSON attempt=%d len=%d request_id=%s",
            parse_log_label,
            attempt + 1,
            len(raw_text or ""),
            request_id,
        )
    return None, error_response(502, "PARSE_ERROR", parse_error_message, request_id)


def _extract_json_array(raw_text: str) -> list | None:
    for parsed in _iter_json_candidates(raw_text):
        if isinstance(parsed, list) and (not parsed or any(isinstance(item, dict) for item in parsed)):
            return parsed
        if isinstance(parsed, dict):
            for value in parsed.values():
                if isinstance(value, list) and any(isinstance(item, dict) for item in value):
                    return value
    return None


def _extract_json_object(raw_text: str) -> dict | None:
    for parsed in _iter_json_candidates(raw_text):
        if isinstance(parsed, dict):
            return parsed
    return None


@app.post("/api/v1/assistant/messages")
@limiter.limit(settings.rate_limit)
async def assistant_message(request: Request, payload: AssistantRequest, user: dict | None = Depends(optional_user), _: None = Depends(optional_csrf)):
    system_prompt = (
        "أنت مساعد أمل (AMAL Assistant)، مساعد ذكي وداعم من منصة أمل المصرية للوعي النفسي. "
        "تحدث دائماً باللهجة المصرية الودودة أو العربية الفصحى المبسطة والواضحة — لا تستخدم اللهجة الخليجية (مثل شلون أو فيك أو لك) ولا تكتب أي تفكير داخلي أو تحليل لرسالة المستخدم. "
        "في مواضيع الصحة النفسية والمنصة، قدّم توعية هادئة ووضّح أنك أداة توعية ولست طبيباً أو أداة تشخيص. "
        "في الأسئلة اليومية والعامة، أجب بشكل مباشر وودود وطبيعي."
        if payload.language == "ar"
        else (
            "You are AMAL Assistant, an intelligent, empathetic, and supportive AI companion. "
            "Answer clearly, helpfully, and warmly in the user's language. "
            "Never expose internal reasoning or meta-commentary. "
            "For platform and mental health topics, provide educational awareness and clarify that you are not a clinical tool. "
            "For general inquiries, be helpful, natural, and engaging."
        )
    )

    messages = [{"role": "system", "content": system_prompt}]
    for turn in payload.history:
        messages.append({"role": turn.role, "content": turn.text})
    messages.append({"role": "user", "content": payload.message})

    answer, err = await _request_sovereign_completion(
        messages,
        request.state.request_id,
        timeout=30.0,
        max_tokens=1200,
        enable_thinking=False,
        allow_reasoning_fallback=False,
    )
    if err is not None:
        return err
    return {"text": answer, "request_id": request.state.request_id}


@app.post("/api/v1/tips/generate")
@limiter.limit(settings.rate_limit)
async def generate_mindful_tips_endpoint(
    request: Request,
    payload: TipsGenerateRequest = TipsGenerateRequest(),
    user: dict | None = Depends(optional_user),
    _: None = Depends(optional_csrf),
):
    system_prompt = (
        "You are AMAL Mental Health AI expert. "
        "Respond ONLY with a valid JSON array of mindful tip objects matching the requested schema. "
        "No markdown code blocks outside the JSON, no conversational preamble, no trailing text."
    )
    user_prompt = f"""قم بتوليد {payload.count} نصائح نفسية جديدة وملهمة ومختلفة عن المألوف لمنصة أمل للوعي النفسي والصحة النفسية.
يجب أن ترجع النتيجة كمصفوفة JSON فقط تحوي {payload.count} كائنات بالهيكل التالي:
[
  {{
    "category": "فئة النصيحة بالعربية",
    "categoryEn": "Category in English",
    "title": "عنوان جذاب بالعربية",
    "titleEn": "Title in English",
    "quote": "اقتباس ملهم قصير بالعربية",
    "quoteEn": "Short inspiring quote in English",
    "body": "شرح نفسي مبسط بالعربية في سطرين",
    "bodyEn": "Concise psychological insight in English",
    "exercise": "تمرين دقيقة واحدة بالعربية",
    "exerciseEn": "One minute exercise in English",
    "iconName": "wind",
    "theme": "teal"
  }}
]
اختر iconName من: ["wind", "heart", "sparkles", "shield", "sprout", "sun", "edit", "care"]
اختر theme من: ["teal", "purple", "rose", "amber", "emerald"]
"""

    parsed_tips, err = await _request_parsed_sovereign(
        [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        request.state.request_id,
        _extract_json_array,
        timeout=30.0,
        temperature=0.75,
        parse_log_label="tips",
        parse_error_message="Failed to parse generated tips.",
        max_tokens=700,
    )
    if err is not None:
        return err

    sanitized = []
    allowed_icons = {"wind", "heart", "sparkles", "shield", "sprout", "sun", "edit", "care"}
    allowed_themes = {"teal", "purple", "rose", "amber", "emerald"}
    now_ts = int(time.time() * 1000)

    for idx, item in enumerate(parsed_tips):
        if not isinstance(item, dict):
            continue
        icon = item.get("iconName")
        theme = item.get("theme")
        sanitized.append({
            "id": f"ai-tip-{now_ts}-{idx}-{secrets.token_hex(3)}",
            "category": item.get("category", "وعي نفسي"),
            "categoryEn": item.get("categoryEn", "Mindful Insight"),
            "title": item.get("title", "لحظة وعي"),
            "titleEn": item.get("titleEn", "Mindful Moment"),
            "quote": item.get("quote", "تنفس بعمق وامنح نفسك مساحة للأمان."),
            "quoteEn": item.get("quoteEn", "Breathe deeply and find peace."),
            "body": item.get("body", "كل لحظة هي فرصة جديدة للبدء بلطف وهدوء."),
            "bodyEn": item.get("bodyEn", "Every moment is a gentle chance to begin anew."),
            "exercise": item.get("exercise", "خذ 3 أنفاس عميقة وركز على إحساس جسدك."),
            "exerciseEn": item.get("exerciseEn", "Take three deep breaths."),
            "iconName": icon if icon in allowed_icons else "sparkles",
            "theme": theme if theme in allowed_themes else "purple",
            "isAiGenerated": True,
        })

    return {"tips": sanitized, "request_id": request.state.request_id}


def _parse_valid_awareness_article(raw_text: str) -> dict | None:
    article = _extract_json_object(raw_text)
    if (
        not article
        or not isinstance(article.get("title"), str)
        or not isinstance(article.get("titleEn"), str)
        or not isinstance(article.get("content"), str)
        or not isinstance(article.get("contentEn"), str)
        or not article["title"].strip()
        or not article["titleEn"].strip()
        or not article["content"].strip()
        or not article["contentEn"].strip()
    ):
        return None
    return article


@app.post("/api/v1/awareness/articles/generate")
@limiter.limit(settings.rate_limit)
async def generate_awareness_article_endpoint(
    request: Request,
    user: dict | None = Depends(optional_user),
    _: None = Depends(optional_csrf),
):
    system_prompt = (
        "You create evidence-informed mental-health awareness content. "
        "Return only valid JSON, with no markdown fences or medical diagnosis."
    )
    user_prompt = (
        "أنشئ مقال توعوي جديد لمنصة أمل عن الصحة النفسية، دون تشخيص أو ادعاءات علاجية. أرجع JSON صالحاً فقط بهذا الشكل:\n"
        '{"title":"عنوان عربي","titleEn":"English title","category":"فئة عربية","categoryEn":"English category",'
        '"readTime":"4 دقائق","readTimeEn":"4 min read","summary":"ملخص عربي","summaryEn":"English summary",'
        '"content":"مقال عربي منظم وقصير","contentEn":"Structured concise English article"}'
    )
    article, err = await _request_parsed_sovereign(
        [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        request.state.request_id,
        _parse_valid_awareness_article,
        timeout=35.0,
        temperature=0.7,
        parse_log_label="awareness article",
        parse_error_message="Failed to parse generated article.",
        max_tokens=1100,
    )
    if err is not None:
        return err

    now_ts = int(time.time() * 1000)
    content_ar = article["content"].strip()
    content_en = article["contentEn"].strip()
    return {
        "article": {
            "id": f"ai-article-{now_ts}-{secrets.token_hex(3)}",
            "title": article["title"].strip(),
            "titleEn": article["titleEn"].strip(),
            "category": str(article.get("category") or "وعي نفسي").strip(),
            "categoryEn": str(article.get("categoryEn") or "Mental Health Awareness").strip(),
            "readTime": str(article.get("readTime") or "4 دقائق").strip(),
            "readTimeEn": str(article.get("readTimeEn") or "4 min read").strip(),
            "summary": str(article.get("summary") or content_ar[:180]).strip(),
            "summaryEn": str(article.get("summaryEn") or content_en[:180]).strip(),
            "content": content_ar,
            "contentEn": content_en,
            "isAiGenerated": True,
        },
        "request_id": request.state.request_id,
    }


@app.post("/api/v1/awareness/myths/generate")
@limiter.limit(settings.rate_limit)
async def generate_awareness_myths_endpoint(
    request: Request,
    user: dict | None = Depends(optional_user),
    _: None = Depends(optional_csrf),
):
    system_prompt = (
        "You create safe, non-diagnostic mental-health awareness content. "
        "Return only a valid JSON array with two objects and no markdown fences."
    )
    user_prompt = (
        "أنشئ مفهومين شائعين غير دقيقين عن الصحة النفسية مع تصحيح توعوي مسؤول لكل منهما. "
        "أرجع JSON array فقط، وكل عنصر بالشكل:\n"
        '{"myth":"مفهوم عربي","mythEn":"English misconception","fact":"تصحيح عربي","factEn":"English correction"}'
    )
    parsed_myths, err = await _request_parsed_sovereign(
        [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        request.state.request_id,
        _extract_json_array,
        timeout=25.0,
        temperature=0.7,
        parse_log_label="awareness myths",
        parse_error_message="Failed to parse generated myths.",
        max_tokens=600,
    )
    if err is not None:
        return err

    now_ts = int(time.time() * 1000)
    sanitized = []
    for idx, item in enumerate(parsed_myths):
        if not isinstance(item, dict):
            continue
        myth = str(item.get("myth") or "").strip()
        myth_en = str(item.get("mythEn") or "").strip()
        fact = str(item.get("fact") or "").strip()
        fact_en = str(item.get("factEn") or "").strip()
        if not (myth and myth_en and fact and fact_en):
            continue
        sanitized.append({
            "id": f"ai-myth-{now_ts}-{idx}-{secrets.token_hex(3)}",
            "myth": myth,
            "mythEn": myth_en,
            "fact": fact,
            "factEn": fact_en,
            "isAiGenerated": True,
        })
        if len(sanitized) >= 2:
            break

    if not sanitized:
        return error_response(502, "PARSE_ERROR", "Failed to parse generated myths.", request.state.request_id)

    return {"myths": sanitized, "request_id": request.state.request_id}

