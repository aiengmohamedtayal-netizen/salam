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
    assert d_body["model_info"]["name"] == "arabic-text-svc-calibrated"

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

