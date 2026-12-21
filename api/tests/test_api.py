import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.main import app


def test_health_is_available(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readiness_refuses_missing_model(client, monkeypatch):
    monkeypatch.setattr("salam_nlp.assessment.service.get_assessment_service", lambda: None)
    response = client.get("/ready")
    assert response.status_code == 503
    assert response.json()["reason"] == "MODEL_ARTIFACT_UNAVAILABLE"


def test_readiness_reports_ready_when_model_loaded(client):
    response = client.get("/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["models"]["text_assessment"] is True
    assert body["device"] in ("cpu", "cuda")


def test_analysis_does_not_fabricate_a_prediction_without_model(client, monkeypatch):
    from conftest import register_user

    monkeypatch.setattr("salam_nlp.assessment.service.get_assessment_service", lambda: None)
    csrf = register_user(client)
    response = client.post(
        "/api/v1/analysis/text",
        json={"text": "أشعر بالضغط وأحاول تنظيم يومي والتواصل مع أصدقائي", "language": "ar"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "MODEL_UNAVAILABLE"
    assert "أشعر بالضغط" not in response.text


def test_analysis_runs_real_arabic_text_inference(client):
    from conftest import register_user

    csrf = register_user(client, "inference@example.com")
    distress = client.post(
        "/api/v1/analysis/text",
        json={
            "text": "بقالي فترة حاسس بضغط كبير جداً في الشغل ومبقتش أعرف أنام كويس. بصحى مهدود ومش قادر أركز، وبحس إني مخنوق وعايز أبعد عن الناس كلها.",
            "language": "ar",
            "answers": {"q_sleep": "exhausted", "q_energy": "low_energy", "q_social": "withdrawn"},
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert distress.status_code == 200, distress.text
    d_body = distress.json()
    assert d_body["status"] == "ok"
    assert d_body["indicator_level"] in ("moderate", "elevated")
    assert d_body["guided_level"] in ("attention", "elevated")
    assert 0.5 < d_body["distress_probability"] <= 1.0
    assert len(d_body["influenced_spans"]) > 0
    assert len(d_body["factors"]) > 0
    assert d_body["guidance"]["summary"]
    assert d_body["model_info"]["name"] in ("arabic-text-svc-calibrated", "arabic-text-e5-small-v1")

    balanced = client.post(
        "/api/v1/analysis/text",
        json={
            "text": "اليوم كان جميل جدا وشعرت بالسعادة والهدوء والراحة مع عائلتي وأصدقائي والحمد لله",
            "language": "ar",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert balanced.status_code == 200, balanced.text
    b_body = balanced.json()
    assert b_body["status"] == "ok"
    assert b_body["indicator_level"] in ("minimal", "low")
    assert b_body["guided_level"] == "low"
    assert 0.0 <= b_body["distress_probability"] < 0.5

    english_oos = client.post(
        "/api/v1/analysis/text",
        json={"text": "I feel anxious and tired today because of work pressure.", "language": "en"},
        headers={"X-CSRF-Token": csrf},
    )
    assert english_oos.status_code == 200
    assert english_oos.json()["status"] == "out_of_scope"


def test_multimodal_endpoint_handles_text_features_and_raw_media_honestly(client):
    from conftest import register_user

    csrf = register_user(client, "mm@example.com")

    # 1. Raw image-only without text or pre-extracted 49-d features is rejected honestly
    raw_img = client.post(
        "/api/v1/analysis/multimodal",
        json={"text": "", "modality": "imageOnly", "language": "ar"},
        headers={"X-CSRF-Token": csrf},
    )
    assert raw_img.status_code == 422
    assert raw_img.json()["error"]["code"] == "RAW_MEDIA_PREPROCESSING_UNAVAILABLE"

    # 2. Text + image without raw image encoder processes text and reports unprocessed image honestly
    text_plus_img = client.post(
        "/api/v1/analysis/multimodal",
        json={
            "text": "أشعر بحزن شديد وإرهاق مستمر ولا أستطيع النوم منذ أسابيع",
            "modality": "multimodal",
            "language": "ar",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert text_plus_img.status_code == 200, text_plus_img.text
    mm_body = text_plus_img.json()
    assert mm_body["status"] == "ok"
    assert mm_body["analyzedModalities"] == ["text"]
    assert mm_body["unprocessedModalities"] == ["image"]
    assert mm_body["visualNote"]
    assert len(mm_body["linguisticSignals"]) > 0

    # 3. Pre-extracted 49-d visual & 1024-d acoustic feature sequences execute real PyTorch encoders
    vis_seq = [[0.0] * 49 for _ in range(3)]
    aco_seq = [[0.0] * 1024 for _ in range(3)]
    feat_res = client.post(
        "/api/v1/analysis/multimodal",
        json={
            "text": "أشعر بحزن شديد وإرهاق مستمر ولا أستطيع النوم",
            "modality": "triModal",
            "language": "en",
            "visual_features": vis_seq,
            "acoustic_features": aco_seq,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert feat_res.status_code == 200, feat_res.text
    f_body = feat_res.json()
    assert f_body["analyzedModalities"] == ["text", "visual_features", "acoustic_features"]
    assert f_body["unprocessedModalities"] == []
    assert "visual_head_prob" in f_body["trimodalInfo"]["trimodal_outputs"]
    assert "acoustic_head_prob" in f_body["trimodalInfo"]["trimodal_outputs"]
    assert "fusion_prob" in f_body["trimodalInfo"]["trimodal_outputs"]


def test_validation_errors_do_not_echo_input(client):
    from conftest import register_user

    csrf = register_user(client)
    secret = "private reflection text 123"
    response = client.post("/api/v1/analysis/text", json={"text": secret, "unexpected": "value"}, headers={"X-CSRF-Token": csrf})
    assert response.status_code == 422
    assert secret not in response.text
    assert "INVALID_REQUEST" in response.text


def test_short_text_is_abstained_without_an_estimate(client):
    from conftest import register_user

    csrf = register_user(client)
    response = client.post("/api/v1/analysis/text", json={"text": "كلمتين فقط", "language": "ar"}, headers={"X-CSRF-Token": csrf})
    assert response.status_code == 200
    assert response.json()["status"] == "insufficient_input"


def test_checked_in_openapi_contract_matches_application():
    contract_path = Path(__file__).resolve().parents[2] / "contracts" / "openapi.json"
    assert json.loads(contract_path.read_text(encoding="utf-8")) == app.openapi()


def test_production_configuration_rejects_http_origins():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, env="production")


def test_environment_must_be_selected(monkeypatch):
    monkeypatch.delenv("AMAL_ENV", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_production_configuration_accepts_https_origins():
    settings = Settings(
        _env_file=None,
        env="production",
        allowed_origins="https://amal.example",
        frontend_url="https://amal.example",
    )
    assert settings.env == "production"


def test_sovereign_endpoints_return_503_when_api_key_unconfigured(client, monkeypatch):
    monkeypatch.setattr("app.main.settings.sovereign_api_key", "")
    assert client.post("/api/v1/assistant/messages", json={"message": "مرحبا", "language": "ar"}).status_code == 503
    assert client.post("/api/v1/tips/generate", json={"count": 2}).status_code == 503
    assert client.post("/api/v1/awareness/articles/generate").status_code == 503
    assert client.post("/api/v1/awareness/myths/generate").status_code == 503


def test_tips_generate_proxies_sanitizes_and_handles_parse_error(client, monkeypatch):
    monkeypatch.setattr("app.main.settings.sovereign_api_key", "test-key-only")

    async def fake_tips_completion(*args, **kwargs):
        return (
            '```json\n'
            '['
            '{"category":"تنفس","categoryEn":"Breathing","title":"هدوء","titleEn":"Calm",'
            '"quote":"تنفس","quoteEn":"Breathe","body":"شرح","bodyEn":"Insight",'
            '"exercise":"دقيقة","exerciseEn":"1 min","iconName":"wind","theme":"teal"},'
            '{"title":"ثانٍ","iconName":"invalid-icon","theme":"invalid-theme"}'
            ']\n'
            '```',
            None,
        )

    monkeypatch.setattr("app.main._request_sovereign_completion", fake_tips_completion)
    response = client.post("/api/v1/tips/generate", json={"count": 2})
    assert response.status_code == 200
    tips = response.json()["tips"]
    assert len(tips) == 2
    assert tips[0]["iconName"] == "wind"
    assert tips[0]["theme"] == "teal"
    assert tips[0]["isAiGenerated"] is True
    assert tips[1]["iconName"] == "sparkles"
    assert tips[1]["theme"] == "purple"

    async def fake_invalid_tips(*args, **kwargs):
        return "not json at all", None

    monkeypatch.setattr("app.main._request_sovereign_completion", fake_invalid_tips)
    bad = client.post("/api/v1/tips/generate", json={"count": 1})
    assert bad.status_code == 502
    assert bad.json()["error"]["code"] == "PARSE_ERROR"


def test_sovereign_upstream_error_handling(client, monkeypatch):
    monkeypatch.setattr("app.main.settings.sovereign_api_key", "test-key-only")

    class FakeResponse:
        def __init__(self, status_code, payload=None):
            self.status_code = status_code
            self._payload = payload or {}

        def json(self):
            return self._payload

    def make_client(factory):
        class FakeAsyncClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            async def post(self, *args, **kwargs):
                return factory()

        return FakeAsyncClient

    monkeypatch.setattr("app.main.httpx.AsyncClient", make_client(lambda: FakeResponse(502)))
    err_res = client.post("/api/v1/assistant/messages", json={"message": "مرحبا", "language": "ar"})
    assert err_res.status_code == 502
    assert err_res.json()["error"]["code"] == "UPSTREAM_ERROR"

    monkeypatch.setattr("app.main.httpx.AsyncClient", make_client(lambda: FakeResponse(200, {"choices": []})))
    empty_res = client.post("/api/v1/tips/generate", json={"count": 1})
    assert empty_res.status_code == 502
    assert empty_res.json()["error"]["code"] == "UPSTREAM_EMPTY"

    def raise_error():
        raise RuntimeError("upstream connection failed")

    monkeypatch.setattr("app.main.httpx.AsyncClient", make_client(raise_error))
    exc_res = client.post("/api/v1/awareness/articles/generate")
    assert exc_res.status_code == 500
    assert exc_res.json()["error"]["code"] == "GENERATION_FAILED"


def test_awareness_endpoints_return_502_on_invalid_json(client, monkeypatch):
    monkeypatch.setattr("app.main.settings.sovereign_api_key", "test-key-only")

    async def fake_bad_completion(*args, **kwargs):
        return '{"incomplete": true}', None

    monkeypatch.setattr("app.main._request_sovereign_completion", fake_bad_completion)
    article_res = client.post("/api/v1/awareness/articles/generate")
    assert article_res.status_code == 502
    assert article_res.json()["error"]["code"] == "PARSE_ERROR"

    myths_res = client.post("/api/v1/awareness/myths/generate")
    assert myths_res.status_code == 502
    assert myths_res.json()["error"]["code"] == "PARSE_ERROR"


def test_awareness_generation_endpoints_proxy_and_sanitize(client, monkeypatch):
    monkeypatch.setattr("app.main.settings.sovereign_api_key", "test-key-only")

    async def fake_article_completion(*args, **kwargs):
        return (
            '{"title":"عنوان","titleEn":"Title","category":"وعي","categoryEn":"Awareness",'
            '"readTime":"3 دقائق","readTimeEn":"3 min read","summary":"ملخص","summaryEn":"Summary",'
            '"content":"محتوى مفيد","contentEn":"Helpful content"}',
            None,
        )

    monkeypatch.setattr("app.main._request_sovereign_completion", fake_article_completion)
    article_res = client.post("/api/v1/awareness/articles/generate")
    assert article_res.status_code == 200
    article = article_res.json()["article"]
    assert article["title"] == "عنوان"
    assert article["titleEn"] == "Title"
    assert article["isAiGenerated"] is True

    async def fake_myths_completion(*args, **kwargs):
        return (
            '[{"myth":"خرافة","mythEn":"Myth","fact":"حقيقة","factEn":"Fact"}]',
            None,
        )

    monkeypatch.setattr("app.main._request_sovereign_completion", fake_myths_completion)
    myths_res = client.post("/api/v1/awareness/myths/generate")
    assert myths_res.status_code == 200
    myths = myths_res.json()["myths"]
    assert len(myths) == 1
    assert myths[0]["myth"] == "خرافة"
    assert myths[0]["factEn"] == "Fact"


def test_tips_generate_handles_think_tags_and_wrapped_json_objects(client, monkeypatch):
    monkeypatch.setattr("app.main.settings.sovereign_api_key", "test-key-only")

    async def fake_wrapped_with_think(*args, **kwargs):
        return (
            '<think>Considering [1, 2] and {"draft": "ignore"}</think>\n'
            'Here is your JSON:\n'
            '```json\n'
            '{"tips": [{"title": "تنفس واعٍ", "iconName": "wind", "theme": "teal"}]}\n'
            '```\n'
            'Hope that helps!',
            None,
        )

    monkeypatch.setattr("app.main._request_sovereign_completion", fake_wrapped_with_think)
    res = client.post("/api/v1/tips/generate", json={"count": 1})
    assert res.status_code == 200
    tips = res.json()["tips"]
    assert len(tips) == 1
    assert tips[0]["title"] == "تنفس واعٍ"
    assert tips[0]["iconName"] == "wind"
    assert tips[0]["theme"] == "teal"


def test_assistant_strips_think_tags_from_completion(client, monkeypatch):
    monkeypatch.setattr("app.main.settings.sovereign_api_key", "test-key-only")

    class FakeResponse:
        status_code = 200

        def json(self):
            return {
                "choices": [
                    {
                        "message": {
                            "content": "<think>internal reasoning</think>\nأهلاً بك، أنا هنا للمساعدة."
                        }
                    }
                ]
            }

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, *args, **kwargs):
            return FakeResponse()

    monkeypatch.setattr("app.main.httpx.AsyncClient", FakeAsyncClient)
    res = client.post("/api/v1/assistant/messages", json={"message": "مرحبا", "language": "ar"})
    assert res.status_code == 200
    assert res.json()["text"] == "أهلاً بك، أنا هنا للمساعدة."


def test_tips_generate_repairs_trailing_commas_and_retries_once_on_parse_failure(client, monkeypatch):
    monkeypatch.setattr("app.main.settings.sovereign_api_key", "test-key-only")
    calls = {"n": 0}

    async def flaky_then_trailing_comma(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            return "incomplete reasoning prose without json", None
        return '[{"title": "هدوء نفسي", "iconName": "wind", "theme": "teal",},]', None

    monkeypatch.setattr("app.main._request_sovereign_completion", flaky_then_trailing_comma)
    res = client.post("/api/v1/tips/generate", json={"count": 1})
    assert res.status_code == 200
    assert calls["n"] == 2
    assert res.json()["tips"][0]["title"] == "هدوء نفسي"


def test_system_overview_returns_real_sqlite_counts_and_eval_benchmarks(client):
    from conftest import register_user
    from app.auth import save_image_analysis, save_video_analysis

    initial = client.get("/api/v1/system/overview")
    assert initial.status_code == 200, initial.text
    body = initial.json()
    assert body["live_data"] is True
    assert body["runtime"]["models_total"] == 7
    assert body["runtime"]["models"]["text_assessment"] is True
    assert body["usage"]["total_analyses"] == 0
    assert body["usage"]["mean_media_processing_ms"] is None
    assert body["usage"]["media_latency_samples"] == 0

    # Real checked-in benchmarks & loaded specs from artifacts on disk
    bench = body["benchmarks"]
    assert bench["text_vocab_terms"] == 12401
    assert bench["radar_evidence_items"] == 32
    assert bench["text_assessment"]["vocab_terms"] == 12401
    assert bench["text_assessment"]["svd_components"] == 256
    assert bench["text_assessment"]["cv_folds"] == 3
    assert bench["text_assessment"]["eval_report_available"] is True
    assert bench["text_assessment"]["accuracy"] == 0.8461
    assert bench["text_assessment"]["macro_f1"] == 0.8459
    assert bench["text_assessment"]["test_samples"] == 1553
    assert bench["image_analysis"]["classes"] == 7
    assert bench["image_analysis"]["ocr_languages"] == ["ar", "en"]
    assert bench["image_analysis"]["accuracy"] == 0.7116
    assert bench["image_analysis"]["eval_report_available"] is True
    assert bench["video_affect"]["accuracy"] == 0.75
    assert bench["video_affect"]["test_clips"] == 320
    assert bench["video_affect"]["research_non_commercial"] is True
    assert bench["video_affect"]["not_depression_detector"] is True
    assert round(bench["voice_emotion"]["accuracy"], 4) == 0.8901
    assert bench["voice_emotion"]["clean_rows"] == 3813

    # Record real user analyses and verify live SQLite aggregation updates
    csrf = register_user(client, "overview@example.com")
    me = client.get("/api/v1/auth/me").json()["user"]
    client.post(
        "/api/v1/analysis/text",
        json={"text": "أشعر اليوم بهدوء وتركيز جيد في عملي مع عائلتي", "language": "ar"},
        headers={"X-CSRF-Token": csrf},
    )
    save_image_analysis(
        me["id"],
        "req-img-1",
        "photo.png",
        "ar",
        {"status": "ok", "facial_analysis": {"face_count": 1, "faces": [{"expression": "happy"}]}, "ocr_analysis": {}, "processing_ms": 420},
    )
    save_video_analysis(
        me["id"],
        "req-vid-1",
        "clip.mp4",
        "ar",
        {"status": "ok", "video_info": {"duration_sec": 3.0}, "visual_analysis": {"sampled_frames": 16, "dominant_expression": "happy"}, "audio_analysis": {}, "ocr_analysis": {}, "processing_ms": 1580},
    )

    updated = client.get("/api/v1/system/overview").json()
    assert updated["usage"]["total_analyses"] == 3
    assert updated["usage"]["by_modality"] == {"text": 1, "voice": 0, "image": 1, "video": 1}
    assert updated["usage"]["media_latency_samples"] == 2
    assert updated["usage"]["mean_image_processing_ms"] == 420
    assert updated["usage"]["mean_video_processing_ms"] == 1580
    assert updated["usage"]["mean_media_processing_ms"] == 1000


def test_system_overview_reads_optional_text_eval_json_when_present():
    from app.main import _read_checked_in_benchmarks
    from salam_nlp.assessment.service import get_assessment_service
    from salam_nlp.video.affect_service import get_video_affect_service

    bench = _read_checked_in_benchmarks(get_assessment_service(), get_video_affect_service(), None)
    assert bench["text_assessment"]["eval_report_available"] is True
    assert bench["text_assessment"]["accuracy"] == 0.8461
    assert bench["text_assessment"]["macro_f1"] == 0.8459
    assert bench["text_assessment"]["test_samples"] == 1553


def test_analyze_multimodal_runs_text_bundle_predict_only_once():
    import numpy as np
    from salam_nlp.assessment.service import AssessmentModelService

    calls = {"n": 0}

    class FakeBundle:
        def predict(self, normalized_text):
            calls["n"] += 1
            return {
                "distress_prob": 0.72,
                "stable_prob": 0.28,
                "matched_tokens": 5,
                "svd_vector": np.zeros((1, 256), dtype=np.float32),
                "attributions": [("ضغط", 0.4), ("إرهاق", 0.3)],
                "is_semantic": True,
                "model_name": "arabic-text-e5-small-v1",
            }

    class FakeTriModal:
        device = "cpu"

        def predict_from_svd(self, svd_vector):
            return {"text_head_prob": 0.65, "fusion_prob": 0.65}

        def predict_from_features(self, svd_vector=None, visual_features=None, acoustic_features=None):
            return {"text_head_prob": 0.65, "fusion_prob": 0.65}

    svc = AssessmentModelService(text_bundle=FakeBundle(), trimodal_model=FakeTriModal())
    out = svc.analyze_multimodal(
        text="أشعر بضغط وإرهاق شديد هذه الفترة في العمل",
        modality="multimodal",
        language="ar",
    )
    assert out["status"] == "ok"
    assert calls["n"] == 1


def test_assessment_bundle_reuses_shared_encoder_when_provided(monkeypatch):
    from threading import Lock
    from salam_nlp.assessment.model import ArabicTextBundleModel

    bundle_path = (
        Path(__file__).resolve().parents[2]
        / "colab_outputs-20261202T132502Z-1-001"
        / "colab_outputs"
        / "arabic_text_cpu_bundle.joblib"
    )
    if not bundle_path.is_file():
        pytest.skip("Production arabic_text_cpu_bundle.joblib not present")

    sentinel = object()
    shared_lock = Lock()

    def fail_if_reloaded(*args, **kwargs):
        raise AssertionError("SentenceTransformer must not be reloaded when shared_encoder is supplied")

    monkeypatch.setattr("sentence_transformers.SentenceTransformer", fail_if_reloaded)
    model = ArabicTextBundleModel(
        bundle_path,
        shared_encoder=sentinel,
        infer_lock=shared_lock,
        shared_encoder_name="intfloat/multilingual-e5-small",
    )
    assert model.semantic_encoder is sentinel
    assert model._infer_lock is shared_lock

    # Mismatched shared_encoder_name must NOT attach the wrong encoder sentinel
    loaded_fallback = []

    class DummyEncoder:
        def __init__(self, name, **kwargs):
            loaded_fallback.append(name)

    monkeypatch.setattr("sentence_transformers.SentenceTransformer", DummyEncoder)
    model_mismatch = ArabicTextBundleModel(
        bundle_path,
        shared_encoder=sentinel,
        infer_lock=shared_lock,
        shared_encoder_name="some-other/model",
    )
    assert model_mismatch.semantic_encoder is not sentinel
    assert model_mismatch._infer_lock is not shared_lock
    assert loaded_fallback == ["intfloat/multilingual-e5-small"]


def test_safe_display_filename_strips_paths_and_control_chars():
    from app.main import _safe_display_filename

    assert _safe_display_filename("../../etc/passwd.png") == "passwd.png"
    assert _safe_display_filename("C:\\Users\\alice\\clip.mp4") == "clip.mp4"
    assert _safe_display_filename("bad\x00name.wav") == "badname.wav"
    assert _safe_display_filename("..") is None
    assert _safe_display_filename("") is None
    assert _safe_display_filename(None) is None


def test_google_oauth_callback_requires_nonce_cookie_in_production(client, monkeypatch):
    from app.auth import save_oauth_state

    monkeypatch.setattr("app.main.settings.env", "production")
    monkeypatch.setattr("app.main.settings.frontend_url", "https://amal.example")
    monkeypatch.setattr("app.main.settings.google_client_id", "test-client-id")
    monkeypatch.setattr("app.main.settings.google_client_secret", "test-client-secret")
    monkeypatch.setattr("app.main.settings.google_redirect_uri", "https://amal.example/api/v1/auth/google/callback")

    save_oauth_state(
        "state-123",
        "nonce-123",
        "/ar/assessment",
        "/ar/login",
        "https://amal.example",
        "https://amal.example/api/v1/auth/google/callback",
    )

    class FakeTokenResp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"id_token": "fake-token"}

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, *args, **kwargs):
            return FakeTokenResp()

    monkeypatch.setattr("app.main.httpx.AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(
        "google.oauth2.id_token.verify_oauth2_token",
        lambda tok, req, cid: {
            "sub": "google-sub-1",
            "email": "user@example.com",
            "email_verified": True,
            "nonce": "nonce-123",
            "name": "Test User",
        },
    )

    # Only set state cookie (omit amal_google_nonce) -> production must reject with GOOGLE_IDENTITY_INVALID
    client.cookies.set("amal_google_state", "state-123")
    res = client.get("/api/v1/auth/google/callback?code=abc&state=state-123", follow_redirects=False)
    assert res.status_code == 303
    assert "auth_error=GOOGLE_IDENTITY_INVALID" in res.headers["location"]


def test_assistant_never_leaks_reasoning_content_when_content_is_empty(client, monkeypatch):
    monkeypatch.setattr("app.main.settings.sovereign_api_key", "test-key")

    class FakeResp:
        status_code = 200

        def json(self):
            return {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "reasoning_content": "Internal secret reasoning monologue",
                        }
                    }
                ]
            }

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, *args, **kwargs):
            return FakeResp()

    monkeypatch.setattr("app.main.httpx.AsyncClient", FakeAsyncClient)
    res = client.post("/api/v1/assistant/messages", json={"message": "مرحبا", "language": "ar"})
    assert res.status_code == 502
    assert "Internal secret reasoning" not in res.text
    assert res.json()["error"]["code"] == "UPSTREAM_EMPTY"

