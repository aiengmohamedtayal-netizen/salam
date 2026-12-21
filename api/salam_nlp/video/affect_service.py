"""
affect_service.py — Thread-safe CPU inference wrapper for the AMAL v0.1 video
facial-affect model (`amal-video-affect`: `best.pt`, `predict.py`, `labels.json`,
`face_detection_yunet_2023mar.onnx`).

================================================================================
RESEARCH & ETHICAL BOUNDARY NOTICE (MUST REMAIN VISIBLE IN CODE & RESPONSES)
================================================================================
- RESEARCH PROTOTYPE ONLY — NON-COMMERCIAL USE ONLY (نموذج بحثي غير تجاري).
- This model estimates **facial expressions / facial affect** across 6 classes
  (angry, disgust, fear, happy, neutral, sad) from face video clips ONLY.
- It is **NOT a depression detector**, NOT a psychological or psychiatric
  assessment, and NOT a medical or clinical diagnostic tool
  (يقيس تعبير الوجه فقط وليس أداة لاكتشاف الاكتئاب أو التشخيص الطبي/النفسي).
- Trained on a single acted corpus (RAVDESS, 24 North American English actors;
  held-out test accuracy 0.7500, macro-F1 0.7382). Not calibrated and not
  validated on Egyptian users or spontaneous real-world video.
================================================================================
"""
from __future__ import annotations

import importlib.util
import json
import logging
import tempfile
import time
from pathlib import Path
from threading import Lock
from types import ModuleType
from typing import Any

import cv2
import numpy as np
import torch

logger = logging.getLogger("amal.video.affect")

_API_ROOT = Path(__file__).resolve().parents[2]
_lock = Lock()
_service: VideoAffectService | None = None
_load_attempted = False
_predict_module_cache: dict[Path, ModuleType] = {}

AFFECT_LABELS: tuple[str, ...] = ("angry", "disgust", "fear", "happy", "neutral", "sad")

# Explicit research / non-commercial / facial-expression-only notices (Arabic & English).
RESEARCH_NOTICE_AR = (
    "نموذج بحثي غير تجاري (AMAL Video Affect v0.1): يقيس تعبير الوجه الظاهر في الفيديو فقط "
    "عبر 6 مشاعر (غضب، اشمئزاز، خوف، سعادة، حياد، حزن)، وليس أداة لاكتشاف الاكتئاب "
    "أو للتشخيص النفسي أو الطبي. تم تدريبه على مجموعة RAVDESS التمثيلية فقط ولم يُعاير "
    "أو يُختبر على المستخدمين المصريين."
)
RESEARCH_NOTICE_EN = (
    "Non-commercial research prototype (AMAL Video Affect v0.1): estimates visible facial "
    "expressions from video across 6 classes (angry, disgust, fear, happy, neutral, sad) ONLY. "
    "It is NOT a depression detector and NOT a clinical or diagnostic tool. Trained on acted "
    "RAVDESS clips only; uncalibrated and not validated on Egyptian users or spontaneous video."
)


def build_video_affect_disclaimer(language: str = "ar") -> dict[str, Any]:
    """Return the mandatory non-commercial, non-depression facial-expression disclaimer."""
    return {
        "research_prototype": True,
        "non_commercial": True,
        "non_diagnostic": True,
        "measures_facial_expression_only": True,
        "not_depression_detector": True,
        "note": RESEARCH_NOTICE_EN if language == "en" else RESEARCH_NOTICE_AR,
        "note_ar": RESEARCH_NOTICE_AR,
        "note_en": RESEARCH_NOTICE_EN,
    }


def _resolve_path(raw_path: str | None) -> Path | None:
    cleaned = (raw_path or "").strip()
    if not cleaned:
        return None
    candidate = Path(cleaned)
    if not candidate.is_absolute():
        candidate = (_API_ROOT / candidate).resolve()
    return candidate


def _resolve_affect_device(preferred: str = "cpu") -> str:
    """Resolve torch device, defaulting strictly to CPU (works without GPU)."""
    pref = (preferred or "cpu").strip().lower()
    if pref == "cuda" and torch.cuda.is_available():
        return "cuda"
    if pref == "auto" and torch.cuda.is_available():
        return "cuda"
    return "cpu"


def _discover_model_dir(configured_dir: str | None = None) -> Path | None:
    """Locate the `amal-video-affect` directory containing `best.pt`, `predict.py`, and YuNet ONNX."""
    candidates: list[Path] = []
    explicit = _resolve_path(configured_dir)
    if explicit is not None:
        candidates.append(explicit)

    repo_root = _API_ROOT.parent
    workspace_root = repo_root.parent
    candidates.extend(
        [
            repo_root / "aml-model-assets" / "amal-video-affect",
            workspace_root / "amal-video-affect",
            workspace_root / "aml-model-assets" / "amal-video-affect",
        ]
    )

    for folder in candidates:
        if (
            folder.is_dir()
            and (folder / "best.pt").is_file()
            and (folder / "predict.py").is_file()
        ):
            return folder.resolve()
    return None


def _load_predict_module(model_dir: Path) -> ModuleType:
    """Dynamically load `predict.py` from the model directory so sibling YuNet ONNX resolves."""
    predict_file = (model_dir / "predict.py").resolve()
    if not predict_file.is_file():
        raise FileNotFoundError("amal-video-affect predict.py not found.")

    cached = _predict_module_cache.get(predict_file)
    if cached is not None:
        return cached

    spec = importlib.util.spec_from_file_location("amal_video_affect_predict", str(predict_file))
    if spec is None or spec.loader is None:
        raise ImportError("Could not create module spec for amal-video-affect predict.py.")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _predict_module_cache[predict_file] = module
    return module


def _load_json_if_exists(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


class _CountingDetector:
    """Transparent proxy around `AffectModel.detector` to count frames with detected faces."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.sampled_count = 0
        self.detected_count = 0

    def detect(self, frame: np.ndarray) -> tuple[int, int, int, int] | None:
        self.sampled_count += 1
        box = self._inner.detect(frame)
        if box is not None:
            self.detected_count += 1
        return box


def _sample_frames_sequential(video_path: Path, num_frames: int = 16, max_duration_sec: float = 180.0) -> list[np.ndarray]:
    """Fallback frame sampler for live/streamed containers (e.g. WebM) lacking CAP_PROP_FRAME_COUNT."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        cap.release()
        raise RuntimeError(f"cannot open {video_path}")

    try:
        raw_fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        fps = raw_fps if 0.5 <= raw_fps <= 240.0 else 25.0
        max_scan = int(max_duration_sec * fps) + 30
        all_frames: list[np.ndarray] = []
        idx = 0
        while idx < max_scan:
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            if len(all_frames) < 240:
                all_frames.append(frame)
            elif idx % max(1, idx // 120) == 0 and len(all_frames) < 480:
                all_frames.append(frame)
            idx += 1
    finally:
        cap.release()

    if not all_frames:
        raise RuntimeError(f"no decodable frames in {video_path}")

    target_indices = np.linspace(0, len(all_frames) - 1, num_frames).round().astype(int).tolist()
    return [all_frames[i] for i in target_indices]


class VideoAffectService:
    """
    Thread-safe CPU wrapper around `amal-video-affect` (`AffectModel`).

    Research prototype, non-commercial use only.
    Measures facial expressions from video across 6 emotion classes
    (angry, disgust, fear, happy, neutral, sad) — NOT depression or diagnosis.
    """

    def __init__(
        self,
        model_dir: Path,
        *,
        device: str = "cpu",
    ) -> None:
        self._model_dir = model_dir.resolve()
        self._device = _resolve_affect_device(device)
        self._infer_lock = Lock()

        checkpoint_path = self._model_dir / "best.pt"
        yunet_path = self._model_dir / "face_detection_yunet_2023mar.onnx"
        if not checkpoint_path.is_file():
            raise FileNotFoundError("best.pt checkpoint not found in amal-video-affect directory.")
        if not yunet_path.is_file():
            logger.warning("video_affect_service: face_detection_yunet_2023mar.onnx missing beside predict.py; falling back to Haar cascade")

        predict_mod = _load_predict_module(self._model_dir)
        self._num_frames = int(getattr(predict_mod, "NUM_FRAMES", 16))
        self._model = predict_mod.AffectModel(str(checkpoint_path), device=self._device)
        self._labels: list[str] = [str(lbl) for lbl in getattr(self._model, "labels", AFFECT_LABELS)]
        self._labels_meta = _load_json_if_exists(self._model_dir / "labels.json")
        self._eval_meta = _load_json_if_exists(self._model_dir / "eval.json")
        self._using_yunet = type(getattr(self._model, "detector", None)).__name__ == "_YuNetDetector"

    @property
    def device(self) -> str:
        return self._device

    @property
    def labels(self) -> list[str]:
        return list(self._labels)

    @property
    def model_info(self) -> dict[str, Any]:
        combined_eval = (self._eval_meta.get("combined") or {}) if isinstance(self._eval_meta, dict) else {}
        return {
            "name": "amal-video-affect",
            "version": "0.1",
            "backbone": "efficientnet_b0",
            "device": self._device,
            "num_frames": self._num_frames,
            "labels": list(self._labels),
            "classes": list(self._labels),
            "checkpoint_epoch": getattr(self._model, "epoch", self._labels_meta.get("checkpoint_epoch")),
            "corpus": str(self._labels_meta.get("corpus") or "RAVDESS only (single corpus)"),
            "test_accuracy": combined_eval.get("accuracy"),
            "test_macro_f1": combined_eval.get("macro_f1"),
            "research_prototype": True,
            "non_commercial": True,
            "measures_facial_expression_only": True,
            "not_depression_detector": True,
        }

    @property
    def detector_info(self) -> dict[str, Any]:
        return {
            "name": "opencv/face_detection_yunet" if self._using_yunet else "opencv/haarcascade_frontalface_default",
            "artifact": "face_detection_yunet_2023mar.onnx" if self._using_yunet else "haarcascade_frontalface_default.xml",
            "license": "MIT" if self._using_yunet else "Apache-2.0",
        }

    def predict_video_path(self, video_path: Path) -> dict[str, Any]:
        """Run 16-frame CPU facial-affect inference on a decoded video file path."""
        with self._infer_lock:
            orig_detector = self._model.detector
            counter = _CountingDetector(orig_detector)
            self._model.detector = counter
            try:
                try:
                    raw = self._model.predict(str(video_path))
                except RuntimeError as exc:
                    # Fallback for containers (e.g. live WebM) whose header lacks frame count
                    if "no frames reported" not in str(exc).lower():
                        raise
                    counter.sampled_count = 0
                    counter.detected_count = 0
                    frames = _sample_frames_sequential(video_path, num_frames=self._num_frames)
                    with torch.no_grad():
                        tensor = self._model._tensor(frames)
                        logits = self._model.model(tensor)
                        probs_list = torch.softmax(logits, dim=1)[0].cpu().tolist()
                    probs_map = {name: float(p) for name, p in zip(self._labels, probs_list)}
                    top_name = max(probs_map, key=probs_map.get)
                    raw = dict(probs_map)
                    raw["top"] = top_name
                    raw["top_probability"] = probs_map[top_name]
            finally:
                self._model.detector = orig_detector

        sampled_frames = counter.sampled_count or self._num_frames
        frames_with_faces = counter.detected_count
        if frames_with_faces <= 0:
            return {
                "status": "no_faces",
                "sampled_frames": sampled_frames,
                "frames_with_faces": 0,
                "top": None,
                "top_probability": None,
                "probabilities": None,
                "model_info": self.model_info,
                "detector_info": self.detector_info,
            }

        probs = {label: round(float(raw[label]), 6) for label in self._labels}
        top_label = str(raw["top"])
        top_prob = round(float(raw["top_probability"]), 6)

        return {
            "status": "ok",
            "sampled_frames": sampled_frames,
            "frames_with_faces": frames_with_faces,
            "top": top_label,
            "top_probability": top_prob,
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
        """Validate uploaded video bytes and return the 6 facial-expression probabilities on CPU."""
        from salam_nlp.video.service import (
            InvalidVideoError,
            MAX_VIDEO_DIM,
            MAX_VIDEO_DURATION_SEC,
            MIN_VIDEO_DIM,
            VideoTooLongError,
            validate_video_bytes,
        )

        started = time.perf_counter()
        detected_format = validate_video_bytes(data, filename=filename, content_type=content_type)

        video_tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                prefix="amal_video_affect_",
                suffix=f".{detected_format}",
                delete=False,
            ) as tmp_in:
                tmp_in.write(data)
                video_tmp_path = Path(tmp_in.name)

            # Inspect video container metadata & enforce resolution/duration bounds before inference
            cap = cv2.VideoCapture(str(video_tmp_path))
            if not cap.isOpened():
                cap.release()
                raise InvalidVideoError("Uploaded video file is corrupt or cannot be decoded.")
            try:
                raw_fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
                fps = raw_fps if 0.5 <= raw_fps <= 240.0 else 25.0
                raw_frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
                height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
                if width > 0 and height > 0:
                    if width < MIN_VIDEO_DIM or height < MIN_VIDEO_DIM:
                        raise InvalidVideoError(
                            f"Video resolution ({width}x{height}) is too small; minimum is {MIN_VIDEO_DIM}x{MIN_VIDEO_DIM}."
                        )
                    if width > MAX_VIDEO_DIM or height > MAX_VIDEO_DIM:
                        raise InvalidVideoError("Video resolution exceeds maximum allowed dimensions.")
                duration_sec = (raw_frame_count / fps) if raw_frame_count > 0 else 0.0
                if duration_sec > MAX_VIDEO_DURATION_SEC:
                    raise VideoTooLongError(
                        f"Video duration ({duration_sec:.1f}s) exceeds the maximum allowed limit of {int(MAX_VIDEO_DURATION_SEC)}s."
                    )
            finally:
                cap.release()

            try:
                pred = self.predict_video_path(video_tmp_path)
            except RuntimeError as exc:
                raise InvalidVideoError("Uploaded video contains no readable frames.") from exc
        finally:
            if video_tmp_path is not None:
                try:
                    video_tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass

        probs = pred["probabilities"]
        response: dict[str, Any] = {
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
                "format": detected_format,
                "width": width,
                "height": height,
                "fps": round(fps, 2),
                "duration_sec": round(max(0.1, duration_sec), 2) if duration_sec > 0 else None,
                "sampled_frames": pred["sampled_frames"],
                "size_bytes": len(data),
            },
            "model_info": pred["model_info"],
            "disclaimer": build_video_affect_disclaimer(language),
            "processing_ms": round((time.perf_counter() - started) * 1000),
        }
        return response


def initialize_video_affect_model(
    model_dir: str | None = None,
    device: str | None = None,
) -> None:
    """Initialize the VideoAffectService singleton ONCE at startup on CPU by default."""
    global _service, _load_attempted

    with _lock:
        if _load_attempted:
            return
        _load_attempted = True

    from app.config import settings

    resolved_dir = _discover_model_dir(model_dir or settings.video_affect_model_dir)
    if resolved_dir is None:
        logger.warning("video_affect_service: amal-video-affect model directory not found; video affect disabled")
        return

    target_device = _resolve_affect_device(device or settings.video_affect_device)
    try:
        instance = VideoAffectService(resolved_dir, device=target_device)
    except Exception as exc:
        logger.error("video_affect_service: failed to load amal-video-affect model (%s)", type(exc).__name__)
        return

    with _lock:
        _service = instance
    logger.info("video_affect_service: ready device=%s labels=%s", instance.device, ",".join(instance.labels))


def get_video_affect_service() -> VideoAffectService | None:
    """Return the loaded VideoAffectService singleton, or None if unavailable."""
    return _service


def reset_video_affect_service() -> None:
    """Reset the singleton state (used in unit tests)."""
    global _service, _load_attempted
    with _lock:
        _service = None
        _load_attempted = False
