from __future__ import annotations

import json
import logging
import re
import secrets
import time
from contextlib import asynccontextmanager
from typing import Any, Literal
from urllib.parse import urlencode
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
    enhance_voice_response,
    synthesize_multimodal_outputs,
)

from app.auth import (  # noqa: E402
    AssessmentRecordPayload,
    LoginPayload,
    RegisterPayload,
    SendOtpPayload,
    VerifyOtpPayload,
    current_user,
    delete_assessments,
    delete_other_user_sessions,
    delete_user_sessions,
    initialize_database,
    list_assessments,
    login,
    login_or_create_google_user,
    optional_csrf,
    optional_user,
    register,
    require_csrf,
    save_assessment,
    send_registration_otp,
    update_user_profile,
    update_user_password,
    verify_otp_code,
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
    modality: str = Field(pattern="^(textOnly|imageOnly|multimodal|triModal|textVoice|imageVoice|voiceOnly)$")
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

    modality: str = Field(pattern="^(textOnly|imageOnly|multimodal|triModal|textVoice|imageVoice|voiceOnly)$")
    language: str = Field(default="ar", pattern="^(ar|en)$")
    text: str = Field(default="", max_length=2500)
    text_result: dict[str, Any] | None = None
    image_result: dict[str, Any] | None = None
    voice_result: dict[str, Any] | None = None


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


class ProfilePayload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    avatar: str | None = Field(default=None, max_length=2_000_000)

    @field_validator("avatar")
    @classmethod
    def validate_avatar(cls, value: str | None) -> str | None:
        if not value:
            return None
        if value.startswith("/avatars/notion-avatar-") and value.endswith(".png"):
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


def error_response(status_code: int, code: str, message: str, request_id: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message, "request_id": request_id}},
    )


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_database()
    # Initialize Radar & Assessment NLP engines in threads so startup doesn't block the event loop.
    # If weights fail to load the services stay None and endpoints return 503.
    import asyncio
    from salam_nlp.assessment.service import initialize_assessment_models
    from salam_nlp.image.service import initialize_image_models
    from salam_nlp.radar.service import initialize_radar
    from salam_nlp.voice.service import initialize_voice_model

    loop = asyncio.get_running_loop()
    # Initialize Torch/Transformers services sequentially off the event loop so
    # Hugging Face `from_pretrained()` does not race on global `torch.set_default_dtype`.
    for initializer in (
        initialize_radar,
        initialize_assessment_models,
        initialize_voice_model,
        initialize_image_models,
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
    from salam_nlp.voice.service import get_voice_service

    service = get_assessment_service()
    voice_service = get_voice_service()
    image_service = get_image_service()
    if service is None:
        return JSONResponse(status_code=503, content={"status": "not_ready", "reason": "MODEL_ARTIFACT_UNAVAILABLE"})
    return {
        "status": "ready",
        "models": {
            "text_assessment": True,
            "trimodal": service.has_trimodal,
            "voice_emotion": voice_service is not None,
            "image_analysis": image_service is not None,
        },
        "device": service.device_name,
    }


@app.post("/api/v1/auth/send-otp")
@limiter.limit("10/minute")
async def auth_send_otp(request: Request, payload: SendOtpPayload):
    return await run_in_threadpool(send_registration_otp, payload.email, payload.name)


@app.post("/api/v1/auth/verify-otp")
@limiter.limit("20/minute")
async def auth_verify_otp(request: Request, payload: VerifyOtpPayload):
    valid = verify_otp_code(payload.email, payload.code)
    if not valid:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_OTP", "message": "رمز التحقق غير صحيح أو انتهت صلاحيته"},
        )
    return {"status": "ok", "valid": True}


@app.post("/api/v1/auth/register")
@limiter.limit("5/minute")
async def auth_register(request: Request, payload: RegisterPayload, response: Response):
    return register(payload, response)


@app.post("/api/v1/auth/login")
@limiter.limit("5/minute")
async def auth_login(request: Request, payload: LoginPayload, response: Response):
    return login(payload, response)


@app.get("/api/v1/auth/providers")
async def auth_providers():
    return {"google": settings.google_auth_enabled}


_GOOGLE_OAUTH_SESSIONS: dict[str, dict] = {}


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

    # Determine originating frontend host (handles localhost vs 127.0.0.1 dynamically)
    referer = request.headers.get("referer") or ""
    host_header = request.headers.get("host") or ""
    if "localhost" in referer or "localhost" in host_header:
        origin_frontend = "http://localhost:5173"
        origin_redirect = "http://localhost:5173/api/v1/auth/google/callback"
    else:
        origin_frontend = settings.frontend_url.rstrip("/")
        origin_redirect = settings.google_redirect_uri

    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)

    # Save session server-side as resilient fallback if cookies are partitioned/lost across localhost vs 127.0.0.1
    _GOOGLE_OAUTH_SESSIONS[state] = {
        "nonce": nonce,
        "next": next_path,
        "form": auth_path,
        "frontend": origin_frontend,
        "redirect": origin_redirect,
        "time": time.time(),
    }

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
    # Cleanup expired sessions (> 15 mins)
    now_ts = time.time()
    for k, v in list(_GOOGLE_OAUTH_SESSIONS.items()):
        if now_ts - v.get("time", 0) > 900:
            _GOOGLE_OAUTH_SESSIONS.pop(k, None)

    session_info = _GOOGLE_OAUTH_SESSIONS.pop(state, {})

    next_path = _safe_return_path(request.cookies.get("amal_google_next") or session_info.get("next"))
    auth_path = _safe_auth_path(request.cookies.get("amal_google_form") or session_info.get("form"), next_path)
    frontend_base = session_info.get("frontend") or settings.frontend_url.rstrip("/")
    redirect_uri_used = session_info.get("redirect") or settings.google_redirect_uri

    state_cookie = request.cookies.get("amal_google_state", "")
    nonce_cookie = request.cookies.get("amal_google_nonce", "") or session_info.get("nonce", "")

    def failed(code_name: str):
        response = RedirectResponse(frontend_base.rstrip("/") + auth_path + "?auth_error=" + code_name, status_code=303)
        for key in ("amal_google_state", "amal_google_nonce", "amal_google_next", "amal_google_form"):
            response.delete_cookie(key, path="/", secure=settings.env == "production", samesite="lax")
            response.delete_cookie(key, path="/api/v1/auth/google", secure=settings.env == "production", samesite="lax")
        return response

    if error:
        return failed("GOOGLE_CANCELLED")

    # Validate state: either valid state_cookie or valid server-side session
    is_valid_state = bool(
        (state_cookie and secrets.compare_digest(state, state_cookie))
        or session_info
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
                logger.warning("verify_oauth2_token failed in production (%s)", verify_err)
                return failed("GOOGLE_IDENTITY_INVALID")
            logger.warning("verify_oauth2_token failed (%s), inspecting direct token payload", verify_err)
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

        if (nonce_cookie and identity.get("nonce") != nonce_cookie) or identity.get("email_verified") is not True:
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
        logger.exception("google_auth_failed ValueError: %s", exception)
        return failed("GOOGLE_AUTH_FAILED")
    except (httpx.HTTPError, KeyError, TypeError) as exception:
        logger.exception("google_auth_failed HTTP/Key/Type: %s", exception)
        return failed("GOOGLE_AUTH_FAILED")
    except Exception as exception:
        logger.exception("google_auth_failed Exception: %s", exception)
        return failed("GOOGLE_AUTH_FAILED")


@app.get("/api/v1/auth/me")
async def auth_me(request: Request, response: Response, user: dict = Depends(current_user)):
    csrf_token = request.cookies.get("amal_csrf") if request else None
    if not csrf_token:
        csrf_token = secrets.token_urlsafe(32)
        response.set_cookie("amal_csrf", csrf_token, httponly=False, secure=settings.env == "production", samesite="strict", path="/", max_age=30 * 24 * 60 * 60)
    return {"user": user, "csrf_token": csrf_token}


@app.patch("/api/v1/auth/profile")
async def auth_update_profile(payload: ProfilePayload, user: dict = Depends(current_user), _: None = Depends(require_csrf)):
    return {"user": update_user_profile(user["id"], payload.name, payload.avatar)}


@app.post("/api/v1/auth/password")
async def auth_change_password(request: Request, payload: PasswordChangePayload, user: dict = Depends(current_user), _: None = Depends(require_csrf)):
    update_user_password(user["id"], payload.current_password, payload.new_password)
    delete_other_user_sessions(user["id"], request.cookies.get("amal_session"))
    return {"status": "updated"}


@app.post("/api/v1/auth/logout")
async def auth_logout(request: Request, response: Response, user: dict = Depends(current_user), _: None = Depends(require_csrf)):
    delete_user_sessions(user["id"], request.cookies.get("amal_session"))
    response.delete_cookie("amal_session", path="/", httponly=True, secure=settings.env == "production", samesite="strict")
    response.delete_cookie("amal_csrf", path="/", secure=settings.env == "production", samesite="strict")
    return {"status": "ok"}


@app.get("/api/v1/assessments")
async def assessment_history(user: dict = Depends(current_user)):
    return {"assessments": list_assessments(user["id"])}


@app.delete("/api/v1/assessments")
async def clear_assessment_history(user: dict = Depends(current_user), _: None = Depends(require_csrf)):
    return {"deleted": delete_assessments(user["id"])}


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

    save_assessment(user["id"], AssessmentRecordPayload(text=payload.text, answers=payload.answers, language=payload.language), result["status"])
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
    return JSONResponse(status_code=200, content=response_payload.model_dump())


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
    if not payload.text.strip() and not payload.text_result and not payload.image_result and not payload.voice_result:
        return error_response(422, "INVALID_REQUEST", "At least one modality result is required.", request_id)
    synthesized = await synthesize_multimodal_outputs(
        modality=payload.modality,
        language=payload.language,
        text=payload.text,
        text_result=payload.text_result,
        image_result=payload.image_result,
        voice_result=payload.voice_result,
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
    return JSONResponse(status_code=200, content=response_payload.model_dump())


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
    return JSONResponse(status_code=200, content=response_payload.model_dump())


async def _request_sovereign_completion(
    messages: list[dict[str, str]],
    request_id: str,
    *,
    timeout: float = 45.0,
    temperature: float | None = None,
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

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                f"{settings.sovereign_base_url.rstrip('/')}/chat/completions",
                headers=headers,
                json=body,
            )

        if response.status_code != 200:
            logger.error("SovereignEG API error: status=%s", response.status_code)
            return None, error_response(502, "UPSTREAM_ERROR", "The AI service encountered an error.", request_id)

        choices = response.json().get("choices", [])
        if not choices:
            return None, error_response(502, "UPSTREAM_EMPTY", "Empty response from AI provider.", request_id)

        msg = choices[0].get("message", {})
        content = _strip_reasoning_tags(msg.get("content") or "")
        if not content:
            content = _strip_reasoning_tags(msg.get("reasoning_content") or "")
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
):
    for attempt in range(2):
        raw_text, err = await _request_sovereign_completion(
            messages,
            request_id,
            timeout=timeout,
            temperature=temperature,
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
        "أنت مساعد أمل (AMAL Assistant)، مساعد ذكي وداعم يقدم إجابات دقيقة ومفيدة ولطيفة باللغة التي يخاطبك بها المستخدم (العربية أو الإنجليزية). "
        "في سياق المنصة، تقدم الدعم والتوعية وتوضح أنك أداة توعية ولست بديلاً عن الطبيب النفسي أو الاستشارة الطبية المتخصصة. "
        "في المواضيع العامة الأخرى (مثل الأنشطة، الأسئلة العامة، الاستفسارات اليومية)، أجب بشكل مباشر وودود وممتع ومفيد."
        if payload.language == "ar"
        else (
            "You are AMAL Assistant, an intelligent, empathetic, and supportive AI companion. "
            "Answer clearly, helpfully, and warmly in the user's language. "
            "For platform and mental health topics, provide educational awareness and clarify that you are not a clinical tool. "
            "For general inquiries, be helpful, natural, and engaging."
        )
    )

    messages = [{"role": "system", "content": system_prompt}]
    for turn in payload.history:
        messages.append({"role": turn.role, "content": turn.text})
    messages.append({"role": "user", "content": payload.message})

    answer, err = await _request_sovereign_completion(messages, request.state.request_id, timeout=45.0)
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
        timeout=75.0,
        temperature=0.75,
        parse_log_label="tips",
        parse_error_message="Failed to parse generated tips.",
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
        timeout=60.0,
        temperature=0.7,
        parse_log_label="awareness article",
        parse_error_message="Failed to parse generated article.",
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
        timeout=60.0,
        temperature=0.7,
        parse_log_label="awareness myths",
        parse_error_message="Failed to parse generated myths.",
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

