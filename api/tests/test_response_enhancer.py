from __future__ import annotations

import logging
from pathlib import Path

from conftest import register_user


def test_text_analysis_uses_sovereign_enhancement_and_preserves_ml_scores(client, monkeypatch):
    monkeypatch.setattr("app.main.settings.sovereign_api_key", "test-key-only")

    captured_messages = []

    async def fake_completion(messages, request_id, *, timeout=45.0, temperature=None):
        captured_messages.append(messages)
        return (
            '<think>Drafting empathetic guidance</think>\n'
            '{'
            '"summaryAr": "نقدّر مشاركتك لما تمر به من ضغط في العمل وصعوبة في النوم، وتشير المؤشرات الأولية إلى حاجة لطيفة للراحة والدعم.",'
            '"summaryEn": "Thank you for sharing your work pressure and sleep strain; early indicators point to a need for rest and support.",'
            '"recommendations": ['
            '{"titleAr": "روتين تهدئة مسائي", "titleEn": "Evening Wind-Down", "textAr": "خصص 15 دقيقة قبل النوم للتنفس البطيء.", "textEn": "Take 15 minutes before sleep for slow breathing."},'
            '{"titleAr": "تقسيم ضغوط العمل", "titleEn": "Break Work Load", "textAr": "جزّئ المهام الصعبة إلى خطوات صغيرة.", "textEn": "Split demanding tasks into small steps."},'
            '{"titleAr": "التواصل مع الدعم", "titleEn": "Reach Support", "textAr": "شارك ما تشعر به مع شخص موثوق أو اتصل بالخط 16328.", "textEn": "Share with a trusted person or call 16328."}'
            ']'
            '}',
            None,
        )

    monkeypatch.setattr("app.main._request_sovereign_completion", fake_completion)
    csrf = register_user(client, "ai-text@example.com")
    res = client.post(
        "/api/v1/analysis/text",
        json={
            "text": "بقالي فترة حاسس بضغط كبير في الشغل ومبقتش أعرف أنام كويس وبصحى مهدود ومخنوق",
            "language": "ar",
            "answers": {"q_sleep": "exhausted", "q_duration": "weeks"},
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "ok"
    assert body["ai_enhanced"] is True
    assert "ضغط في العمل" in body["guidance"]["summaryAr"]
    assert "work pressure" in body["guidance"]["summaryEn"]
    assert body["guidance"]["summary"] == body["guidance"]["summaryAr"]
    assert len(body["guidance"]["recommendations"]) == 3
    assert body["guidance"]["recommendations"][0]["titleAr"] == "روتين تهدئة مسائي"
    assert body["indicator_level"] in ("moderate", "elevated")
    assert len(captured_messages) == 1
    assert "منذ عدة أسابيع" in captured_messages[0][1]["content"]


def test_text_analysis_falls_back_cleanly_when_sovereign_fails_or_unconfigured(client, monkeypatch):
    csrf = register_user(client, "ai-fallback@example.com")
    payload = {
        "text": "بقالي فترة حاسس بضغط كبير في الشغل ومبقتش أعرف أنام كويس وبصحى مهدود ومخنوق",
        "language": "ar",
    }

    # Case 1: unconfigured key -> deterministic fallback
    monkeypatch.setattr("app.main.settings.sovereign_api_key", "")
    r1 = client.post("/api/v1/analysis/text", json=payload, headers={"X-CSRF-Token": csrf})
    assert r1.status_code == 200
    b1 = r1.json()
    assert b1["status"] == "ok"
    assert b1["ai_enhanced"] is False
    assert b1["guidance"]["summary"]
    assert len(b1["guidance"]["recommendations"]) == 3

    # Case 2: configured key but invalid LLM output -> deterministic fallback (no 502/500!)
    monkeypatch.setattr("app.main.settings.sovereign_api_key", "test-key-only")

    async def broken_completion(*args, **kwargs):
        return "not valid json", None

    monkeypatch.setattr("app.main._request_sovereign_completion", broken_completion)
    r2 = client.post("/api/v1/analysis/text", json=payload, headers={"X-CSRF-Token": csrf})
    assert r2.status_code == 200
    b2 = r2.json()
    assert b2["status"] == "ok"
    assert b2["ai_enhanced"] is False
    assert b2["guidance"]["summary"] == b1["guidance"]["summary"]


def test_voice_and_image_endpoints_attach_ai_guidance_safely(client, monkeypatch):
    from test_image_api import _FakeImageService, _make_image_bytes
    from test_voice_api import _make_fake_service, _make_wav_bytes, _ok_raw_payload

    monkeypatch.setattr("app.main.settings.sovereign_api_key", "test-key-only")

    async def fake_completion(messages, request_id, *, timeout=45.0, temperature=None):
        user_msg = messages[1]["content"]
        assert "stress_experimental" not in user_msg
        return (
            '{'
            '"summaryAr": "تم تلخيص المؤشرات بشكل استرشادي واضح غير تشخيصي.",'
            '"summaryEn": "Exploratory indicators were summarized clearly without clinical diagnosis.",'
            '"recommendations": ['
            '{"titleAr": "استراحة قصيرة", "titleEn": "Short Break", "textAr": "خذ بضع دقائق للتنفس.", "textEn": "Take a few minutes to breathe."}'
            ']'
            '}',
            None,
        )

    monkeypatch.setattr("app.main._request_sovereign_completion", fake_completion)

    voice_svc, _ = _make_fake_service(_ok_raw_payload())
    monkeypatch.setattr("salam_nlp.voice.service.get_voice_service", lambda: voice_svc)

    image_svc = _FakeImageService()
    monkeypatch.setattr("salam_nlp.image.service.get_image_service", lambda: image_svc)

    csrf = register_user(client, "ai-media@example.com")

    v_res = client.post(
        "/api/v1/analysis/voice",
        files={"audio": ("clip.wav", _make_wav_bytes(), "audio/wav")},
        headers={"X-CSRF-Token": csrf},
    )
    assert v_res.status_code == 200, v_res.text
    v_body = v_res.json()
    assert v_body["ai_enhanced"] is True
    assert v_body["guidance"]["summaryAr"]
    assert len(v_body["guidance"]["recommendations"]) == 1
    assert "stress_experimental" not in v_res.text

    i_res = client.post(
        "/api/v1/analysis/image",
        files={"image": ("face.png", _make_image_bytes("PNG"), "image/png")},
        data={"language": "en"},
        headers={"X-CSRF-Token": csrf},
    )
    assert i_res.status_code == 200, i_res.text
    i_body = i_res.json()
    assert i_body["ai_enhanced"] is True
    assert i_body["guidance"]["summary"] == i_body["guidance"]["summaryEn"]


def test_multimodal_and_synthesize_endpoints_with_ai(client, monkeypatch):
    monkeypatch.setattr("app.main.settings.sovereign_api_key", "test-key-only")

    async def fake_completion(messages, request_id, *, timeout=45.0, temperature=None):
        return (
            '{'
            '"summaryAr": "ملخص متعدد الوسائط متكامل ومطمئن.",'
            '"summaryEn": "Cohesive multimodal synthesis summary.",'
            '"crossModalNoteAr": "تتسق النبرة اللغوية مع المؤشرات الصوتية المرصودة.",'
            '"crossModalNoteEn": "Linguistic tone aligns with observed vocal cues.",'
            '"recommendations": ['
            '{"titleAr": "تنظيم اليوم", "titleEn": "Organize Day", "textAr": "رتّب أولوياتك بهدوء.", "textEn": "Prioritize calmly."}'
            ']'
            '}',
            None,
        )

    monkeypatch.setattr("app.main._request_sovereign_completion", fake_completion)
    csrf = register_user(client, "ai-mm@example.com")

    mm = client.post(
        "/api/v1/analysis/multimodal",
        json={
            "text": "أشعر بحزن شديد وإرهاق مستمر ولا أستطيع النوم منذ أسابيع",
            "modality": "multimodal",
            "language": "ar",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert mm.status_code == 200, mm.text
    mm_body = mm.json()
    assert mm_body["ai_enhanced"] is True
    assert mm_body["summaryAr"] == "ملخص متعدد الوسائط متكامل ومطمئن."
    assert len(mm_body["recommendations"]) == 1

    synth = client.post(
        "/api/v1/analysis/multimodal/synthesize",
        json={
            "modality": "triModal",
            "language": "en",
            "text": "أشعر بحزن شديد وإرهاق مستمر",
            "text_result": mm_body,
            "voice_result": {"status": "ok", "label": "calm", "confidence": 0.72},
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert synth.status_code == 200, synth.text
    s_body = synth.json()
    assert s_body["ai_enhanced"] is True
    assert s_body["summary"] == "Cohesive multimodal synthesis summary."
    assert s_body["crossModalNoteEn"] == "Linguistic tone aligns with observed vocal cues."


def test_radar_claims_uses_ai_grounded_in_evidence_and_never_logs_claim(client, monkeypatch, caplog):
    monkeypatch.setattr("app.main.settings.sovereign_api_key", "test-key-only")

    async def fake_completion(messages, request_id, *, timeout=45.0, temperature=None):
        return (
            '{'
            '"explanation": "توضيح مستند إلى الدليل: الخط الساخن 16328 خدمة رسمية مجانية من وزارة الصحة المصرية.",'
            '"explanationEn": "Evidence-grounded explanation: Hotline 16328 is an official free service from Egypt MoH.",'
            '"verificationTips": ["تحقق من الرقم عبر موقع وزارة الصحة الرسمي"],'
            '"verificationTipsEn": ["Confirm the number via the official Ministry of Health portal"]'
            '}',
            None,
        )

    monkeypatch.setattr("app.main._request_sovereign_completion", fake_completion)

    secret_claim = (
        "توفر وزارة الصحة المصرية والأمانة العامة للصحة النفسية خطاً ساخناً مجانياً "
        "برقم 16328 للاستشارات والدعم النفسي PRIVATE_CLAIM_TOKEN_42."
    )
    with caplog.at_level(logging.DEBUG, logger="amal"):
        r = client.post("/api/v1/analysis/claims", json={"text": secret_claim, "language": "ar"})

    assert "PRIVATE_CLAIM_TOKEN_42" not in caplog.text
    if r.status_code == 503:
        return
    assert r.status_code == 200, r.text
    body = r.json()
    assert "_evidence_context" not in body
    assert body["ai_enhanced"] is True
    assert "16328" in body["explanation"]
    assert len(body["verificationTips"]) == 1
    assert Path(r.request.url.path).name == "claims"


def test_radar_out_of_kb_claim_gets_sovereign_answer_with_retry_and_preserves_abstention(monkeypatch, caplog):
    import asyncio
    from app.response_enhancer import enhance_radar_claim_response

    monkeypatch.setattr("app.main.settings.sovereign_api_key", "test-key-only")
    monkeypatch.setattr("app.main.settings.sovereign_model", "SovereignEG/Qwen3.8-27B-FP8")

    attempts = {"count": 0}
    secret_claim = "شرب العصير السحري SECRET_RADAR_XYZ يعالج الاكتئاب الحاد في يومين"

    async def flaky_then_valid_completion(messages, request_id, *, timeout=45.0, temperature=None):
        attempts["count"] += 1
        assert timeout >= 45.0
        if attempts["count"] == 1:
            return "not valid json", None
        return (
            '{'
            '"aiStance": "misleading",'
            '"explanation": "لا يوجد دليل علمي موثوق يدعم علاج الاكتئاب الحاد بمشروبات أو وصفات سريعة خلال يومين؛ يعتمد التعافي على التقييم الطبي المتخصص.",'
            '"explanationEn": "No credible scientific evidence supports curing severe depression in two days with drinks; recovery relies on qualified medical care.",'
            '"verificationTips": ["تحقق من إرشادات منظمة الصحة العالمية", "استشر طبيباً نفسياً مرخصاً"],'
            '"verificationTipsEn": ["Check WHO clinical guidance", "Consult a licensed psychiatrist"]'
            '}',
            None,
        )

    base_result = {
        "api_status": "abstained",
        "status": "needs_verification",
        "confidence": "أولي",
        "confidenceEn": "Preliminary",
        "indicators": ["وعود علاجية مبالغ فيها"],
        "indicatorsEn": ["Exaggerated cure promise"],
        "explanation": "لم يتم العثور على أدلة كافية.",
        "explanationEn": "Insufficient local evidence.",
        "matchedEvidence": None,
        "sources": [],
    }

    with caplog.at_level(logging.DEBUG, logger="amal"):
        out = asyncio.run(
            enhance_radar_claim_response(
                dict(base_result),
                claim_text=secret_claim,
                evidence_context=[],
                language="ar",
                request_id="req-radar-oov",
                completion_fn=flaky_then_valid_completion,
            )
        )

    assert attempts["count"] == 2
    assert out["ai_enhanced"] is True
    assert out["api_status"] == "abstained"
    assert out["status"] == "needs_verification"
    assert out["ai_stance"] == "misleading"
    assert out["ai_model"] == "SovereignEG/Qwen3.8-27B-FP8"
    assert "لا يوجد دليل علمي" in out["explanation"]
    assert len(out["verificationTips"]) == 2
    assert secret_claim not in caplog.text


def test_radar_nli_verdict_locks_ai_stance_and_fails_open_when_unconfigured(monkeypatch):
    import asyncio
    from app.response_enhancer import enhance_radar_claim_response

    monkeypatch.setattr("app.main.settings.sovereign_api_key", "test-key-only")

    async def mismatched_stance_completion(messages, request_id, *, timeout=45.0, temperature=None):
        return (
            '{'
            '"aiStance": "misleading",'
            '"explanation": "الادعاء يتوافق مع إرشادات الخط الساخن 16328 للأمانة العامة للصحة النفسية.",'
            '"explanationEn": "The claim aligns with the official 16328 mental health hotline guidance.",'
            '"verificationTips": ["تحقق من موقع وزارة الصحة"],'
            '"verificationTipsEn": ["Verify via the Ministry of Health portal"]'
            '}',
            None,
        )

    verified_base = {
        "api_status": "ok",
        "status": "verified",
        "confidence": "مرتفع",
        "confidenceEn": "High",
        "indicators": [],
        "indicatorsEn": [],
        "explanation": "الادعاء يتوافق مع الأدلة.",
        "explanationEn": "Claim aligns with evidence.",
        "matchedEvidence": {"id": "EV-006", "source": "وزارة الصحة المصرية"},
        "sources": [{"name": "وزارة الصحة المصرية"}],
    }

    out = asyncio.run(
        enhance_radar_claim_response(
            dict(verified_base),
            claim_text="الخط الساخن 16328 مجاني للدعم النفسي",
            evidence_context=[{"id": "EV-006", "source": "وزارة الصحة المصرية", "text": "الخط الساخن 16328 مجاني", "sim": 0.91, "entail": 0.94, "contra": 0.01}],
            language="ar",
            request_id="req-radar-verified",
            completion_fn=mismatched_stance_completion,
        )
    )
    assert out["ai_enhanced"] is True
    assert out["status"] == "verified"
    assert out["ai_stance"] == "supported"

    monkeypatch.setattr("app.main.settings.sovereign_api_key", "")
    fallback_out = asyncio.run(
        enhance_radar_claim_response(
            dict(verified_base),
            claim_text="الخط الساخن 16328 مجاني للدعم النفسي",
            evidence_context=[],
            language="ar",
            request_id="req-radar-fallback",
        )
    )
    assert fallback_out["ai_enhanced"] is False
    assert fallback_out["explanation"] == verified_base["explanation"]
