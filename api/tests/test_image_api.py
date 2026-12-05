from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import numpy as np
from conftest import register_user
from PIL import Image

from app.config import settings
from salam_nlp.image.service import (
    ImageAnalysisService,
    InvalidImageError,
    UnsupportedImageFormatError,
    _assemble_ocr_text,
    detect_image_format,
    validate_and_decode_image,
)


def _make_image_bytes(fmt: str = "PNG", size: tuple[int, int] = (120, 90), color=(180, 200, 210)) -> bytes:
    img = Image.new("RGB", size, color=color)
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


class _FakeImageService(ImageAnalysisService):
    def __init__(self, result_override: dict[str, Any] | None = None) -> None:
        self._override = result_override
        self.calls: list[dict[str, Any]] = []

    def analyze_image_bytes(
        self,
        data: bytes,
        filename: str | None = None,
        content_type: str | None = None,
        language: str = "ar",
    ) -> dict[str, Any]:
        rgb, info = validate_and_decode_image(data, filename=filename, content_type=content_type)
        self.calls.append({"size": rgb.size, "info": info, "language": language})
        if self._override is not None:
            out = dict(self._override)
            out["image_info"] = info
            return out
        return {
            "status": "ok",
            "image_info": info,
            "facial_analysis": {
                "status": "ok",
                "face_count": 1,
                "faces": [
                    {
                        "box": {"x": 10, "y": 10, "width": 60, "height": 60},
                        "detection_confidence": 0.98,
                        "expression": "neutral",
                        "confidence": 0.87,
                        "probabilities": {
                            "angry": 0.02,
                            "disgust": 0.01,
                            "fear": 0.02,
                            "happy": 0.04,
                            "neutral": 0.87,
                            "sad": 0.03,
                            "surprise": 0.01,
                        },
                    }
                ],
                "note": "Descriptive visual expression only.",
                "model_info": {"name": "trpakov/vit-face-expression", "license": "Apache-2.0"},
                "detector_info": {"name": "opencv/face_detection_yunet", "license": "MIT"},
            },
            "ocr_analysis": {
                "status": "no_text",
                "has_text": False,
                "extracted_text": "",
                "line_count": 0,
                "average_confidence": None,
                "segments": [],
                "model_info": {"name": "EasyOCR", "languages": ["ar", "en"], "license": "Apache-2.0"},
            },
            "text_analysis": None,
            "disclaimer": {
                "non_diagnostic": True,
                "facial_expression_notice": "Not a psychological or medical diagnosis.",
                "text_analysis_notice": "Exploratory awareness only.",
            },
            "processing_ms": 12,
        }


def test_image_format_detection_and_exif_transpose():
    jpg = _make_image_bytes("JPEG", (80, 60))
    png = _make_image_bytes("PNG", (80, 60))
    webp = _make_image_bytes("WEBP", (80, 60))

    assert detect_image_format(jpg) == "jpeg"
    assert detect_image_format(png) == "png"
    assert detect_image_format(webp) == "webp"
    assert detect_image_format(b"not an image") is None

    # Create JPEG with EXIF Orientation = 6 (90 CW rotation needed -> 60x80 becomes 80x60)
    raw_img = Image.new("RGB", (60, 80), color=(10, 20, 30))
    exif = raw_img.getexif()
    exif[274] = 6
    buf = io.BytesIO()
    raw_img.save(buf, format="JPEG", exif=exif)
    rgb, info = validate_and_decode_image(buf.getvalue(), "rotated.jpg", "image/jpeg")
    assert info["exif_orientation_applied"] is True
    assert info["width"] == 80 and info["height"] == 60
    assert rgb.size == (80, 60)


def test_image_validation_rejects_bad_dimensions_and_spoofed_bytes():
    # Too small (< 16px)
    tiny = _make_image_bytes("PNG", (8, 8))
    try:
        validate_and_decode_image(tiny, "tiny.png", "image/png")
        assert False, "Expected InvalidImageError for tiny image"
    except InvalidImageError:
        pass

    # Spoofed extension (.jpg containing PNG bytes)
    png = _make_image_bytes("PNG", (40, 40))
    try:
        validate_and_decode_image(png, "fake.jpg", "image/jpeg")
        assert False, "Expected UnsupportedImageFormatError"
    except UnsupportedImageFormatError:
        pass


def test_rtl_ocr_line_assembly_orders_arabic_right_to_left():
    # Two words on the same horizontal line: rightmost word is "مرحبا", leftmost is "بكم"
    raw = [
        ([[10, 10], [60, 10], [60, 30], [10, 30]], "بكم", 0.92),
        ([[80, 10], [150, 10], [150, 30], [80, 30]], "مرحبا", 0.95),
        ([[10, 60], [100, 60], [100, 80], [10, 80]], "Hello", 0.98),
    ]
    out = _assemble_ocr_text(raw)
    assert out["has_text"] is True
    assert out["line_count"] == 2
    assert out["extracted_text"] == "مرحبا بكم\nHello"


def test_image_endpoint_requires_auth_and_csrf(client, monkeypatch):
    service = _FakeImageService()
    monkeypatch.setattr("salam_nlp.image.service.get_image_service", lambda: service)
    png = _make_image_bytes("PNG")

    unauth = client.post("/api/v1/analysis/image", files={"image": ("test.png", png, "image/png")})
    assert unauth.status_code == 401

    register_user(client, "img-auth@example.com")
    no_csrf = client.post("/api/v1/analysis/image", files={"image": ("test.png", png, "image/png")})
    assert no_csrf.status_code == 403
    assert no_csrf.json()["detail"]["code"] == "CSRF_INVALID"


def test_image_endpoint_503_when_model_unavailable(client, monkeypatch):
    monkeypatch.setattr("salam_nlp.image.service.get_image_service", lambda: None)
    csrf = register_user(client, "img-503@example.com")

    res = client.post(
        "/api/v1/analysis/image",
        files={"image": ("test.png", _make_image_bytes("PNG"), "image/png")},
        headers={"X-CSRF-Token": csrf},
    )
    assert res.status_code == 503
    assert res.json()["error"]["code"] == "MODEL_UNAVAILABLE"


def test_image_endpoint_rejects_oversized_unsupported_and_corrupt(client, monkeypatch):
    service = _FakeImageService()
    monkeypatch.setattr("salam_nlp.image.service.get_image_service", lambda: service)
    csrf = register_user(client, "img-err@example.com")

    # Unsupported text disguised as .jpg
    bad_fmt = client.post(
        "/api/v1/analysis/image",
        files={"image": ("fake.jpg", b"plain text not jpeg", "image/jpeg")},
        headers={"X-CSRF-Token": csrf},
    )
    assert bad_fmt.status_code == 415
    assert bad_fmt.json()["error"]["code"] == "UNSUPPORTED_IMAGE_FORMAT"

    # Corrupt PNG bytes
    corrupt_png = client.post(
        "/api/v1/analysis/image",
        files={"image": ("bad.png", b"\x89PNG\r\n\x1a\n" + b"\xff" * 40, "image/png")},
        headers={"X-CSRF-Token": csrf},
    )
    assert corrupt_png.status_code == 422
    assert corrupt_png.json()["error"]["code"] == "INVALID_IMAGE"

    # Empty payload
    empty = client.post(
        "/api/v1/analysis/image",
        files={"image": ("empty.png", b"", "image/png")},
        headers={"X-CSRF-Token": csrf},
    )
    assert empty.status_code == 422
    assert empty.json()["error"]["code"] == "INVALID_IMAGE"

    # Oversized payload
    monkeypatch.setattr(settings, "max_image_bytes", 128)
    big = client.post(
        "/api/v1/analysis/image",
        files={"image": ("big.png", _make_image_bytes("PNG", (120, 120)), "image/png")},
        headers={"X-CSRF-Token": csrf},
    )
    assert big.status_code == 413
    assert big.json()["error"]["code"] == "IMAGE_TOO_LARGE"


def test_image_endpoint_returns_valid_structured_response(client, monkeypatch):
    service = _FakeImageService()
    monkeypatch.setattr("salam_nlp.image.service.get_image_service", lambda: service)
    csrf = register_user(client, "img-ok@example.com")

    res = client.post(
        "/api/v1/analysis/image",
        files={"image": ("portrait.jpg", _make_image_bytes("JPEG"), "image/jpeg")},
        data={"language": "en"},
        headers={"X-CSRF-Token": csrf},
    )
    assert res.status_code == 200, res.text
    assert res.headers.get("Cache-Control") == "no-store"
    body = res.json()
    assert body["status"] == "ok"
    assert body["image_info"]["format"] == "jpeg"
    assert body["facial_analysis"]["face_count"] == 1
    assert body["facial_analysis"]["faces"][0]["expression"] == "neutral"
    assert body["ocr_analysis"]["has_text"] is False
    assert body["text_analysis"] is None
    assert body["disclaimer"]["non_diagnostic"] is True
