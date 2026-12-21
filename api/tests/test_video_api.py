from __future__ import annotations

import math
import struct
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Any

import cv2
import imageio_ffmpeg
import numpy as np
from conftest import register_user

from app.config import settings
from salam_nlp.video.affect_service import (
    AFFECT_LABELS,
    VideoAffectService,
    _discover_model_dir,
    build_video_affect_disclaimer,
)
from salam_nlp.video.service import (
    InvalidVideoError,
    UnsupportedVideoFormatError,
    VideoAnalysisService,
    _deduplicate_ocr_summaries,
    detect_video_format,
    validate_video_bytes,
)


def _make_avi_bytes(frames: int = 6, width: int = 160, height: int = 120, fps: float = 6.0) -> bytes:
    """Create a real valid AVI video file using OpenCV VideoWriter."""
    with tempfile.NamedTemporaryFile(suffix=".avi", delete=False) as tmp:
        path = Path(tmp.name)
    try:
        fourcc = cv2.VideoWriter_fourcc(*"MJPG")
        writer = cv2.VideoWriter(str(path), fourcc, fps, (width, height))
        assert writer.isOpened(), "OpenCV VideoWriter failed to open MJPG AVI"
        for i in range(frames):
            img = np.full((height, width, 3), fill_value=(40 + i * 20) % 255, dtype=np.uint8)
            writer.write(img)
        writer.release()
        return path.read_bytes()
    finally:
        path.unlink(missing_ok=True)


def _make_mp4_with_audio_bytes(duration_sec: float = 1.5, with_audio: bool = True) -> bytes:
    """Create a real MP4 (H.264/MPEG4 + optional PCM->AAC audio) via imageio-ffmpeg."""
    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tmp_mp4:
        mp4_path = Path(tmp_mp4.name)
    wav_path: Path | None = None
    try:
        if with_audio:
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp_wav:
                wav_path = Path(tmp_wav.name)
            sr = 16000
            n = int(sr * duration_sec)
            with wave.open(str(wav_path), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                samples = bytearray()
                for i in range(n):
                    val = int(12000 * math.sin(2 * math.pi * 220 * i / sr))
                    samples.extend(struct.pack("<h", val))
                wf.writeframes(bytes(samples))
            cmd = [
                ffmpeg_exe,
                "-nostdin",
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                f"color=c=teal:s=160x120:r=10:d={duration_sec}",
                "-i",
                str(wav_path),
                "-c:v",
                "mpeg4",
                "-c:a",
                "aac",
                "-shortest",
                str(mp4_path),
            ]
        else:
            cmd = [
                ffmpeg_exe,
                "-nostdin",
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                f"color=c=teal:s=160x120:r=10:d={duration_sec}",
                "-c:v",
                "mpeg4",
                str(mp4_path),
            ]
        completed = subprocess.run(cmd, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=30)
        assert completed.returncode == 0, completed.stderr.decode(errors="ignore")
        return mp4_path.read_bytes()
    finally:
        mp4_path.unlink(missing_ok=True)
        if wav_path is not None:
            wav_path.unlink(missing_ok=True)


class _FakeImageSubService:
    model_info = {
        "face_detector": {"name": "opencv/face_detection_yunet", "license": "MIT"},
        "facial_expression": {"name": "trpakov/vit-face-expression", "license": "Apache-2.0"},
        "ocr": {"name": "EasyOCR", "languages": ["ar", "en"], "license": "Apache-2.0"},
    }

    def __init__(self, *, with_faces: bool = True, ocr_lines: list[str] | None = None) -> None:
        self.with_faces = with_faces
        self.ocr_lines = ocr_lines or []
        self.calls = 0

    def analyze_pil_image(self, rgb_image: Any, *, run_ocr: bool = True) -> dict[str, Any]:
        self.calls += 1
        faces = (
            [
                {
                    "box": {"x": 10, "y": 10, "width": 50, "height": 50},
                    "detection_confidence": 0.96,
                    "expression": "calm" if False else ("happy" if self.calls % 2 == 0 else "neutral"),
                    "confidence": 0.85,
                    "probabilities": {"neutral": 0.65, "happy": 0.25, "sad": 0.10},
                }
            ]
            if self.with_faces
            else []
        )
        ocr_summary = None
        if run_ocr:
            if self.ocr_lines:
                ocr_summary = {
                    "has_text": True,
                    "extracted_text": "\n".join(self.ocr_lines),
                    "line_count": len(self.ocr_lines),
                    "average_confidence": 0.91,
                    "segments": [{"text": ln, "confidence": 0.91, "direction": "rtl"} for ln in self.ocr_lines],
                }
            else:
                ocr_summary = {
                    "has_text": False,
                    "extracted_text": "",
                    "line_count": 0,
                    "average_confidence": None,
                    "segments": [],
                }
        return {"faces": faces, "ocr_summary": ocr_summary}


class _FakeVoiceSubService:
    def __init__(self) -> None:
        self.calls = 0

    def analyze_audio_bytes(self, data: bytes, filename: str | None = None) -> dict[str, Any]:
        self.calls += 1
        return {
            "status": "ok",
            "label": "calm",
            "confidence": 0.82,
            "margin": 0.54,
            "probabilities": {"calm": 0.82, "happy": 0.12, "anger_fear": 0.06},
            "input_info": {"orig_sr": 16000, "channels": 1, "duration_sec": 1.5},
            "quality": {
                "duration_sec": 1.5,
                "rms_db": -22.0,
                "peak": 0.4,
                "clip_ratio": 0.0,
                "dyn_range_db": 18.0,
                "silence_ratio": 0.1,
                "warnings": [],
            },
            "features": {"f0_median_hz": 140.0},
            "speech_detection": {"decision": "pass", "is_speech": True},
            "message": "ok",
            "disclaimer": {
                "research_prototype": True,
                "label_source": "HuBERT pseudo-labels",
                "note": "Research prototype.",
                "framing": "Not a diagnosis.",
            },
            "model_info": {
                "model_version": "model-voice-v1",
                "backbone": "openai/whisper-small",
                "device": "cpu",
                "classes": ["calm", "happy", "anger_fear"],
            },
        }


def test_video_format_detection_and_validation():
    assert detect_video_format(b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isom") == "mp4"
    assert detect_video_format(b"\x00\x00\x00\x14ftypqt  \x00\x00\x02\x00qt  ") == "mov"
    assert detect_video_format(b"\x1a\x45\xdf\xa3\x93B\x82\x88webm") == "webm"
    assert detect_video_format(b"\x1a\x45\xdf\xa3\x93B\x82\x88matroska") == "mkv"
    assert detect_video_format(b"RIFF\x24\x00\x00\x00AVI LIST") == "avi"
    # Audio-only M4A must be rejected
    assert detect_video_format(b"\x00\x00\x00\x18ftypM4A \x00\x00\x00\x00M4A ") is None
    assert detect_video_format(b"plain text") is None

    # Spoofed extension (.mp4 containing AVI bytes)
    avi_hdr = b"RIFF\x24\x00\x00\x00AVI LIST" + b"\x00" * 32
    try:
        validate_video_bytes(avi_hdr, "spoofed.mp4", "video/mp4")
        assert False, "Expected UnsupportedVideoFormatError"
    except UnsupportedVideoFormatError:
        pass

    try:
        validate_video_bytes(b"", "empty.mp4", "video/mp4")
        assert False, "Expected InvalidVideoError"
    except InvalidVideoError:
        pass


def test_ocr_deduplication_across_frames():
    merged = _deduplicate_ocr_summaries(
        [
            {"has_text": True, "extracted_text": "أشعر بتعب شديد\nوالضغط مستمر", "average_confidence": 0.9},
            {"has_text": True, "extracted_text": "أشعر بتعب شديد\nلا أستطيع النوم", "average_confidence": 0.8},
        ]
    )
    assert merged["has_text"] is True
    assert merged["line_count"] == 3
    assert merged["extracted_text"] == "أشعر بتعب شديد\nوالضغط مستمر\nلا أستطيع النوم"
    assert merged["average_confidence"] == 0.85


class _FakeAffectSubService:
    """Stub for the CPU video facial-affect model returning 6 emotion probabilities."""

    def __init__(self, *, with_faces: bool = True) -> None:
        self.with_faces = with_faces
        self.calls = 0
        self.device = "cpu"
        self.labels = list(AFFECT_LABELS)
        self.model_info = {
            "name": "amal-video-affect",
            "version": "0.1",
            "backbone": "efficientnet_b0",
            "device": "cpu",
            "num_frames": 16,
            "labels": list(AFFECT_LABELS),
            "classes": list(AFFECT_LABELS),
            "checkpoint_epoch": 17,
            "corpus": "RAVDESS only (single corpus)",
            "test_accuracy": 0.75,
            "test_macro_f1": 0.7382,
            "research_prototype": True,
            "non_commercial": True,
            "measures_facial_expression_only": True,
            "not_depression_detector": True,
        }
        self.detector_info = {
            "name": "opencv/face_detection_yunet",
            "artifact": "face_detection_yunet_2023mar.onnx",
            "license": "MIT",
        }

    def predict_video_path(self, video_path: Path) -> dict[str, Any]:
        self.calls += 1
        if not self.with_faces:
            return {
                "status": "no_faces",
                "sampled_frames": 16,
                "frames_with_faces": 0,
                "top": None,
                "top_probability": None,
                "probabilities": None,
                "model_info": self.model_info,
                "detector_info": self.detector_info,
            }
        probs = {
            "angry": 0.02,
            "disgust": 0.01,
            "fear": 0.03,
            "happy": 0.82,
            "neutral": 0.08,
            "sad": 0.04,
        }
        return {
            "status": "ok",
            "sampled_frames": 16,
            "frames_with_faces": 14,
            "top": "happy",
            "top_probability": 0.82,
            "probabilities": probs,
            "model_info": self.model_info,
            "detector_info": self.detector_info,
        }

    def analyze_video_bytes(
        self,
        data: bytes,
        filename: str | None = None,
        content_type: str | None = None,
        language: str = "ar",
    ) -> dict[str, Any]:
        fmt = validate_video_bytes(data, filename=filename, content_type=content_type)
        pred = self.predict_video_path(Path(filename or "clip.avi"))
        probs = pred["probabilities"]
        return {
            "status": pred["status"],
            "top": pred["top"],
            "top_probability": pred["top_probability"],
            "probabilities": probs,
            "angry": probs["angry"] if probs else None,
            "disgust": probs["disgust"] if probs else None,
            "fear": probs["fear"] if probs else None,
            "happy": probs["happy"] if probs else None,
            "neutral": probs["neutral"] if probs else None,
            "sad": probs["sad"] if probs else None,
            "sampled_frames": pred["sampled_frames"],
            "frames_with_faces": pred["frames_with_faces"],
            "video_info": {
                "format": fmt,
                "width": 160,
                "height": 120,
                "fps": 6.0,
                "duration_sec": 1.0,
                "sampled_frames": pred["sampled_frames"],
                "size_bytes": len(data),
            },
            "model_info": self.model_info,
            "disclaimer": build_video_affect_disclaimer(language),
            "processing_ms": 12,
        }


def test_video_service_extracts_frames_audio_and_runs_subpipelines():
    mp4_bytes = _make_mp4_with_audio_bytes(duration_sec=1.5, with_audio=True)
    affect_svc = _FakeAffectSubService(with_faces=True)
    img_svc = _FakeImageSubService(with_faces=False, ocr_lines=["أشعر بضغط وإرهاق شديد هذه الأيام"])
    voice_svc = _FakeVoiceSubService()

    svc = VideoAnalysisService(affect_service=affect_svc, image_service=img_svc, voice_service=voice_svc)
    result = svc.analyze_video_bytes(mp4_bytes, filename="clip.mp4", content_type="video/mp4", language="ar")

    assert result["status"] == "ok"
    assert result["video_info"]["format"] == "mp4"
    assert result["video_info"]["has_audio"] is True
    assert result["video_info"]["sampled_frames"] == 16
    assert affect_svc.calls == 1
    assert result["visual_analysis"]["status"] == "ok"
    assert result["visual_analysis"]["frames_with_faces"] == 14
    assert result["visual_analysis"]["dominant_expression"] == "happy"
    assert result["visual_analysis"]["dominant_confidence"] == 0.82
    assert set(result["visual_analysis"]["probabilities"].keys()) == set(AFFECT_LABELS)
    assert set(result["visual_analysis"]["expression_distribution"].keys()) == set(AFFECT_LABELS)
    assert result["visual_analysis"]["timeline"] == []
    assert result["visual_analysis"]["model_info"]["name"] == "amal-video-affect"
    assert result["visual_analysis"]["model_info"]["device"] == "cpu"
    assert result["disclaimer"]["research_prototype"] is True
    assert result["disclaimer"]["non_commercial"] is True
    assert result["disclaimer"]["not_depression_detector"] is True
    assert result["ocr_analysis"]["has_text"] is True
    assert result["text_analysis"] is not None
    assert result["audio_analysis"]["status"] == "ok"
    assert result["audio_analysis"]["label"] == "calm"
    assert voice_svc.calls == 1

    # Silent video without faces or audio track
    silent_avi = _make_avi_bytes()
    silent_svc = VideoAnalysisService(
        affect_service=_FakeAffectSubService(with_faces=False),
        image_service=_FakeImageSubService(with_faces=True, ocr_lines=[]),
        voice_service=voice_svc,
    )
    silent_out = silent_svc.analyze_video_bytes(silent_avi, filename="silent.avi", content_type="video/avi", language="en")
    assert silent_out["status"] == "no_signal"
    assert silent_out["visual_analysis"]["status"] == "no_faces"
    assert silent_out["visual_analysis"]["frames_with_faces"] == 0
    assert silent_out["video_info"]["has_audio"] is False
    assert silent_out["audio_analysis"]["status"] == "no_audio"


def test_real_video_affect_model_runs_on_cpu_and_returns_six_emotions(monkeypatch):
    model_dir = _discover_model_dir()
    assert model_dir is not None, "amal-video-affect model directory must exist"

    svc = VideoAffectService(model_dir, device="cpu")
    assert svc.device == "cpu"
    assert svc.labels == list(AFFECT_LABELS)
    assert svc._using_yunet is True
    assert svc.model_info["research_prototype"] is True
    assert svc.model_info["non_commercial"] is True
    assert svc.model_info["not_depression_detector"] is True

    avi_bytes = _make_avi_bytes(frames=16, width=160, height=120, fps=10.0)

    # 1. Blank frames with no face -> honest no_faces response (no fabricated emotion)
    no_face_out = svc.analyze_video_bytes(avi_bytes, filename="blank.avi", content_type="video/avi", language="ar")
    assert no_face_out["status"] == "no_faces"
    assert no_face_out["frames_with_faces"] == 0
    assert no_face_out["probabilities"] is None
    assert no_face_out["disclaimer"]["non_commercial"] is True
    assert no_face_out["disclaimer"]["not_depression_detector"] is True

    # 2. With a face box detected -> real EfficientNet-B0 CPU forward pass returns 6 probabilities
    monkeypatch.setattr(svc._model.detector, "detect", lambda frame: (20, 15, 80, 80))
    ok_out = svc.analyze_video_bytes(avi_bytes, filename="face.avi", content_type="video/avi", language="en")
    assert ok_out["status"] == "ok"
    assert ok_out["frames_with_faces"] == 16
    assert ok_out["sampled_frames"] == 16
    assert set(ok_out["probabilities"].keys()) == set(AFFECT_LABELS)
    prob_sum = sum(ok_out["probabilities"].values())
    assert 0.99 <= prob_sum <= 1.01
    assert ok_out["top"] in AFFECT_LABELS
    assert ok_out["top_probability"] == ok_out["probabilities"][ok_out["top"]]
    for lbl in AFFECT_LABELS:
        assert ok_out[lbl] == ok_out["probabilities"][lbl]
    assert ok_out["model_info"]["device"] == "cpu"
    assert ok_out["disclaimer"]["research_prototype"] is True
    assert ok_out["disclaimer"]["non_commercial"] is True
    assert ok_out["disclaimer"]["measures_facial_expression_only"] is True
    assert ok_out["disclaimer"]["not_depression_detector"] is True


def test_video_endpoint_auth_csrf_503_validation_and_history(client, monkeypatch):
    avi_bytes = _make_avi_bytes()

    # 1. Unauthenticated -> 401
    unauth = client.post("/api/v1/analysis/video", files={"video": ("clip.avi", avi_bytes, "video/avi")})
    assert unauth.status_code == 401

    # 2. Missing CSRF -> 403
    csrf = register_user(client, "vid-test@example.com")
    no_csrf = client.post("/api/v1/analysis/video", files={"video": ("clip.avi", avi_bytes, "video/avi")})
    assert no_csrf.status_code == 403
    assert no_csrf.json()["detail"]["code"] == "CSRF_INVALID"

    # 3. Model unavailable -> 503
    monkeypatch.setattr("salam_nlp.video.service.get_video_service", lambda: None)
    unavail = client.post(
        "/api/v1/analysis/video",
        files={"video": ("clip.avi", avi_bytes, "video/avi")},
        headers={"X-CSRF-Token": csrf},
    )
    assert unavail.status_code == 503
    assert unavail.json()["error"]["code"] == "MODEL_UNAVAILABLE"

    # 4. Wire fake video service for validation + success + AI enhancer + history
    fake_svc = VideoAnalysisService(
        affect_service=_FakeAffectSubService(with_faces=True),
        image_service=_FakeImageSubService(with_faces=False, ocr_lines=[]),
        voice_service=_FakeVoiceSubService(),
    )
    monkeypatch.setattr("salam_nlp.video.service.get_video_service", lambda: fake_svc)

    bad_fmt = client.post(
        "/api/v1/analysis/video",
        files={"video": ("fake.mp4", b"not a real mp4 file", "video/mp4")},
        headers={"X-CSRF-Token": csrf},
    )
    assert bad_fmt.status_code == 415
    assert bad_fmt.json()["error"]["code"] == "UNSUPPORTED_VIDEO_FORMAT"

    empty = client.post(
        "/api/v1/analysis/video",
        files={"video": ("empty.mp4", b"", "video/mp4")},
        headers={"X-CSRF-Token": csrf},
    )
    assert empty.status_code == 422
    assert empty.json()["error"]["code"] == "INVALID_VIDEO"

    # Oversized -> 413
    monkeypatch.setattr(settings, "max_video_bytes", 128)
    big = client.post(
        "/api/v1/analysis/video",
        files={"video": ("big.avi", avi_bytes, "video/avi")},
        headers={"X-CSRF-Token": csrf},
    )
    assert big.status_code == 413
    assert big.json()["error"]["code"] == "VIDEO_TOO_LARGE"
    monkeypatch.setattr(settings, "max_video_bytes", 50 * 1024 * 1024)

    # AI enhancer integration
    monkeypatch.setattr("app.main.settings.sovereign_api_key", "test-key-only")

    async def fake_completion(messages, request_id, *, timeout=45.0, temperature=None):
        return (
            '{"summaryAr": "ملخص فيديو استرشادي غير تشخيصي.", '
            '"summaryEn": "Exploratory non-diagnostic video summary.", '
            '"recommendations": [{"titleAr": "استراحة", "titleEn": "Break", "textAr": "تنفس ببطء.", "textEn": "Breathe slowly."}]}',
            None,
        )

    monkeypatch.setattr("app.main._request_sovereign_completion", fake_completion)

    ok_res = client.post(
        "/api/v1/analysis/video",
        files={"video": ("sample.avi", avi_bytes, "video/avi")},
        data={"language": "en"},
        headers={"X-CSRF-Token": csrf},
    )
    assert ok_res.status_code == 200, ok_res.text
    assert ok_res.headers.get("Cache-Control") == "no-store"
    body = ok_res.json()
    assert body["status"] == "ok"
    assert body["video_info"]["format"] == "avi"
    assert body["visual_analysis"]["frames_with_faces"] >= 1
    assert body["ai_enhanced"] is True
    assert "Exploratory non-diagnostic video summary" in body["guidance"]["summaryEn"]

    # History endpoints
    hist = client.get("/api/v1/video-analyses")
    assert hist.status_code == 200
    assert len(hist.json()["video_analyses"]) == 1
    assert hist.json()["video_analyses"][0]["dominant_expression"] in ("neutral", "happy")

    deleted = client.delete("/api/v1/video-analyses", headers={"X-CSRF-Token": csrf})
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] == 1

    # Multimodal synthesis accepts video_result
    synth = client.post(
        "/api/v1/analysis/multimodal/synthesize",
        json={
            "modality": "textVideo",
            "language": "en",
            "text": "أشعر بتعب اليوم",
            "video_result": body,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert synth.status_code == 200, synth.text
    assert synth.json()["ai_enhanced"] is True


def test_video_affect_endpoint_auth_csrf_validation_and_six_emotions(client, monkeypatch):
    avi_bytes = _make_avi_bytes()

    # 1. Unauthenticated -> 401
    unauth = client.post("/api/v1/analysis/video/affect", files={"video": ("clip.avi", avi_bytes, "video/avi")})
    assert unauth.status_code == 401

    # 2. Missing CSRF -> 403
    csrf = register_user(client, "vid-affect@example.com")
    no_csrf = client.post("/api/v1/analysis/video/affect", files={"video": ("clip.avi", avi_bytes, "video/avi")})
    assert no_csrf.status_code == 403
    assert no_csrf.json()["detail"]["code"] == "CSRF_INVALID"

    # 3. Model unavailable -> 503
    monkeypatch.setattr("salam_nlp.video.affect_service.get_video_affect_service", lambda: None)
    unavail = client.post(
        "/api/v1/analysis/video/affect",
        files={"video": ("clip.avi", avi_bytes, "video/avi")},
        headers={"X-CSRF-Token": csrf},
    )
    assert unavail.status_code == 503
    assert unavail.json()["error"]["code"] == "MODEL_UNAVAILABLE"

    # 4. Wire affect service stub & verify validation + 6-emotion JSON output
    monkeypatch.setattr(
        "salam_nlp.video.affect_service.get_video_affect_service",
        lambda: _FakeAffectSubService(with_faces=True),
    )

    bad_fmt = client.post(
        "/api/v1/analysis/video/affect",
        files={"video": ("bad.mp4", b"not a valid video", "video/mp4")},
        headers={"X-CSRF-Token": csrf},
    )
    assert bad_fmt.status_code == 415
    assert bad_fmt.json()["error"]["code"] == "UNSUPPORTED_VIDEO_FORMAT"

    empty = client.post(
        "/api/v1/analysis/video/affect",
        files={"video": ("empty.mp4", b"", "video/mp4")},
        headers={"X-CSRF-Token": csrf},
    )
    assert empty.status_code == 422
    assert empty.json()["error"]["code"] == "INVALID_VIDEO"

    ok = client.post(
        "/api/v1/analysis/video/affect",
        files={"video": ("clip.avi", avi_bytes, "video/avi")},
        data={"language": "ar"},
        headers={"X-CSRF-Token": csrf},
    )
    assert ok.status_code == 200, ok.text
    assert ok.headers.get("Cache-Control") == "no-store"
    body = ok.json()
    assert body["status"] == "ok"
    assert body["top"] == "happy"
    assert body["top_probability"] == 0.82
    assert set(body["probabilities"].keys()) == set(AFFECT_LABELS)
    for lbl in AFFECT_LABELS:
        assert body[lbl] == body["probabilities"][lbl]
    assert body["model_info"]["device"] == "cpu"
    assert body["model_info"]["research_prototype"] is True
    assert body["model_info"]["non_commercial"] is True
    assert body["disclaimer"]["research_prototype"] is True
    assert body["disclaimer"]["non_commercial"] is True
    assert body["disclaimer"]["measures_facial_expression_only"] is True
    assert body["disclaimer"]["not_depression_detector"] is True
    assert "اكتئاب" in body["disclaimer"]["note_ar"]
    assert "depression" in body["disclaimer"]["note_en"].lower()
