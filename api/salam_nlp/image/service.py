"""
service.py — Singleton loader, image validator, and thread-safe inference pipeline
for standalone image analysis in AMAL:
  1. Path A (Facial Images): OpenCV YuNet face detection + ViT facial expression recognition
     (`trpakov/vit-face-expression`, Apache-2.0).
  2. Path B (Screenshots / Embedded Text): EasyOCR Arabic + English extraction (`ar`, `en`, Apache-2.0)
     routed separately through AMAL's existing Arabic NLP assessment pipeline.

CRITICAL BOUNDARIES:
- Never touches or replaces `salam_trimodal_colab.pt` or `vis_enc`.
- Never stores uploaded images on disk and never logs image bytes, filenames, or OCR text.
- Facial expressions are never labeled as psychological distress, depression, or medical diagnoses.
"""
from __future__ import annotations

import io
import logging
import re
import time
import warnings
from pathlib import Path
from threading import Lock
from typing import Any

import cv2
import numpy as np
import torch
from PIL import ExifTags, Image, ImageOps, UnidentifiedImageError

logger = logging.getLogger("amal.image.service")

_API_ROOT = Path(__file__).resolve().parents[2]
_lock = Lock()
_service: ImageAnalysisService | None = None
_load_attempted = False

SUPPORTED_IMAGE_FORMATS = frozenset({"jpeg", "png", "webp"})
_EXTENSION_TO_FORMAT: dict[str, str] = {
    ".jpg": "jpeg",
    ".jpeg": "jpeg",
    ".png": "png",
    ".webp": "webp",
}
_CONTENT_TYPE_TO_FORMAT: dict[str, str] = {
    "image/jpeg": "jpeg",
    "image/jpg": "jpeg",
    "image/png": "png",
    "image/webp": "webp",
}

MIN_IMAGE_DIM = 16
MAX_IMAGE_DIM = 8192
MAX_IMAGE_PIXELS = 25_000_000
MAX_FACES_ANALYZED = 5
_DETECT_MAX_SIDE = 1280
_YUNET_REPO = "opencv/face_detection_yunet"
_YUNET_FILE = "face_detection_yunet_2023mar.onnx"
_FER_REPO = "trpakov/vit-face-expression"

_ARABIC_RE = re.compile(r"[\u0600-\u06FF]")
_ORIENTATION_TAG = next((k for k, v in ExifTags.TAGS.items() if v == "Orientation"), 274)


class ImageValidationError(Exception):
    """Base error for uploaded image validation or decoding failures."""


class UnsupportedImageFormatError(ImageValidationError):
    """Raised when actual bytes, extension, or content-type do not match JPG/PNG/WebP."""


class InvalidImageError(ImageValidationError):
    """Raised when image bytes are empty, corrupt, malformed, or exceed safe pixel bounds."""


def _resolve_dir(raw_path: str | None) -> Path:
    cleaned = (raw_path or "").strip()
    if not cleaned:
        return (_API_ROOT / ".cache" / "image_models").resolve()
    candidate = Path(cleaned)
    if not candidate.is_absolute():
        candidate = (_API_ROOT / candidate).resolve()
    return candidate


def detect_image_format(header: bytes) -> str | None:
    """Detect image container format from leading magic bytes."""
    if len(header) >= 3 and header[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if len(header) >= 8 and header[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return "webp"
    return None


def validate_and_decode_image(
    data: bytes,
    filename: str | None = None,
    content_type: str | None = None,
) -> tuple[Image.Image, dict[str, Any]]:
    """
    Validate magic bytes, extension, MIME type, dimensions, and decompression-bomb safety.
    Applies EXIF orientation transpose in-memory and returns (RGB PIL Image, image_info).
    """
    if not data:
        raise InvalidImageError("Uploaded image payload is empty.")

    detected = detect_image_format(data[:16])
    if detected is None or detected not in SUPPORTED_IMAGE_FORMATS:
        raise UnsupportedImageFormatError(
            "Unsupported image format. Supported formats: JPG, JPEG, PNG, and WebP."
        )

    if filename:
        ext = Path(filename).suffix.lower()
        if ext:
            expected = _EXTENSION_TO_FORMAT.get(ext)
            if expected is None or expected != detected:
                raise UnsupportedImageFormatError(
                    "Uploaded file extension does not match its actual image content."
                )

    if content_type:
        mime = content_type.split(";")[0].strip().lower()
        if mime and mime != "application/octet-stream":
            expected_mime_fmt = _CONTENT_TYPE_TO_FORMAT.get(mime)
            if expected_mime_fmt is None or expected_mime_fmt != detected:
                raise UnsupportedImageFormatError(
                    "Declared image Content-Type does not match its actual image content."
                )

    prev_max_pixels = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as verify_img:
                pil_format = (verify_img.format or "").lower()
                if pil_format != detected:
                    raise UnsupportedImageFormatError(
                        "Image header format does not match the decoded container."
                    )
                verify_img.verify()

            with Image.open(io.BytesIO(data)) as img:
                raw_w, raw_h = img.size
                if raw_w < MIN_IMAGE_DIM or raw_h < MIN_IMAGE_DIM:
                    raise InvalidImageError(
                        f"Image dimensions ({raw_w}x{raw_h}) are too small; minimum is {MIN_IMAGE_DIM}x{MIN_IMAGE_DIM}."
                    )
                if raw_w > MAX_IMAGE_DIM or raw_h > MAX_IMAGE_DIM or (raw_w * raw_h) > MAX_IMAGE_PIXELS:
                    raise InvalidImageError("Image dimensions exceed maximum allowed pixel limits.")

                exif_orientation = 1
                try:
                    exif = img.getexif()
                    if exif:
                        exif_orientation = int(exif.get(_ORIENTATION_TAG, 1) or 1)
                except Exception:
                    exif_orientation = 1

                transposed = ImageOps.exif_transpose(img)
                rgb_image = transposed.convert("RGB")
                rgb_image.load()
    except UnsupportedImageFormatError:
        raise
    except InvalidImageError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise InvalidImageError("Image exceeds decompression-bomb safety limits.") from exc
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        raise InvalidImageError("Uploaded image file is corrupt or malformed.") from exc
    finally:
        Image.MAX_IMAGE_PIXELS = prev_max_pixels

    width, height = rgb_image.size
    return rgb_image, {
        "format": detected,
        "width": int(width),
        "height": int(height),
        "exif_orientation_applied": exif_orientation != 1,
        "size_bytes": len(data),
    }


def _assemble_ocr_text(raw_results: list[Any], min_conf: float = 0.15) -> dict[str, Any]:
    """Group EasyOCR boxes into reading lines, respecting RTL order for Arabic lines."""
    items: list[dict[str, Any]] = []
    for entry in raw_results or []:
        if not isinstance(entry, (list, tuple)) or len(entry) < 3:
            continue
        box, text, conf = entry[0], str(entry[1] or "").strip(), float(entry[2] or 0.0)
        if not text or conf < min_conf:
            continue
        xs = [float(pt[0]) for pt in box]
        ys = [float(pt[1]) for pt in box]
        items.append(
            {
                "text": text,
                "confidence": round(conf, 4),
                "x_min": min(xs),
                "x_max": max(xs),
                "x_center": sum(xs) / len(xs),
                "y_center": sum(ys) / len(ys),
                "height": max(1.0, max(ys) - min(ys)),
                "has_arabic": bool(_ARABIC_RE.search(text)),
            }
        )

    if not items:
        return {
            "has_text": False,
            "extracted_text": "",
            "line_count": 0,
            "average_confidence": None,
            "segments": [],
        }

    items.sort(key=lambda item: item["y_center"])
    heights = sorted(item["height"] for item in items)
    median_h = heights[len(heights) // 2]
    line_tol = max(10.0, median_h * 0.6)

    lines: list[list[dict[str, Any]]] = []
    for item in items:
        placed = False
        for line in lines:
            avg_y = sum(seg["y_center"] for seg in line) / len(line)
            if abs(item["y_center"] - avg_y) <= line_tol:
                line.append(item)
                placed = True
                break
        if not placed:
            lines.append([item])

    ordered_lines: list[str] = []
    ordered_segments: list[dict[str, Any]] = []
    for line in sorted(lines, key=lambda ln: sum(s["y_center"] for s in ln) / len(ln)):
        arabic_segs = sum(1 for seg in line if seg["has_arabic"])
        is_rtl_line = arabic_segs > 0 and arabic_segs >= len(line) / 2
        line.sort(key=lambda seg: -seg["x_center"] if is_rtl_line else seg["x_center"])
        ordered_lines.append(" ".join(seg["text"] for seg in line))
        for seg in line:
            ordered_segments.append(
                {
                    "text": seg["text"],
                    "confidence": seg["confidence"],
                    "direction": "rtl" if seg["has_arabic"] else "ltr",
                }
            )

    full_text = "\n".join(ordered_lines).strip()
    avg_conf = round(sum(seg["confidence"] for seg in ordered_segments) / len(ordered_segments), 4)
    return {
        "has_text": bool(full_text),
        "extracted_text": full_text,
        "line_count": len(ordered_lines),
        "average_confidence": avg_conf,
        "segments": ordered_segments[:40],
    }


def _resolve_torch_device(preferred: str = "auto") -> torch.device:
    pref = (preferred or "auto").strip().lower()
    if pref == "cpu":
        return torch.device("cpu")
    if pref == "cuda":
        return torch.device("cuda" if torch.cuda.is_available() else "cpu")
    return torch.device("cuda" if torch.cuda.is_available() else "cpu")


class ImageAnalysisService:
    """Thread-safe standalone image analyzer combining YuNet + ViT FER + EasyOCR."""

    def __init__(
        self,
        yunet_model_path: Path,
        fer_processor: Any,
        fer_model: Any,
        ocr_reader: Any,
        device: torch.device,
    ) -> None:
        self._yunet_model_path = str(yunet_model_path)
        self._fer_processor = fer_processor
        self._fer_model = fer_model
        self._ocr_reader = ocr_reader
        self._device = device
        self._infer_lock = Lock()
        self._fer_labels = [
            str(fer_model.config.id2label[idx])
            for idx in sorted(fer_model.config.id2label.keys(), key=lambda k: int(k))
        ]

    @property
    def model_info(self) -> dict[str, Any]:
        return {
            "face_detector": {
                "name": _YUNET_REPO,
                "artifact": _YUNET_FILE,
                "license": "MIT",
            },
            "facial_expression": {
                "name": _FER_REPO,
                "license": "Apache-2.0",
                "classes": self._fer_labels,
                "device": str(self._device),
            },
            "ocr": {
                "name": "EasyOCR (CRAFT + Arabic/English CRNN)",
                "languages": ["ar", "en"],
                "license": "Apache-2.0",
            },
        }

    def _detect_faces(self, rgb_image: Image.Image) -> list[dict[str, Any]]:
        bgr = cv2.cvtColor(np.asarray(rgb_image), cv2.COLOR_RGB2BGR)
        orig_h, orig_w = bgr.shape[:2]

        scale = 1.0
        max_side = max(orig_w, orig_h)
        if max_side > _DETECT_MAX_SIDE:
            scale = _DETECT_MAX_SIDE / float(max_side)
            det_w = max(16, int(round(orig_w * scale)))
            det_h = max(16, int(round(orig_h * scale)))
            det_img = cv2.resize(bgr, (det_w, det_h), interpolation=cv2.INTER_AREA)
        else:
            det_w, det_h = orig_w, orig_h
            det_img = bgr

        detector = cv2.FaceDetectorYN.create(
            self._yunet_model_path,
            "",
            (det_w, det_h),
            score_threshold=0.6,
            nms_threshold=0.3,
            top_k=5000,
        )
        _, raw_faces = detector.detect(det_img)
        if raw_faces is None or len(raw_faces) == 0:
            return []

        candidates: list[dict[str, Any]] = []
        inv_scale = 1.0 / scale
        for row in raw_faces:
            x, y, bw, bh = [float(v) * inv_scale for v in row[:4]]
            score = float(row[14])
            if bw < 20.0 or bh < 20.0 or score < 0.6:
                continue
            x1 = max(0, int(round(x)))
            y1 = max(0, int(round(y)))
            x2 = min(orig_w, int(round(x + bw)))
            y2 = min(orig_h, int(round(y + bh)))
            if (x2 - x1) < 20 or (y2 - y1) < 20:
                continue
            candidates.append(
                {
                    "box": {"x": x1, "y": y1, "width": x2 - x1, "height": y2 - y1},
                    "detection_confidence": round(score, 4),
                    "_rank": score * ((x2 - x1) * (y2 - y1)) ** 0.25,
                }
            )

        candidates.sort(key=lambda item: item["_rank"], reverse=True)
        return candidates[:MAX_FACES_ANALYZED]

    def _classify_face(self, rgb_image: Image.Image, box: dict[str, int]) -> dict[str, Any]:
        orig_w, orig_h = rgb_image.size
        pad_x = int(round(box["width"] * 0.12))
        pad_y = int(round(box["height"] * 0.12))
        x1 = max(0, box["x"] - pad_x)
        y1 = max(0, box["y"] - pad_y)
        x2 = min(orig_w, box["x"] + box["width"] + pad_x)
        y2 = min(orig_h, box["y"] + box["height"] + pad_y)

        crop = rgb_image.crop((x1, y1, x2, y2))
        inputs = self._fer_processor(images=crop, return_tensors="pt")
        inputs = {k: v.to(self._device) for k, v in inputs.items()}
        with torch.no_grad():
            logits = self._fer_model(**inputs).logits
            probs_t = torch.softmax(logits, dim=-1).squeeze(0).detach().cpu()

        id2label = self._fer_model.config.id2label
        probs: dict[str, float] = {}
        top_label = ""
        top_prob = -1.0
        for idx in range(probs_t.shape[0]):
            label = str(id2label.get(idx, id2label.get(str(idx), str(idx))))
            prob = float(probs_t[idx].item())
            probs[label] = round(prob, 4)
            if prob > top_prob:
                top_prob = prob
                top_label = label

        return {
            "expression": top_label,
            "confidence": round(top_prob, 4),
            "probabilities": probs,
        }

    def analyze_pil_image(
        self,
        rgb_image: Image.Image,
        *,
        run_ocr: bool = True,
    ) -> dict[str, Any]:
        """Run thread-safe face expression + optional EasyOCR inference on an RGB PIL image."""
        np_rgb = np.asarray(rgb_image)
        with self._infer_lock:
            detected_faces = self._detect_faces(rgb_image)
            face_results: list[dict[str, Any]] = []
            for face in detected_faces:
                cls_out = self._classify_face(rgb_image, face["box"])
                face_results.append(
                    {
                        "box": face["box"],
                        "detection_confidence": face["detection_confidence"],
                        "expression": cls_out["expression"],
                        "confidence": cls_out["confidence"],
                        "probabilities": cls_out["probabilities"],
                    }
                )

            raw_ocr = self._ocr_reader.readtext(np_rgb, detail=1, paragraph=False) if run_ocr else []

        ocr_summary = _assemble_ocr_text(raw_ocr) if run_ocr else None
        return {
            "faces": face_results,
            "ocr_summary": ocr_summary,
        }

    def analyze_image_bytes(
        self,
        data: bytes,
        filename: str | None = None,
        content_type: str | None = None,
        language: str = "ar",
    ) -> dict[str, Any]:
        """Validate, decode, and run face expression + Arabic/English OCR + NLP analysis."""
        started = time.perf_counter()
        rgb_image, image_info = validate_and_decode_image(
            data, filename=filename, content_type=content_type
        )
        pil_out = self.analyze_pil_image(rgb_image, run_ocr=True)
        face_results = pil_out["faces"]
        ocr_summary = pil_out["ocr_summary"] or _assemble_ocr_text([])

        text_analysis: dict[str, Any] | None = None
        if ocr_summary["has_text"]:
            extracted = ocr_summary["extracted_text"]
            if len(extracted) < 15 or len(extracted.split()) < 3:
                text_analysis = {
                    "status": "insufficient_input",
                    "indicator_level": None,
                    "guided_level": "insufficient",
                    "confidence_score": None,
                    "distress_probability": None,
                    "influenced_spans": [],
                    "factors": [],
                    "guidance": {
                        "summary": (
                            "Extracted text is too short for reliable linguistic evaluation."
                            if language == "en"
                            else "النص المستخرج قصير جداً ولا يكفي لإجراء تحليل لغوي موثوق."
                        ),
                        "recommendations": [],
                    },
                    "model_info": None,
                }
            else:
                from salam_nlp.assessment.service import get_assessment_service

                assessment_svc = get_assessment_service()
                if assessment_svc is not None:
                    text_analysis = assessment_svc.analyze_text(
                        extracted, language=language, answers=None
                    )
                else:
                    text_analysis = {
                        "status": "model_unavailable",
                        "indicator_level": None,
                        "guided_level": None,
                        "confidence_score": None,
                        "distress_probability": None,
                        "influenced_spans": [],
                        "factors": [],
                        "guidance": None,
                        "model_info": None,
                    }

        has_faces = len(face_results) > 0
        has_text = ocr_summary["has_text"]
        overall_status = "ok" if (has_faces or has_text) else "no_signal"

        facial_note = (
            (
                "Facial expression predictions reflect visual facial patterns from a FER2013 ViT model and do NOT measure psychological distress, depression, or clinical state."
                if language == "en"
                else "تصنيفات تعبيرات الوجه تعكس أنماطاً بصرية من نموذج FER2013 فقط ولا تمثل مؤشراً على الإجهاد النفسي أو الاكتئاب أو تشخيصاً طبياً."
            )
            if has_faces
            else (
                "No detectable faces were found in the uploaded image."
                if language == "en"
                else "لم يتم رصد وجوه واضحة في الصورة المرفوعة."
            )
        )

        ocr_status = "ok" if has_text else "no_text"
        facial_status = "ok" if has_faces else "no_faces"

        return {
            "status": overall_status,
            "image_info": image_info,
            "facial_analysis": {
                "status": facial_status,
                "face_count": len(face_results),
                "faces": face_results,
                "note": facial_note,
                "model_info": self.model_info["facial_expression"],
                "detector_info": self.model_info["face_detector"],
            },
            "ocr_analysis": {
                "status": ocr_status,
                **ocr_summary,
                "model_info": self.model_info["ocr"],
            },
            "text_analysis": text_analysis,
            "disclaimer": {
                "non_diagnostic": True,
                "facial_expression_notice": (
                    "Facial expressions are descriptive visual cues only and are never combined with or treated as psychological distress or medical diagnosis."
                    if language == "en"
                    else "تعبيرات الوجه هي إشارات بصرية وصفية فقط ولا تُدمج أبداً مع مؤشر الضيق اللغوي ولا تُعد تشخيصاً نفسياً أو طبياً."
                ),
                "text_analysis_notice": (
                    "Arabic NLP text analysis applies solely to OCR-extracted text and is an exploratory awareness tool, not a medical diagnosis."
                    if language == "en"
                    else "تحليل النص العربي يقتصر على النص المستخرج عبر OCR وهو أداة توعوية استكشافية وليس تشخيصاً طبياً."
                ),
            },
            "processing_ms": round((time.perf_counter() - started) * 1000),
        }


def initialize_image_models(
    cache_dir: str | None = None,
    device_preference: str | None = None,
) -> None:
    """Load YuNet face detector, ViT FER model, and EasyOCR once into the global singleton."""
    global _service, _load_attempted

    from app.config import settings

    with _lock:
        if _load_attempted:
            return
        _load_attempted = True

    base_dir = _resolve_dir(settings.image_cache_dir if cache_dir is None else cache_dir)
    pref_device = settings.image_device if device_preference is None else device_preference
    device = _resolve_torch_device(pref_device)

    try:
        from huggingface_hub import hf_hub_download
        from transformers import ViTForImageClassification, ViTImageProcessor
        import easyocr

        local_yunet = base_dir / "yunet" / _YUNET_FILE
        if local_yunet.is_file():
            yunet_path = local_yunet
        else:
            yunet_path = Path(hf_hub_download(_YUNET_REPO, _YUNET_FILE))

        local_fer_dir = base_dir / "vit-face-expression"
        fer_source = (
            str(local_fer_dir)
            if (local_fer_dir / "config.json").is_file()
            and (local_fer_dir / "model.safetensors").is_file()
            else _FER_REPO
        )
        fer_processor = ViTImageProcessor.from_pretrained(fer_source)
        fer_model = ViTForImageClassification.from_pretrained(fer_source)
        fer_model.float()
        fer_model.to(device)
        fer_model.eval()

        ocr_dir = base_dir / "easyocr"
        ocr_dir.mkdir(parents=True, exist_ok=True)
        ocr_reader = easyocr.Reader(
            ["ar", "en"],
            gpu=(device.type == "cuda"),
            model_storage_directory=str(ocr_dir),
            verbose=False,
        )

        service = ImageAnalysisService(
            yunet_model_path=yunet_path,
            fer_processor=fer_processor,
            fer_model=fer_model,
            ocr_reader=ocr_reader,
            device=device,
        )
        with _lock:
            _service = service
        logger.info("image_service: ready (device=%s)", device)
    except Exception as exc:
        logger.error("image_service: failed to load — %s", type(exc).__name__)


def get_image_service() -> ImageAnalysisService | None:
    """Return the loaded ImageAnalysisService singleton, or None if unavailable."""
    return _service


def reset_image_service() -> None:
    """Reset the singleton state (used in unit tests)."""
    global _service, _load_attempted
    with _lock:
        _service = None
        _load_attempted = False
