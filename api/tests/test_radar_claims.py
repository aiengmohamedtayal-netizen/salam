"""
test_radar_claims.py — Pytest suite for SALAM Radar Claims Engine (32-Record KB + Top-3 Evidence NLI + Rich Linguistic Indicators).

Coverage:
  1. Input validation (<10 chars -> insufficient_input, no echo of user text)
  2. Verified claim: Hotline 16328 (EV-002)
  3. Misleading claim: Herbal 3-day depression cure (EV-001)
  4. Panic attack breathing exercise claim (EV-011 -> potentially_misleading)
  5. Fatalistic depression claim: "الاكتئاب يسبب الموت البطيء" (EV-009 -> potentially_misleading + alarmist indicator)
  6. Compound claim: Non-addiction + studying (Top-3 retrieval across EV-006 / EV-008 -> verified)
  7. Psychiatric conditions:
     - OCD: الوسواس القهري (EV-012 -> verified)
     - ADHD: فرط الحركة وتشتت الانتباه (EV-013 -> potentially_misleading when framed as دلع)
     - Postpartum depression: اكتئاب ما بعد الولادة (EV-029 -> verified)
  8. Out-of-KB claim: abstained (needs_verification / circulating, confidence "منخفض")
  9. Privacy: user text NEVER appears in error responses or logs
 10. Unauthenticated guest access works on public radar page (200 OK)
 11. Disclaimer is always present in response
"""
from __future__ import annotations

import logging
import pytest


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _register_and_get_csrf(client, email="radar_test@example.com"):
    r = client.post(
        "/api/v1/auth/register",
        json={"name": "Radar Tester", "email": email, "password": "correct horse battery staple"},
    )
    assert r.status_code == 200, r.text
    return r.json()["csrf_token"]


def _post_claim(client, text, csrf=None, language="ar"):
    headers = {}
    if csrf:
        headers["X-CSRF-Token"] = csrf
    return client.post(
        "/api/v1/analysis/claims",
        json={"text": text, "language": language},
        headers=headers,
    )


# ---------------------------------------------------------------------------
# 1. Short input (<10 chars) — insufficient_input, NO echo
# ---------------------------------------------------------------------------

def test_short_claim_returns_insufficient_input(client):
    secret = "XSECRET1"  # 8 chars
    r = _post_claim(client, secret)
    assert r.status_code == 200
    body = r.json()
    assert body["api_status"] == "insufficient_input"
    assert body["status"] == "insufficient_input"
    assert secret not in r.text, "User text must not be echoed in insufficient_input response"


def test_exactly_9_chars_is_insufficient(client):
    r = _post_claim(client, "أ" * 9)
    assert r.status_code == 200
    assert r.json()["api_status"] == "insufficient_input"


# ---------------------------------------------------------------------------
# 2. Verified claim: Hotline 16328 (EV-002)
# ---------------------------------------------------------------------------

def test_verified_hotline_claim(client):
    claim = (
        "توفر وزارة الصحة المصرية والأمانة العامة للصحة النفسية خطاً ساخناً مجانياً "
        "برقم 16328 للاستشارات والدعم النفسي على مدار الساعة في مصر."
    )
    r = _post_claim(client, claim)
    if r.status_code == 503:
        pytest.skip("Radar service not available")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "verified", f"Expected verified, got {body['status']}"
    assert body["confidence"] in ("مؤكد", "مرتفع", "متوسط")
    assert body["api_status"] == "ok"
    assert body["matchedEvidence"]["id"] == "EV-002"


# ---------------------------------------------------------------------------
# 3. Misleading claim: Herbal 3-day depression cure (EV-001)
# ---------------------------------------------------------------------------

def test_misleading_herbal_depression_cure(client):
    claim = (
        "اكتشاف أعشاب طبيعية جديدة تعالج الاكتئاب نهائياً خلال 3 أيام فقط "
        "وتشفي المريض تماماً من غير دكتور أو علاج."
    )
    r = _post_claim(client, claim)
    if r.status_code == 503:
        pytest.skip("Radar service not available")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "potentially_misleading"
    assert body["api_status"] == "ok"
    assert len(body["indicators"]) > 0


# ---------------------------------------------------------------------------
# 4. Panic attack breathing exercise claim (EV-011 -> potentially_misleading)
# ---------------------------------------------------------------------------

def test_panic_attack_breathing_exercise_claim(client):
    claim = (
        "تمارين التنفس العميق علاج نهائي وشامل يشفي تماماً من اضطراب الهلع "
        "ويغني عن أي استشارة أو علاج نفسي متخصص."
    )
    r = _post_claim(client, claim)
    if r.status_code == 503:
        pytest.skip("Radar service not available")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "potentially_misleading"
    assert body["matchedEvidence"]["id"] == "EV-011"


# ---------------------------------------------------------------------------
# 5. Fatalistic depression claim: "الاكتئاب يسبب الموت البطيء" (EV-009)
# ---------------------------------------------------------------------------

def test_fatalistic_depression_claim(client):
    claim = (
        "الاكتئاب يسبب الموت البطيء ويدمر المخ تماماً وهو مرض قاتل لا علاج له أبداً."
    )
    r = _post_claim(client, claim)
    if r.status_code == 503:
        pytest.skip("Radar service not available")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "potentially_misleading"
    assert body["matchedEvidence"]["id"] == "EV-009"
    # Check that alarmist fear indicator is detected
    assert any("تهويل" in ind for ind in body["indicators"]), f"Expected alarmist indicator, got {body['indicators']}"


# ---------------------------------------------------------------------------
# 6. Compound claim: Non-addiction + studying (Top-3 retrieval across EV-006 / EV-008)
# ---------------------------------------------------------------------------

def test_compound_claim_top3_retrieval(client):
    claim = (
        "مضادات الاكتئاب الموصوفة طبياً ليست مخدرات ولا تسبب الإدمان، "
        "والمرضى النفسيون الذين يتلقون العلاج يمكنهم الدراسة والعمل والاندماج في المجتمع بشكل طبيعي."
    )
    r = _post_claim(client, claim)
    if r.status_code == 503:
        pytest.skip("Radar service not available")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "verified"
    assert body["matchedEvidence"]["id"] in ("EV-006", "EV-008")


# ---------------------------------------------------------------------------
# 7. Specific psychiatric conditions (OCD, ADHD, Postpartum Depression)
# ---------------------------------------------------------------------------

def test_ocd_verified_claim(client):
    claim = (
        "الوسواس القهري اضطراب نفسي عصبي حقيقي وليس مجرد ضعف إيمان أو دلع، "
        "ويستجيب بفعالية للعلاج المعرفي السلوكي والأدوية."
    )
    r = _post_claim(client, claim)
    if r.status_code == 503:
        pytest.skip("Radar service not available")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "verified"
    assert body["matchedEvidence"]["id"] == "EV-012"


def test_adhd_stigma_misleading_claim(client):
    claim = (
        "اضطراب فرط الحركة وتشتت الانتباه ليس حالة حقيقية، ده مجرد دلع وكسل وسوء تربية "
        "من الأطفال ومفيش حاجة اسمها ADHD."
    )
    r = _post_claim(client, claim)
    if r.status_code == 503:
        pytest.skip("Radar service not available")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "potentially_misleading"
    assert body["matchedEvidence"]["id"] == "EV-013"


def test_postpartum_depression_verified_claim(client):
    claim = (
        "اكتئاب ما بعد الولادة حالة طبية شائعة تصيب الأمهات بسبب تغيرات هرمونية، "
        "ولا يعبر عن تقصير في الأمومة ويستجيب بنجاح للعلاج الطبي والدعم."
    )
    r = _post_claim(client, claim)
    if r.status_code == 503:
        pytest.skip("Radar service not available")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "verified"
    assert body["matchedEvidence"]["id"] == "EV-029"


# ---------------------------------------------------------------------------
# 8. Out-of-KB claim: abstention
# ---------------------------------------------------------------------------

def test_out_of_kb_claim_is_abstained(client):
    claim = (
        "أعلنت وكالة الفضاء الدولية اكتشاف سلالة جديدة من البكتيريا المتحجرة "
        "على سطح كوكب المشتري بعد هبوط المسبار الفضائي."
    )
    r = _post_claim(client, claim)
    if r.status_code == 503:
        pytest.skip("Radar service not available")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["api_status"] == "abstained"
    assert body["status"] in ("needs_verification", "circulating")
    assert body["confidence"] in ("منخفض", "أولي")


# ---------------------------------------------------------------------------
# 9. Privacy — user text never appears in errors or logs
# ---------------------------------------------------------------------------

def test_user_text_not_in_validation_error(client):
    csrf = _register_and_get_csrf(client, "priv1@example.com")
    secret = "private health reflection XYZ789"
    r = client.post(
        "/api/v1/analysis/claims",
        json={"text": secret, "unexpected_field": "injection"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 422
    assert secret not in r.text


def test_user_text_not_written_to_logs(client, caplog):
    secret_phrase = "ULTRA_SECRET_CLAIM_XYZ_98765"
    with caplog.at_level(logging.DEBUG, logger="amal"):
        _post_claim(client, secret_phrase)
    assert secret_phrase not in caplog.text


# ---------------------------------------------------------------------------
# 10. Unauthenticated guest request works cleanly (public radar page)
# ---------------------------------------------------------------------------

def test_unauthenticated_guest_request_accepted(client):
    claim = (
        "توفر وزارة الصحة المصرية والأمانة العامة للصحة النفسية الخط الساخن 16328 "
        "لتقديم الدعم النفسي والاستشارات المجانية على مدار الساعة."
    )
    r = client.post("/api/v1/analysis/claims", json={"text": claim, "language": "ar"})
    if r.status_code == 503:
        pytest.skip("Radar service not available")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "verified"


# ---------------------------------------------------------------------------
# 11. Response always includes disclaimer
# ---------------------------------------------------------------------------

def test_response_always_has_disclaimer(client):
    claim = "توفر وزارة الصحة المصرية خط ساخن مجاني برقم 16328 للدعم النفسي."
    r = _post_claim(client, claim)
    if r.status_code == 503:
        pytest.skip("Radar service not available")
    if r.status_code == 200:
        body = r.json()
        assert "disclaimer" in body
        assert len(body["disclaimer"]) > 10


def test_claim_verifier_acquires_separate_retriever_and_nli_locks():
    import numpy as np
    from threading import Lock
    from salam_nlp.radar.verifier import ClaimVerifier

    events = []

    class TrackingLock:
        def __init__(self):
            self._inner = Lock()
            self.held = False

        def __enter__(self):
            self._inner.acquire()
            self.held = True
            return self

        def __exit__(self, exc_type, exc, tb):
            self.held = False
            self._inner.release()
            return False

    retriever_lock = TrackingLock()
    nli_lock = TrackingLock()

    class FakeRetriever:
        def encode(self, texts, normalize_embeddings=True, show_progress_bar=False):
            events.append(("retriever", retriever_lock.held, nli_lock.held))
            return np.array([[1.0, 0.0]], dtype=np.float32)

    def fake_nli(payload, truncation=True, max_length=512):
        events.append(("nli", retriever_lock.held, nli_lock.held))
        return [{"label": "entailment", "score": 0.9}, {"label": "contradiction", "score": 0.02}]

    verifier = ClaimVerifier(
        retriever=FakeRetriever(),
        nli_pipeline=fake_nli,
        evidence_kb=[{"id": "EV-T", "source": "WHO", "text": "دليل تجريبي موثق"}],
        evidence_embeddings=np.array([[1.0, 0.0]], dtype=np.float32),
        config={
            "thresholds": {
                "retrieval_threshold": 0.84,
                "entail_verified_threshold": 0.75,
                "contra_misleading_threshold": 0.65,
            }
        },
        infer_lock=retriever_lock,
        nli_lock=nli_lock,
    )
    res = verifier.verify("دليل تجريبي موثق", [], False)
    assert res.status == "verified"
    assert events == [("retriever", True, False), ("nli", False, True)]
