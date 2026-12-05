from __future__ import annotations

import asyncio
import io
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest
import soundfile as sf
from conftest import register_user

from app.config import settings
from app.main import app
from salam_nlp.voice.service import (
    _API_ROOT,
    VoiceEmotionService,
    _resolve_path,
    detect_audio_format,
    get_voice_service,
    initialize_voice_model,
    reset_voice_service,
)


def _make_wav_bytes(duration_sec: float = 2.0, sr: int = 16000, amplitude: float = 0.2) -> bytes:
    t = np.arange(int(duration_sec * sr)) / sr
    y = amplitude * np.sin(2 * np.pi * 220.0 * t).astype(np.float32)
    buf = io.BytesIO()
    sf.write(buf, y, sr, format="WAV", subtype="PCM_16")
    return buf.getvalue()


class _FakePredictor:
    def __init__(self, response: dict[str, Any] | None = None, error: Exception | None = None) -> None:
        self._response = response or {}
        self._error = error
        self.cfg = {
            "model_version": "model-voice-v1",
            "backbone": {"name": "openai/whisper-small"},
            "classes": ["calm", "happy", "anger_fear"],
        }
        self.classes = ["calm", "happy", "anger_fear"]
        self.device = "cpu"
        self.amp = False
        self.seen_paths: list[Path] = []

    def predict_emotion(self, audio_path: str) -> dict[str, Any]:
        self.seen_paths.append(Path(audio_path))
        if self._error is not None:
            raise self._error
        return dict(self._response)


def _make_fake_service(response: dict[str, Any] | None = None, error: Exception | None = None):
    predictor = _FakePredictor(response=response, error=error)
    service = VoiceEmotionService(predictor=predictor, model_dir=Path("."), device_name="cpu")
    return service, predictor


def _ok_raw_payload() -> dict[str, Any]:
    return {
        "status": "ok",
        "label": "calm",
        "confidence": 0.8421,
        "margin_top1_top2": 0.7210,
        "probabilities": {"calm": 0.8421, "happy": 0.1211, "anger_fear": 0.0368},
        "input": {"orig_sr": 16000, "channels": 1, "duration_sec": 2.0},
        "quality": {
            "duration_sec": 2.0,
            "rms_db": -18.5,
            "peak": 0.2,
            "clip_ratio": 0.0,
            "dyn_range_db": 14.2,
            "silence_ratio": 0.1,
            "warnings": [],
        },
        "features": {"f0_median_hz": 220.0, "voiced_ratio": 0.8},
        "stress_experimental": {"score_0_100": 42, "experimental": True, "validated": False},
        "message": "",
        "note": "Label = agreement with HuBERT pseudo-labels learned from the dataset, not verified human emotion.",
        "framing": "Vocal emotion and well-being indicators for Aml. Not a psychological, medical or diagnostic result.",
    }


def test_voice_endpoint_requires_auth_and_csrf(client, monkeypatch):
    service, _ = _make_fake_service(_ok_raw_payload())
    monkeypatch.setattr("salam_nlp.voice.service.get_voice_service", lambda: service)

    wav = _make_wav_bytes()

    # Unauthenticated -> 401
    unauth = client.post("/api/v1/analysis/voice", files={"audio": ("clip.wav", wav, "audio/wav")})
    assert unauth.status_code == 401

    # Authenticated without CSRF -> 403
    register_user(client, "voice-auth@example.com")
    no_csrf = client.post("/api/v1/analysis/voice", files={"audio": ("clip.wav", wav, "audio/wav")})
    assert no_csrf.status_code == 403
    assert no_csrf.json()["detail"]["code"] == "CSRF_INVALID"


def test_voice_endpoint_returns_503_when_model_unavailable(client, monkeypatch):
    monkeypatch.setattr("salam_nlp.voice.service.get_voice_service", lambda: None)
    csrf = register_user(client, "voice-503@example.com")

    res = client.post(
        "/api/v1/analysis/voice",
        files={"audio": ("clip.wav", _make_wav_bytes(), "audio/wav")},
        headers={"X-CSRF-Token": csrf},
    )
    assert res.status_code == 503
    assert res.json()["error"]["code"] == "MODEL_UNAVAILABLE"


def test_voice_endpoint_rejects_oversized_upload(client, monkeypatch):
    service, _ = _make_fake_service(_ok_raw_payload())
    monkeypatch.setattr("salam_nlp.voice.service.get_voice_service", lambda: service)
    monkeypatch.setattr(settings, "max_audio_bytes", 1024)
    csrf = register_user(client, "voice-big@example.com")

    oversized = b"RIFF" + b"\x00" * 4 + b"WAVE" + b"\x00" * 2048
    res = client.post(
        "/api/v1/analysis/voice",
        files={"audio": ("big.wav", oversized, "audio/wav")},
        headers={"X-CSRF-Token": csrf},
    )
    assert res.status_code == 413
    assert res.json()["error"]["code"] == "AUDIO_TOO_LARGE"


def test_voice_endpoint_rejects_unsupported_and_mismatched_content(client, monkeypatch):
    service, _ = _make_fake_service(_ok_raw_payload())
    monkeypatch.setattr("salam_nlp.voice.service.get_voice_service", lambda: service)
    csrf = register_user(client, "voice-415@example.com")

    # Plain text disguised as .wav
    fake_wav = client.post(
        "/api/v1/analysis/voice",
        files={"audio": ("not_audio.wav", b"this is plain text, not audio", "audio/wav")},
        headers={"X-CSRF-Token": csrf},
    )
    assert fake_wav.status_code == 415
    assert fake_wav.json()["error"]["code"] == "UNSUPPORTED_AUDIO_FORMAT"

    # PNG bytes disguised as .mp3
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
    fake_mp3 = client.post(
        "/api/v1/analysis/voice",
        files={"audio": ("image.mp3", png_bytes, "audio/mpeg")},
        headers={"X-CSRF-Token": csrf},
    )
    assert fake_mp3.status_code == 415
    assert fake_mp3.json()["error"]["code"] == "UNSUPPORTED_AUDIO_FORMAT"

    # Real WAV bytes with mismatched .mp3 extension
    mismatched = client.post(
        "/api/v1/analysis/voice",
        files={"audio": ("wrong.mp3", _make_wav_bytes(), "audio/mpeg")},
        headers={"X-CSRF-Token": csrf},
    )
    assert mismatched.status_code == 415
    assert mismatched.json()["error"]["code"] == "UNSUPPORTED_AUDIO_FORMAT"


def test_voice_endpoint_handles_invalid_audio_sanitized(client, monkeypatch):
    service, _ = _make_fake_service({"status": "invalid", "message": "could not read audio: RuntimeError"})
    monkeypatch.setattr("salam_nlp.voice.service.get_voice_service", lambda: service)
    csrf = register_user(client, "voice-422@example.com")

    # Empty payload -> 422
    empty = client.post(
        "/api/v1/analysis/voice",
        files={"audio": ("empty.wav", b"", "audio/wav")},
        headers={"X-CSRF-Token": csrf},
    )
    assert empty.status_code == 422
    assert empty.json()["error"]["code"] == "INVALID_AUDIO"

    # Corrupt WAV header -> fails decode -> sanitized 422 without leaking paths
    corrupt_wav = b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00" + b"\xff" * 64
    corrupt = client.post(
        "/api/v1/analysis/voice",
        files={"audio": ("corrupt.wav", corrupt_wav, "audio/wav")},
        headers={"X-CSRF-Token": csrf},
    )
    assert corrupt.status_code == 422
    body = corrupt.json()
    assert body["error"]["code"] == "INVALID_AUDIO"
    assert "amal_voice_" not in corrupt.text
    assert tempfile.gettempdir() not in corrupt.text


def test_voice_endpoint_ok_and_never_exposes_stress_experimental(client, monkeypatch):
    service, predictor = _make_fake_service(_ok_raw_payload())
    monkeypatch.setattr("salam_nlp.voice.service.get_voice_service", lambda: service)
    csrf = register_user(client, "voice-ok@example.com")

    res = client.post(
        "/api/v1/analysis/voice",
        files={"audio": ("sample.wav", _make_wav_bytes(), "audio/wav")},
        headers={"X-CSRF-Token": csrf},
    )
    assert res.status_code == 200, res.text
    assert res.headers.get("Cache-Control") == "no-store"
    assert res.headers.get("X-Request-ID")

    body = res.json()
    assert body["status"] == "ok"
    assert body["label"] == "calm"
    assert body["confidence"] == 0.8421
    assert body["margin"] == 0.7210
    assert body["probabilities"] == {"calm": 0.8421, "happy": 0.1211, "anger_fear": 0.0368}
    assert body["input_info"]["orig_sr"] == 16000
    assert body["quality"]["duration_sec"] == 2.0
    assert body["features"]["f0_median_hz"] == 220.0
    assert body["disclaimer"]["research_prototype"] is True
    assert "HuBERT" in body["disclaimer"]["note"]
    assert body["model_info"]["backbone"] == "openai/whisper-small"
    assert "stress_experimental" not in body
    assert "stress_experimental" not in res.text

    # Temp file cleaned up after success
    assert len(predictor.seen_paths) == 1
    assert not predictor.seen_paths[0].exists()


def test_voice_endpoint_uncertain_silent_and_too_short(client, monkeypatch):
    csrf = register_user(client, "voice-states@example.com")
    wav = _make_wav_bytes()

    # uncertain
    uncertain_raw = _ok_raw_payload()
    uncertain_raw.update(
        status="uncertain",
        label="happy",
        confidence=0.45,
        margin_top1_top2=0.05,
        probabilities={"calm": 0.40, "happy": 0.45, "anger_fear": 0.15},
        message="confidence 0.45 is below 0.5; treat the label as unreliable",
    )
    service, _ = _make_fake_service(uncertain_raw)
    monkeypatch.setattr("salam_nlp.voice.service.get_voice_service", lambda: service)
    res_u = client.post(
        "/api/v1/analysis/voice",
        files={"audio": ("u.wav", wav, "audio/wav")},
        headers={"X-CSRF-Token": csrf},
    )
    assert res_u.status_code == 200
    assert res_u.json()["status"] == "uncertain"
    assert res_u.json()["probabilities"]["happy"] == 0.45
    assert "stress_experimental" not in res_u.text

    # silent
    silent_raw = {
        "status": "silent",
        "label": None,
        "confidence": None,
        "probabilities": None,
        "input": {"orig_sr": 16000, "channels": 1, "duration_sec": 2.0},
        "quality": {
            "duration_sec": 2.0,
            "rms_db": -95.0,
            "peak": 0.0,
            "clip_ratio": 0.0,
            "dyn_range_db": 0.0,
            "silence_ratio": 1.0,
            "warnings": ["silent_or_near_silent"],
        },
        "features": None,
        "stress_experimental": None,
        "message": "audio is silent or almost silent, no prediction made",
    }
    service_s, _ = _make_fake_service(silent_raw)
    monkeypatch.setattr("salam_nlp.voice.service.get_voice_service", lambda: service_s)
    res_s = client.post(
        "/api/v1/analysis/voice",
        files={"audio": ("s.wav", wav, "audio/wav")},
        headers={"X-CSRF-Token": csrf},
    )
    assert res_s.status_code == 200
    body_s = res_s.json()
    assert body_s["status"] == "silent"
    assert body_s["label"] is None
    assert body_s["confidence"] is None
    assert body_s["probabilities"] is None
    assert body_s["disclaimer"]["research_prototype"] is True

    # too_short
    short_raw = dict(silent_raw)
    short_raw.update(
        status="too_short",
        message="audio shorter than 0.5s",
        quality={**silent_raw["quality"], "duration_sec": 0.2, "warnings": ["too_short"]},
    )
    service_t, _ = _make_fake_service(short_raw)
    monkeypatch.setattr("salam_nlp.voice.service.get_voice_service", lambda: service_t)
    res_t = client.post(
        "/api/v1/analysis/voice",
        files={"audio": ("t.wav", wav, "audio/wav")},
        headers={"X-CSRF-Token": csrf},
    )
    assert res_t.status_code == 200
    body_t = res_t.json()
    assert body_t["status"] == "too_short"
    assert body_t["label"] is None
    assert body_t["probabilities"] is None


def test_voice_temp_files_cleaned_up_after_exception(client, monkeypatch):
    service, predictor = _make_fake_service(error=RuntimeError("simulated inference crash"))
    monkeypatch.setattr("salam_nlp.voice.service.get_voice_service", lambda: service)
    csrf = register_user(client, "voice-err@example.com")

    res = client.post(
        "/api/v1/analysis/voice",
        files={"audio": ("boom.wav", _make_wav_bytes(), "audio/wav")},
        headers={"X-CSRF-Token": csrf},
    )
    assert res.status_code == 503
    assert res.json()["error"]["code"] == "MODEL_INFERENCE_FAILED"
    assert "simulated inference crash" not in res.text
    assert len(predictor.seen_paths) == 1
    assert not predictor.seen_paths[0].exists()


def test_ready_reports_voice_emotion_availability_without_breaking_readiness(client, monkeypatch):
    monkeypatch.setattr("salam_nlp.voice.service.get_voice_service", lambda: None)
    r_without = client.get("/ready")
    assert r_without.status_code == 200
    assert r_without.json()["models"]["text_assessment"] is True
    assert r_without.json()["models"]["voice_emotion"] is False

    service, _ = _make_fake_service(_ok_raw_payload())
    monkeypatch.setattr("salam_nlp.voice.service.get_voice_service", lambda: service)
    r_with = client.get("/ready")
    assert r_with.status_code == 200
    assert r_with.json()["models"]["text_assessment"] is True
    assert r_with.json()["models"]["voice_emotion"] is True


def test_detect_audio_format_signatures():
    assert detect_audio_format(b"RIFF\x00\x00\x00\x00WAVEfmt ") == "wav"
    assert detect_audio_format(b"fLaC\x00\x00\x00\x22") == "flac"
    assert detect_audio_format(b"OggS\x00\x02\x00\x00") == "ogg"
    assert detect_audio_format(b"ID3\x03\x00\x00\x00") == "mp3"
    assert detect_audio_format(b"\xff\xfb\x90\x64") == "mp3"
    assert detect_audio_format(b"\x00\x00\x00\x18ftypM4A \x00\x00") == "m4a"
    assert detect_audio_format(b"\x1a\x45\xdf\xa3\x9f\x42\x86\x81") == "webm"
    assert detect_audio_format(b"plain text file") is None


def test_voice_paths_resolve_from_config_regardless_of_cwd(tmp_path, monkeypatch):
    """Verify relative paths from .env.example resolve to external assets regardless of CWD."""
    rel_model = "../../aml-model-assets/model_voice_export/model_voice_export"
    rel_integration = "../../aml-model-assets/voice_model_integration/voice_model_integration"

    monkeypatch.chdir(tmp_path)
    resolved_model = _resolve_path(rel_model)
    resolved_integration = _resolve_path(rel_integration)

    assert _API_ROOT.name == "api"
    assert resolved_model == (_API_ROOT / rel_model).resolve()
    assert resolved_integration == (_API_ROOT / rel_integration).resolve()
    # Model assets must remain outside the application repository (salam-app)
    repo_root = _API_ROOT.parent
    assert repo_root not in resolved_model.parents
    assert repo_root not in resolved_integration.parents


def test_voice_inference_is_serialized_and_does_not_block_event_loop(client, monkeypatch):
    """
    Verify concurrent POST /api/v1/analysis/voice requests:
    1. Offload blocking CPU work off the async event loop (so GET /health stays fast).
    2. Serialize predict_emotion() via VoiceEmotionService._infer_lock (max_concurrent == 1).
    3. Reuse the single VoiceEmotionService instance.
    """
    counter_lock = threading.Lock()
    state = {"active": 0, "max_concurrent": 0, "calls": 0}

    class _SlowPredictor(_FakePredictor):
        def predict_emotion(self, audio_path: str) -> dict[str, Any]:
            with counter_lock:
                state["active"] += 1
                state["calls"] += 1
                state["max_concurrent"] = max(state["max_concurrent"], state["active"])
            try:
                time.sleep(0.18)
                return _ok_raw_payload()
            finally:
                with counter_lock:
                    state["active"] -= 1

    predictor = _SlowPredictor()
    service = VoiceEmotionService(predictor=predictor, model_dir=Path("."), device_name="cpu")
    monkeypatch.setattr("salam_nlp.voice.service.get_voice_service", lambda: service)

    csrf = register_user(client, "voice-concurrent@example.com")
    session_cookie = client.cookies.get("amal_session")
    csrf_cookie = client.cookies.get("amal_csrf")
    wav = _make_wav_bytes()

    async def _run_concurrent():
        transport = httpx.ASGITransport(app=app)
        cookies = {"amal_session": session_cookie, "amal_csrf": csrf_cookie}
        headers = {"X-CSRF-Token": csrf}
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver", cookies=cookies) as ac:
            health_elapsed = None

            async def _check_health():
                nonlocal health_elapsed
                await asyncio.sleep(0.03)
                t0 = time.perf_counter()
                resp = await ac.get("/health")
                health_elapsed = time.perf_counter() - t0
                return resp

            r1, r2, r_health = await asyncio.gather(
                ac.post("/api/v1/analysis/voice", files={"audio": ("c1.wav", wav, "audio/wav")}, headers=headers),
                ac.post("/api/v1/analysis/voice", files={"audio": ("c2.wav", wav, "audio/wav")}, headers=headers),
                _check_health(),
            )
            return r1, r2, r_health, health_elapsed

    r1, r2, r_health, health_elapsed = asyncio.run(_run_concurrent())
    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r_health.status_code == 200
    assert state["calls"] == 2
    assert state["max_concurrent"] == 1
    assert health_elapsed is not None and health_elapsed < 0.12


def test_real_voice_model_smoke(tmp_path, monkeypatch):
    """
    Real-model smoke test using the exact settings-based startup path (no manual path args)
    with relative paths from api/.env.example, run from an unrelated CWD.
    Skipped cleanly when external model assets are not available locally.
    """
    rel_model = "../../aml-model-assets/model_voice_export/model_voice_export"
    rel_integration = "../../aml-model-assets/voice_model_integration/voice_model_integration"
    model_dir = _resolve_path(rel_model)
    integration_dir = _resolve_path(rel_integration)

    if (
        model_dir is None
        or integration_dir is None
        or not (model_dir / "model.pt").is_file()
        or not (integration_dir / "inference.py").is_file()
    ):
        pytest.skip("External pretrained voice model assets not present locally.")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(settings, "voice_model_dir", rel_model)
    monkeypatch.setattr(settings, "voice_integration_dir", rel_integration)
    monkeypatch.setattr(settings, "voice_device", "cpu")

    reset_voice_service()
    try:
        initialize_voice_model()
        svc = get_voice_service()
        assert svc is not None
        assert svc.device_name == "cpu"

        # Generate a 3-second modulated synthetic WAV clip (same style as predict_cli --selftest)
        sr = 16000
        t = np.arange(int(3.0 * sr)) / sr
        rng = np.random.default_rng(0)
        y = (
            0.2
            * np.sin(2 * np.pi * (140 + 30 * np.sin(2 * np.pi * 0.7 * t)) * t)
            * (0.6 + 0.4 * np.sin(2 * np.pi * 3 * t))
            + 0.01 * rng.standard_normal(len(t))
        ).astype(np.float32)
        buf = io.BytesIO()
        sf.write(buf, y, sr, format="WAV", subtype="PCM_16")

        res = svc.analyze_audio_bytes(buf.getvalue(), filename="selftest.wav")
        assert res["status"] == "out_of_scope"
        assert res["label"] is None
        assert res["probabilities"] is None
        assert res["speech_detection"]["is_speech"] is False
        assert "stress_experimental" not in res
        assert res["disclaimer"]["research_prototype"] is True
    finally:
        reset_voice_service()


def test_speech_ood_gate_unit_cases():
    from salam_nlp.voice.service import evaluate_speech_ood_gate

    # Normal Arabic speech profile -> pass
    pass_gate = evaluate_speech_ood_gate(
        {"spectral_flatness": 0.008, "zcr_std": 0.054, "mfcc_delta_std": 12.46, "syllable_mod_ratio": 0.535},
        enc_temporal_std=1.183,
        embedding_norm=18.23,
        max_logit=2.63,
    )
    assert pass_gate["decision"] == "pass"
    assert pass_gate["is_speech"] is True

    # Crying / non-verbal burst profile -> out_of_scope (does not guess "crying" as a label)
    cry_gate = evaluate_speech_ood_gate(
        {"spectral_flatness": 0.029, "zcr_std": 0.087, "mfcc_delta_std": 9.52, "syllable_mod_ratio": 0.247},
        enc_temporal_std=0.619,
        embedding_norm=36.63,
        max_logit=8.85,
    )
    assert cry_gate["decision"] == "out_of_scope"
    assert cry_gate["is_speech"] is False
    assert "low_temporal_speech_dynamics" in cry_gate["reasons"]
    assert "embedding_out_of_domain" in cry_gate["reasons"]

    # Broadband noise profile -> out_of_scope
    noise_gate = evaluate_speech_ood_gate(
        {"spectral_flatness": 0.562, "zcr_std": 0.032, "mfcc_delta_std": 8.40, "syllable_mod_ratio": 0.385},
    )
    assert noise_gate["decision"] == "out_of_scope"
    assert "high_spectral_flatness" in noise_gate["reasons"]

    # Borderline extreme logit -> abstained
    abstain_gate = evaluate_speech_ood_gate(
        {"spectral_flatness": 0.015, "zcr_std": 0.05, "mfcc_delta_std": 11.5, "syllable_mod_ratio": 0.4},
        enc_temporal_std=1.08,
        embedding_norm=21.0,
        max_logit=7.1,
    )
    assert abstain_gate["decision"] == "abstained"
    assert abstain_gate["is_speech"] is True


def test_voice_endpoint_out_of_scope_and_abstained(client, monkeypatch):
    csrf = register_user(client, "voice-oos@example.com")
    wav = _make_wav_bytes()

    for status in ("out_of_scope", "abstained"):
        payload = {
            "status": status,
            "label": None,
            "confidence": None,
            "probabilities": None,
            "input": {"orig_sr": 16000, "channels": 1, "duration_sec": 2.0},
            "quality": {
                "duration_sec": 2.0,
                "rms_db": -20.0,
                "peak": 0.4,
                "clip_ratio": 0.0,
                "dyn_range_db": 18.0,
                "silence_ratio": 0.1,
                "warnings": [],
            },
            "speech_detection": {
                "is_speech": status != "out_of_scope",
                "gate": status,
                "reasons": ["low_temporal_speech_dynamics"] if status == "out_of_scope" else ["extreme_uncalibrated_logit"],
                "metrics": None,
            },
            "features": None,
            "message": f"status={status}",
        }
        service, _ = _make_fake_service(payload)
        monkeypatch.setattr("salam_nlp.voice.service.get_voice_service", lambda svc=service: svc)
        res = client.post(
            "/api/v1/analysis/voice",
            files={"audio": ("clip.wav", wav, "audio/wav")},
            headers={"X-CSRF-Token": csrf},
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["status"] == status
        assert body["label"] is None
        assert body["confidence"] is None
        assert body["probabilities"] is None
        assert body["speech_detection"]["gate"] == status


def test_real_voice_model_six_audio_categories(monkeypatch):
    """Verify real model behavior on Happy, Calm, Anger/Fear speech vs Crying, Music, and Noise."""
    rel_model = "../../aml-model-assets/model_voice_export/model_voice_export"
    rel_integration = "../../aml-model-assets/voice_model_integration/voice_model_integration"
    model_dir = _resolve_path(rel_model)
    integration_dir = _resolve_path(rel_integration)
    sample_dir = _API_ROOT.parent.parent / "ملفات صوت لتجربة الموديل"

    if (
        model_dir is None
        or integration_dir is None
        or not (model_dir / "model.pt").is_file()
        or not (integration_dir / "inference.py").is_file()
        or not (sample_dir / "test_happy_speech_row0.wav").is_file()
    ):
        pytest.skip("Real voice model or 6-category audio test folder not present locally.")

    monkeypatch.setattr(settings, "voice_model_dir", rel_model)
    monkeypatch.setattr(settings, "voice_integration_dir", rel_integration)
    monkeypatch.setattr(settings, "voice_device", "cpu")

    reset_voice_service()
    try:
        initialize_voice_model()
        svc = get_voice_service()
        assert svc is not None

        for fname, expected_label, allowed_statuses in [
            ("test_happy_speech_row0.wav", "happy", ("ok",)),
            ("test_calm_speech_row1.wav", "calm", ("ok",)),
            ("test_anger_fear_speech_row5.wav", "anger_fear", ("ok", "uncertain")),
        ]:
            res = svc.analyze_audio_bytes((sample_dir / fname).read_bytes(), filename=fname)
            assert res["status"] in allowed_statuses, f"{fname}: {res}"
            assert res["label"] == expected_label, f"{fname}: expected {expected_label}, got {res['label']}"
            assert res["speech_detection"]["is_speech"] is True

        for ood_name in (
            "343411__aslamshoev__crying-male.wav",
            "test_music_row1974.wav",
            "test_noise_white.wav",
        ):
            res_ood = svc.analyze_audio_bytes((sample_dir / ood_name).read_bytes(), filename=ood_name)
            assert res_ood["status"] in ("out_of_scope", "abstained"), f"{ood_name}: {res_ood}"
            assert res_ood["label"] is None
            assert res_ood["probabilities"] is None
    finally:
        reset_voice_service()
