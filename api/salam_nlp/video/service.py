"""
service.py — Video validation, facial-affect clip inference, OCR text extraction,
audio track extraction, and thread-safe inference pipeline for standalone &
multimodal video analysis in AMAL:
  1. Visual Facial-Affect Path: Runs AMAL's CPU `amal-video-affect` v0.1 clip model
     (EfficientNet-B0 over 16 uniformly sampled YuNet face crops, 6 emotions:
     angry, disgust, fear, happy, neutral, sad) INSTEAD of static frame-by-frame
     ViT FER2013 classification.
  2. Embedded Text OCR + NLP Path: Extracts on-screen Arabic/English OCR text on
     up to 4 sampled frames (without running static ViT FER) and runs AMAL's
     Arabic NLP assessment model when sufficient Arabic text is present.
  3. Audio Track Path: Extracts the audio stream via `imageio-ffmpeg` into a temporary
     WAV file (always deleted in `finally`) and runs AMAL's VoiceEmotionService
     (Whisper Small + acoustic descriptors + speech/OOD gate) untouched.

CRITICAL RESEARCH & ETHICAL BOUNDARIES:
- `amal-video-affect` is a NON-COMMERCIAL RESEARCH PROTOTYPE (نموذج بحثي غير تجاري).
- It measures visible facial expressions ONLY and is NOT a depression detector
  and NOT a clinical/medical diagnostic tool (يقيس تعبير الوجه فقط وليس اكتئاباً).
- Never touches or replaces `salam_trimodal_colab.pt`, the voice model, or the text model.
- Never persists uploaded videos or extracted audio on disk, and never logs video
  filenames, OCR text, or content.
"""
from __future__ import annotations

import logging
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock
from typing import Any

import cv2
import numpy as np
from PIL import Image

from salam_nlp.video.affect_service import (
    RESEARCH_NOTICE_AR,
    RESEARCH_NOTICE_EN,
    get_video_affect_service,
)

logger = logging.getLogger("amal.video.service")

_lock = Lock()
_service: VideoAnalysisService | None = None
_load_attempted = False

SUPPORTED_VIDEO_FORMATS = frozenset({"mp4", "mov", "webm", "mkv", "avi"})
_ISO_BMFF_VIDEO_BRANDS = frozenset(
    {
        b"isom",
        b"iso2",
        b"iso3",
        b"iso4",
        b"iso5",
        b"iso6",
        b"mp41",
        b"mp42",
        b"avc1",
        b"hvc1",
        b"hev1",
        b"M4V ",
        b"m4v ",
        b"f4v ",
        b"3gp4",
        b"3gp5",
        b"dash",
        b"MSNV",
    }
)
_ISO_BMFF_AUDIO_ONLY_BRANDS = frozenset({b"M4A ", b"M4B ", b"M4P "})

_EXTENSION_TO_FAMILY: dict[str, tuple[str, frozenset[str]]] = {
    ".mp4": ("mp4", frozenset({"mp4", "mov"})),
    ".m4v": ("mp4", frozenset({"mp4", "mov"})),
    ".mov": ("mov", frozenset({"mov", "mp4"})),
    ".webm": ("webm", frozenset({"webm", "mkv"})),
    ".mkv": ("mkv", frozenset({"mkv", "webm"})),
    ".avi": ("avi", frozenset({"avi"})),
}
_CONTENT_TYPE_TO_FAMILY: dict[str, frozenset[str]] = {
    "video/mp4": frozenset({"mp4", "mov"}),
    "video/quicktime": frozenset({"mov", "mp4"}),
    "video/webm": frozenset({"webm", "mkv"}),
    "video/x-matroska": frozenset({"mkv", "webm"}),
    "video/matroska": frozenset({"mkv", "webm"}),
    "video/x-msvideo": frozenset({"avi"}),
    "video/avi": frozenset({"avi"}),
    "video/msvideo": frozenset({"avi"}),
}

MIN_VIDEO_DIM = 16
MAX_VIDEO_DIM = 4096
MAX_VIDEO_DURATION_SEC = 180.0
MAX_SAMPLED_FRAMES = 4
MAX_OCR_FRAMES = 3
_OCR_MAX_SIDE = 720
_OCR_SCENE_DIFF_THRESHOLD = 10.0
_FFMPEG_TIMEOUT_SECONDS = 30


class VideoValidationError(Exception):
    """Base error for uploaded video validation or decoding failures."""


class UnsupportedVideoFormatError(VideoValidationError):
    """Raised when actual bytes, extension, or content-type do not match MP4/MOV/WebM/MKV/AVI."""


class InvalidVideoError(VideoValidationError):
    """Raised when video bytes are empty, corrupt, malformed, or contain no readable frames."""


class VideoTooLongError(VideoValidationError):
    """Raised when video duration exceeds the safe processing limit."""


def detect_video_format(header: bytes) -> str | None:
    """Detect video container format from leading magic bytes."""
    if len(header) < 12:
        return None

    # AVI: RIFF....AVI 
    if header[:4] == b"RIFF" and header[8:12] == b"AVI ":
        return "avi"

    # WebM / Matroska: EBML header 0x1A45DFA3
    if header[:4] == b"\x1a\x45\xdf\xa3":
        lowered = header[:128].lower()
        if b"matroska" in lowered:
            return "mkv"
        return "webm"

    # MP4 / MOV ISO BMFF: ....ftyp<brand>
    if header[4:8] == b"ftyp":
        major_brand = header[8:12]
        if major_brand in _ISO_BMFF_AUDIO_ONLY_BRANDS:
            return None
        if major_brand == b"qt  ":
            return "mov"
        if major_brand in _ISO_BMFF_VIDEO_BRANDS:
            return "mp4"
        # Accept other ISO BMFF video variants only when they aren't audio-only M4A
        if b"M4A " not in header[:64] and b"M4B " not in header[:64]:
            return "mp4"
        return None

    return None


def validate_video_bytes(
    data: bytes,
    filename: str | None = None,
    content_type: str | None = None,
) -> str:
    """Validate magic bytes, filename extension, and declared Content-Type."""
    if not data:
        raise InvalidVideoError("Uploaded video payload is empty.")

    detected = detect_video_format(data[:128])
    if detected is None or detected not in SUPPORTED_VIDEO_FORMATS:
        raise UnsupportedVideoFormatError(
            "Unsupported video format. Supported formats: MP4, WebM, MOV, MKV, and AVI."
        )

    canonical_fmt = detected
    if filename:
        ext = Path(filename).suffix.lower()
        if ext:
            ext_entry = _EXTENSION_TO_FAMILY.get(ext)
            if ext_entry is None or detected not in ext_entry[1]:
                raise UnsupportedVideoFormatError(
                    "Uploaded file extension does not match its actual video content."
                )
            canonical_fmt = ext_entry[0]

    if content_type:
        mime = content_type.split(";")[0].strip().lower()
        if mime and mime != "application/octet-stream":
            allowed_for_mime = _CONTENT_TYPE_TO_FAMILY.get(mime)
            if allowed_for_mime is None or detected not in allowed_for_mime:
                raise UnsupportedVideoFormatError(
                    "Declared video Content-Type does not match its actual video content."
                )

    return canonical_fmt


def _extract_audio_wav_bytes(video_path: Path) -> bytes | None:
    """Extract the first audio track as PCM float32 WAV using imageio-ffmpeg, or None if silent/no stream."""
    import imageio_ffmpeg

    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    wav_tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(prefix="amal_video_audio_", suffix=".wav", delete=False) as tmp_wav:
            wav_tmp_path = Path(tmp_wav.name)

        cmd = [
            ffmpeg_exe,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(video_path),
            "-vn",
            "-map",
            "0:a:0",
            "-c:a",
            "pcm_f32le",
            "-f",
            "wav",
            str(wav_tmp_path),
        ]
        completed = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=_FFMPEG_TIMEOUT_SECONDS,
            check=False,
            shell=False,
        )
        if completed.returncode != 0 or not wav_tmp_path.is_file() or wav_tmp_path.stat().st_size < 44:
            return None
        return wav_tmp_path.read_bytes()
    except subprocess.TimeoutExpired:
        logger.warning("video_audio_extraction_timeout")
        return None
    except OSError:
        logger.warning("video_audio_extraction_unavailable")
        return None
    finally:
        if wav_tmp_path is not None:
            try:
                wav_tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


def _extract_video_frames_and_info(
    video_path: Path,
    *,
    max_frames: int = MAX_SAMPLED_FRAMES,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Decode video metadata and sample evenly spaced RGB PIL frames via OpenCV."""
    cap = cv2.VideoCapture(str(video_path))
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

        sampled: list[dict[str, Any]] = []
        duration_sec = 0.0

        if raw_frame_count > 0:
            duration_sec = raw_frame_count / fps
            if duration_sec > MAX_VIDEO_DURATION_SEC:
                raise VideoTooLongError(
                    f"Video duration ({duration_sec:.1f}s) exceeds the maximum allowed limit of {int(MAX_VIDEO_DURATION_SEC)}s."
                )
            target_count = min(max_frames, raw_frame_count)
            indices = sorted(
                {int(round(i * (raw_frame_count - 1) / max(1, target_count - 1))) for i in range(target_count)}
            )
            for idx in indices:
                cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
                ok, frame_bgr = cap.read()
                if not ok or frame_bgr is None:
                    continue
                fh, fw = frame_bgr.shape[:2]
                if fw < MIN_VIDEO_DIM or fh < MIN_VIDEO_DIM or fw > MAX_VIDEO_DIM or fh > MAX_VIDEO_DIM:
                    raise InvalidVideoError("Video frame dimensions are outside allowed bounds.")
                width = width or fw
                height = height or fh
                rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
                sampled.append(
                    {
                        "frame_index": idx,
                        "timestamp_sec": round(idx / fps, 2),
                        "image": Image.fromarray(rgb),
                    }
                )

        # Fallback sequential scan when container lacks reliable frame count (e.g. live WebM)
        if not sampled:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            sequential_frames: list[tuple[int, float, np.ndarray]] = []
            max_scan = int(MAX_VIDEO_DURATION_SEC * fps) + 30
            idx = 0
            while idx < max_scan:
                ok, frame_bgr = cap.read()
                if not ok or frame_bgr is None:
                    break
                pos_ms = float(cap.get(cv2.CAP_PROP_POS_MSEC) or 0.0)
                ts = (pos_ms / 1000.0) if pos_ms > 0 else (idx / fps)
                if ts > MAX_VIDEO_DURATION_SEC:
                    raise VideoTooLongError(
                        f"Video duration exceeds the maximum allowed limit of {int(MAX_VIDEO_DURATION_SEC)}s."
                    )
                if idx == 0 or len(sequential_frames) < 120:
                    sequential_frames.append((idx, ts, frame_bgr))
                elif idx % max(1, idx // 60) == 0 and len(sequential_frames) < 240:
                    sequential_frames.append((idx, ts, frame_bgr))
                idx += 1

            if not sequential_frames:
                raise InvalidVideoError("Uploaded video contains no readable frames.")

            last_ts = sequential_frames[-1][1]
            duration_sec = max(duration_sec, last_ts, idx / fps)
            pick_count = min(max_frames, len(sequential_frames))
            pick_positions = sorted(
                {int(round(i * (len(sequential_frames) - 1) / max(1, pick_count - 1))) for i in range(pick_count)}
            )
            for pos in pick_positions:
                f_idx, ts, frame_bgr = sequential_frames[pos]
                fh, fw = frame_bgr.shape[:2]
                if fw < MIN_VIDEO_DIM or fh < MIN_VIDEO_DIM or fw > MAX_VIDEO_DIM or fh > MAX_VIDEO_DIM:
                    raise InvalidVideoError("Video frame dimensions are outside allowed bounds.")
                width = width or fw
                height = height or fh
                rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
                sampled.append(
                    {
                        "frame_index": f_idx,
                        "timestamp_sec": round(ts, 2),
                        "image": Image.fromarray(rgb),
                    }
                )

        if not sampled:
            raise InvalidVideoError("Uploaded video contains no readable frames.")

        return sampled, {
            "width": int(width),
            "height": int(height),
            "fps": round(fps, 2),
            "duration_sec": round(max(0.1, duration_sec), 2),
            "sampled_frames": len(sampled),
        }
    finally:
        cap.release()


def _pick_ocr_frame_indices(total_frames: int, max_ocr_frames: int = MAX_OCR_FRAMES) -> set[int]:
    if total_frames <= 0:
        return set()
    if total_frames <= max_ocr_frames:
        return set(range(total_frames))
    return {
        int(round(i * (total_frames - 1) / max(1, max_ocr_frames - 1)))
        for i in range(max_ocr_frames)
    }


def _deduplicate_ocr_summaries(ocr_summaries: list[dict[str, Any]]) -> dict[str, Any]:
    """Merge OCR lines across sampled frames while removing duplicate lines."""
    seen_lines: set[str] = set()
    merged_lines: list[str] = []
    merged_segments: list[dict[str, Any]] = []
    confidences: list[float] = []

    for summary in ocr_summaries:
        if not summary or not summary.get("has_text"):
            continue
        raw_text = str(summary.get("extracted_text") or "")
        for line in raw_text.splitlines():
            clean = line.strip()
            if not clean:
                continue
            norm = " ".join(clean.split())
            if norm not in seen_lines:
                seen_lines.add(norm)
                merged_lines.append(clean)
        for seg in summary.get("segments") or []:
            if len(merged_segments) < 40:
                merged_segments.append(seg)
        avg_c = summary.get("average_confidence")
        if isinstance(avg_c, (int, float)):
            confidences.append(float(avg_c))

    full_text = "\n".join(merged_lines).strip()
    mean_conf = round(sum(confidences) / len(confidences), 4) if confidences else None
    return {
        "status": "ok" if full_text else "no_text",
        "has_text": bool(full_text),
        "extracted_text": full_text,
        "line_count": len(merged_lines),
        "average_confidence": mean_conf,
        "segments": merged_segments,
    }


def _frame_thumbnail_gray(rgb_image: Image.Image) -> np.ndarray:
    """Return a tiny 64x64 grayscale float32 thumbnail for fast scene-change detection."""
    small = rgb_image.resize((64, 64), Image.Resampling.BILINEAR)
    return np.asarray(small.convert("L"), dtype=np.float32)


def _select_distinct_ocr_frames(
    sampled_frames: list[dict[str, Any]],
    max_ocr_frames: int = MAX_OCR_FRAMES,
    diff_threshold: float = _OCR_SCENE_DIFF_THRESHOLD,
) -> list[Image.Image]:
    """
    Pick up to `max_ocr_frames` visually distinct frames for EasyOCR so talking-head
    or static-scene clips don't waste CPU running EasyOCR repeatedly on near-identical frames.
    """
    if not sampled_frames:
        return []
    candidate_indices = sorted(_pick_ocr_frame_indices(len(sampled_frames), max_ocr_frames=max_ocr_frames))
    selected: list[Image.Image] = []
    last_thumb: np.ndarray | None = None
    for idx in candidate_indices:
        img = sampled_frames[idx]["image"]
        thumb = _frame_thumbnail_gray(img)
        if last_thumb is None or float(np.mean(np.abs(thumb - last_thumb))) >= diff_threshold:
            selected.append(img)
            last_thumb = thumb
    return selected


def _extract_ocr_from_frame(image_svc: Any, rgb_image: Image.Image) -> dict[str, Any] | None:
    """Run EasyOCR only on a sampled video frame without running static ViT FER."""
    ocr_img = rgb_image
    w, h = ocr_img.size
    max_side = max(w, h)
    if max_side > _OCR_MAX_SIDE:
        scale = _OCR_MAX_SIDE / float(max_side)
        ocr_img = ocr_img.resize(
            (max(16, int(round(w * scale))), max(16, int(round(h * scale)))),
            Image.Resampling.BILINEAR,
        )

    if hasattr(image_svc, "_ocr_reader") and hasattr(image_svc, "_infer_lock"):
        from salam_nlp.image.service import _assemble_ocr_text

        np_rgb = np.asarray(ocr_img)
        with image_svc._infer_lock:
            raw_ocr = image_svc._ocr_reader.readtext(np_rgb, detail=1, paragraph=False)
        return _assemble_ocr_text(raw_ocr)

    # Fallback for test stubs that only implement `analyze_pil_image(..., run_ocr=True)`
    frame_out = image_svc.analyze_pil_image(ocr_img, run_ocr=True)
    return frame_out.get("ocr_summary") if isinstance(frame_out, dict) else None


class VideoAnalysisService:
    """
    Thread-safe video analyzer combining:
      - CPU clip-level facial-affect inference (`amal-video-affect`, 6 emotions)
        replacing static per-frame ViT FER2013
      - Sampled on-screen OCR + Arabic NLP
      - Extracted audio track vocal-tone analysis (unchanged)

    Research prototype, non-commercial use only: facial affect measures visible
    facial expressions only and is NOT a depression detector.
    """

    def __init__(
        self,
        *,
        affect_service: Any = None,
        image_service: Any = None,
        voice_service: Any = None,
        assessment_service: Any = None,
    ) -> None:
        self._explicit_affect_service = affect_service
        self._explicit_image_service = image_service
        self._explicit_voice_service = voice_service
        self._explicit_assessment_service = assessment_service

    def _get_affect_service(self) -> Any:
        if self._explicit_affect_service is not None:
            return self._explicit_affect_service
        return get_video_affect_service()

    def _get_image_service(self) -> Any:
        if self._explicit_image_service is not None:
            return self._explicit_image_service
        from salam_nlp.image.service import get_image_service

        return get_image_service()

    def _get_voice_service(self) -> Any:
        if self._explicit_voice_service is not None:
            return self._explicit_voice_service
        from salam_nlp.voice.service import get_voice_service

        return get_voice_service()

    def _get_assessment_service(self) -> Any:
        if self._explicit_assessment_service is not None:
            return self._explicit_assessment_service
        from salam_nlp.assessment.service import get_assessment_service

        return get_assessment_service()

    def analyze_video_bytes(
        self,
        data: bytes,
        filename: str | None = None,
        content_type: str | None = None,
        language: str = "ar",
    ) -> dict[str, Any]:
        """Validate, decode frames & audio track, and run clip facial-affect + OCR/NLP + vocal analysis."""
        started = time.perf_counter()
        detected_format = validate_video_bytes(data, filename=filename, content_type=content_type)

        affect_svc = self._get_affect_service()
        image_svc = self._get_image_service()
        voice_svc = self._get_voice_service()
        if affect_svc is None and image_svc is None and voice_svc is None:
            raise RuntimeError("No video sub-models (video affect, image OCR, or voice) are loaded.")

        video_tmp_path: Path | None = None
        affect_result: dict[str, Any] | None = None
        ocr_summaries: list[dict[str, Any]] = []
        audio_analysis: dict[str, Any]
        has_audio = False

        def _run_ocr_branch(frames_to_scan: list[dict[str, Any]]) -> list[dict[str, Any]]:
            if image_svc is None:
                return []
            distinct_imgs = _select_distinct_ocr_frames(frames_to_scan)
            out: list[dict[str, Any]] = []
            for img in distinct_imgs:
                summary = _extract_ocr_from_frame(image_svc, img)
                if summary:
                    out.append(summary)
            return out

        def _run_audio_branch(wav_bytes: bytes | None) -> dict[str, Any]:
            if wav_bytes is None:
                return {
                    "status": "no_audio",
                    "message": (
                        "No audio stream was detected in the uploaded video."
                        if language == "en"
                        else "لا يحتوي الفيديو المرفوع على مسار صوتي قابل للتحليل."
                    ),
                }
            if voice_svc is None:
                return {
                    "status": "model_unavailable",
                    "message": (
                        "Audio stream found, but the voice emotion model is currently unavailable."
                        if language == "en"
                        else "تم رصد مسار صوتي، لكن نموذج تحليل النبرة الصوتية غير متاح حالياً."
                    ),
                }
            try:
                return voice_svc.analyze_audio_bytes(wav_bytes, filename="extracted_audio.wav")
            except Exception:
                return {
                    "status": "invalid",
                    "message": (
                        "The video's audio stream could not be decoded for vocal analysis."
                        if language == "en"
                        else "تعذر فك تشفير المسار الصوتي للفيديو لإجراء تحليل النبرة."
                    ),
                }

        try:
            with tempfile.NamedTemporaryFile(
                prefix="amal_video_in_",
                suffix=f".{detected_format}",
                delete=False,
            ) as tmp_in:
                tmp_in.write(data)
                video_tmp_path = Path(tmp_in.name)

            # Decode metadata + up to MAX_SAMPLED_FRAMES (4) for OCR, and extract audio track.
            sampled_frames, frame_meta = _extract_video_frames_and_info(video_tmp_path)
            audio_wav_bytes = _extract_audio_wav_bytes(video_tmp_path)
            has_audio = audio_wav_bytes is not None

            # Run independent video facial-affect, OCR-only, and voice branches concurrently
            # while `video_tmp_path` is alive, cutting CPU wall-clock wait dramatically.
            with ThreadPoolExecutor(max_workers=3) as pool:
                affect_future = pool.submit(affect_svc.predict_video_path, video_tmp_path) if affect_svc is not None else None
                ocr_future = pool.submit(_run_ocr_branch, sampled_frames) if image_svc is not None else None
                audio_future = pool.submit(_run_audio_branch, audio_wav_bytes)

                if affect_future is not None:
                    affect_result = affect_future.result()
                if ocr_future is not None:
                    ocr_summaries = ocr_future.result()
                audio_analysis = audio_future.result()
        finally:
            if video_tmp_path is not None:
                try:
                    video_tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass

        # 1. Visual Facial-Affect Analysis (AMAL Video Affect v0.1 — 16-frame CPU clip model)
        # Replaces static frame-by-frame ViT FER2013 image classification.
        if affect_result is not None:
            affect_sampled_frames = int(affect_result.get("sampled_frames") or 0)
            frames_with_faces = int(affect_result.get("frames_with_faces") or 0)
            total_faces_detected = frames_with_faces
            raw_probs = affect_result.get("probabilities") or {}
            if frames_with_faces > 0 and raw_probs:
                expression_distribution = {str(k): round(float(v), 4) for k, v in raw_probs.items()}
                probabilities = {str(k): round(float(v), 6) for k, v in raw_probs.items()}
                dominant_expression = str(affect_result.get("top")) if affect_result.get("top") else None
                top_prob_val = affect_result.get("top_probability")
                dominant_confidence = round(float(top_prob_val), 4) if top_prob_val is not None else None
                visual_status = "ok"
            else:
                expression_distribution = {}
                probabilities = {}
                dominant_expression = None
                dominant_confidence = None
                visual_status = "no_faces"
            visual_model_info = affect_result.get("model_info")
            visual_detector_info = affect_result.get("detector_info")
        else:
            affect_sampled_frames = 0
            frames_with_faces = 0
            total_faces_detected = 0
            expression_distribution = {}
            probabilities = {}
            dominant_expression = None
            dominant_confidence = None
            visual_status = "model_unavailable"
            visual_model_info = None
            visual_detector_info = None

        if visual_status == "ok":
            visual_note = RESEARCH_NOTICE_EN if language == "en" else RESEARCH_NOTICE_AR
        elif visual_status == "model_unavailable":
            visual_note = (
                "The video facial-affect model is currently unavailable."
                if language == "en"
                else "نموذج تحليل تعبيرات الوجه للفيديو غير متاح حالياً."
            )
        else:
            visual_note = (
                "No detectable faces were found across the sampled video frames."
                if language == "en"
                else "لم يتم رصد وجوه واضحة في إطارات الفيديو المختارة."
            )

        # 2. OCR + Arabic NLP on extracted on-screen text (OCR-only; no static ViT FER)
        ocr_merged = _deduplicate_ocr_summaries(ocr_summaries)
        if image_svc is not None and hasattr(image_svc, "model_info"):
            ocr_merged["model_info"] = image_svc.model_info.get("ocr")
        else:
            ocr_merged["model_info"] = None

        text_analysis: dict[str, Any] | None = None
        if ocr_merged["has_text"]:
            extracted = ocr_merged["extracted_text"]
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
                            "Extracted on-screen text is too short for reliable linguistic evaluation."
                            if language == "en"
                            else "النص المستخرج من الفيديو قصير جداً ولا يكفي لإجراء تحليل لغوي موثوق."
                        ),
                        "recommendations": [],
                    },
                    "model_info": None,
                }
            else:
                assessment_svc = self._get_assessment_service()
                if assessment_svc is not None:
                    text_analysis = assessment_svc.analyze_text(extracted, language=language, answers=None)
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

        # 3. Extracted Audio Track Analysis (already completed in parallel above)

        has_visual_signal = frames_with_faces > 0 or ocr_merged["has_text"]
        has_audio_signal = audio_analysis.get("status") in ("ok", "uncertain")
        overall_status = "ok" if (has_visual_signal or has_audio_signal) else "no_signal"

        reported_sampled_frames = affect_sampled_frames or frame_meta["sampled_frames"]

        return {
            "status": overall_status,
            "video_info": {
                "format": detected_format,
                "width": frame_meta["width"],
                "height": frame_meta["height"],
                "fps": frame_meta["fps"],
                "duration_sec": frame_meta["duration_sec"],
                "sampled_frames": reported_sampled_frames,
                "has_audio": has_audio,
                "size_bytes": len(data),
            },
            "visual_analysis": {
                "status": visual_status,
                "sampled_frames": affect_sampled_frames,
                "frames_with_faces": frames_with_faces,
                "total_faces_detected": total_faces_detected,
                "dominant_expression": dominant_expression,
                "dominant_confidence": dominant_confidence,
                "expression_distribution": expression_distribution,
                "probabilities": probabilities,
                "timeline": [],
                "note": visual_note,
                "model_info": visual_model_info,
                "detector_info": visual_detector_info,
            },
            "ocr_analysis": ocr_merged,
            "text_analysis": text_analysis,
            "audio_analysis": audio_analysis,
            "disclaimer": {
                "research_prototype": True,
                "non_commercial": True,
                "non_diagnostic": True,
                "measures_facial_expression_only": True,
                "not_depression_detector": True,
                "facial_expression_notice": RESEARCH_NOTICE_EN if language == "en" else RESEARCH_NOTICE_AR,
                "audio_notice": (
                    "Extracted vocal tone indicators reflect a 3-class research prototype (calm, happy, anger_fear) and not a clinical evaluation."
                    if language == "en"
                    else "مؤشرات النبرة الصوتية المستخلصة من مسار الفيديو تعكس نموذجاً بحثياً بثلاث فئات فقط وليست تقييماً سريرياً."
                ),
                "text_analysis_notice": (
                    "Arabic NLP text analysis applies solely to deduplicated on-screen OCR text and is for exploratory awareness only."
                    if language == "en"
                    else "تحليل النص العربي يقتصر على النصوص المستخرجة من الشاشة عبر OCR وهو لأغراض التوعية الاستكشافية فقط."
                ),
            },
            "processing_ms": round((time.perf_counter() - started) * 1000),
        }


def initialize_video_service() -> None:
    """Initialize the VideoAnalysisService singleton once video affect/image/voice services are attempted."""
    global _service, _load_attempted

    with _lock:
        if _load_attempted:
            return
        _load_attempted = True

    from salam_nlp.image.service import get_image_service
    from salam_nlp.voice.service import get_voice_service

    if get_video_affect_service() is None and get_image_service() is None and get_voice_service() is None:
        logger.warning("video_service: no video affect, image OCR, or voice model is available; video endpoint disabled")
        return

    with _lock:
        _service = VideoAnalysisService()
    logger.info("video_service: ready")


def get_video_service() -> VideoAnalysisService | None:
    """Return the loaded VideoAnalysisService singleton, or None if unavailable."""
    return _service


def reset_video_service() -> None:
    """Reset the singleton state (used in unit tests)."""
    global _service, _load_attempted
    with _lock:
        _service = None
        _load_attempted = False
