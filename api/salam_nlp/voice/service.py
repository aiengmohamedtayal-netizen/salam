"""
service.py — Singleton loader, audio validator/decoder, and thread-safe inference wrapper
for the external Whisper Small voice emotion research prototype.

- Imports the team's external `voice_model_integration/inference.py` without duplicating
  or modifying model architecture or weights.
- Loads the model ONCE at application startup via `initialize_voice_model()`.
- Enforces CPU float32 inference by default (no AMP / float16).
- Serializes concurrent inference requests with a thread-safe lock.
- Validates actual audio file signatures (magic bytes) and transcodes compressed formats
  (MP3, M4A, WebM, or soundfile-incompatible containers) via `imageio-ffmpeg` into
  temporary PCM WAV files, always cleaning up temp files in `finally`.
- PRIVACY: Never persists uploaded audio and never logs audio content, filenames, or
  prediction labels.
"""
from __future__ import annotations

import importlib.util
import logging
import os
import subprocess
import tempfile
from pathlib import Path
from threading import Lock
from types import ModuleType
from typing import Any

logger = logging.getLogger("amal.voice.service")

_API_ROOT = Path(__file__).resolve().parents[2]
_lock = Lock()
_service: VoiceEmotionService | None = None
_load_attempted = False
_inference_module_cache: dict[Path, ModuleType] = {}

SUPPORTED_FORMATS = frozenset({"wav", "mp3", "m4a", "ogg", "flac", "webm"})
_NATIVE_SOUNDFILE_FORMATS = frozenset({"wav", "flac", "ogg"})
_EXTENSION_TO_FORMAT: dict[str, str] = {
    ".wav": "wav",
    ".wave": "wav",
    ".mp3": "mp3",
    ".m4a": "m4a",
    ".mp4": "m4a",
    ".ogg": "ogg",
    ".oga": "ogg",
    ".opus": "ogg",
    ".flac": "flac",
    ".webm": "webm",
}
_ISO_BMFF_AUDIO_BRANDS = frozenset(
    {b"M4A ", b"M4B ", b"mp42", b"isom", b"iso2", b"mp41", b"qt  ", b"3gp4", b"3gp5"}
)
_FFMPEG_TIMEOUT_SECONDS = 20

RESEARCH_DISCLAIMER_NOTE = (
    "Research prototype: labels reflect agreement with HuBERT-generated pseudo-labels "
    "across 3 classes (calm, happy, anger_fear) from spoken Arabic, not verified human emotion "
    "or clinical ground truth. Softmax scores are relative model outputs, not calibrated probabilities "
    "of correctness; non-speech vocalizations (e.g. crying) and a 'sad' class are not supported."
)
RESEARCH_DISCLAIMER_FRAMING = (
    "Vocal emotion and well-being indicator for Aml. Not a medical diagnosis, "
    "psychological assessment, or scientifically validated measurement of actual emotional state."
)

# Empirical Speech / OOD Gate thresholds measured across spoken Arabic clips vs. crying, music, and noise.
_MIN_ENC_TEMPORAL_STD = 0.98
_MAX_EMBEDDING_NORM = 28.0
_BORDERLINE_ENC_TEMPORAL_STD = 1.02
_BORDERLINE_EMBEDDING_NORM = 25.0
_EXTREME_LOGIT_THRESHOLD = 6.5
_MAX_NOISE_FLATNESS = 0.35
_MIN_SPEECH_DMFCC_STD = 8.5
_MIN_ZCR_STD_FOR_TONAL = 0.025


class AudioValidationError(Exception):
    """Base error for uploaded audio validation or decoding failures."""


class UnsupportedAudioFormatError(AudioValidationError):
    """Raised when actual file bytes do not match a supported audio container format."""


class InvalidAudioError(AudioValidationError):
    """Raised when an audio payload is corrupt, empty, or cannot be decoded."""


def _resolve_path(raw_path: str | None) -> Path | None:
    cleaned = (raw_path or "").strip()
    if not cleaned:
        return None
    candidate = Path(cleaned)
    if not candidate.is_absolute():
        candidate = (_API_ROOT / candidate).resolve()
    return candidate


def _load_external_inference_module(integration_dir: Path) -> ModuleType:
    inference_file = (integration_dir / "inference.py").resolve()
    if not inference_file.is_file():
        raise FileNotFoundError("External voice inference module not found.")

    cached = _inference_module_cache.get(inference_file)
    if cached is not None:
        return cached

    spec = importlib.util.spec_from_file_location("aml_external_voice_inference", str(inference_file))
    if spec is None or spec.loader is None:
        raise ImportError("Could not create module spec for external voice inference.")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _inference_module_cache[inference_file] = module
    return module


def detect_audio_format(header: bytes) -> str | None:
    """Detect audio container format from actual leading file bytes (magic signatures)."""
    if len(header) < 4:
        return None

    # WAV: RIFF....WAVE or RF64....WAVE
    if len(header) >= 12 and header[:4] in (b"RIFF", b"RF64") and header[8:12] == b"WAVE":
        return "wav"

    # FLAC: fLaC
    if header[:4] == b"fLaC":
        return "flac"

    # OGG: OggS
    if header[:4] == b"OggS":
        return "ogg"

    # WebM / Matroska: EBML header 0x1A45DFA3
    if header[:4] == b"\x1a\x45\xdf\xa3":
        return "webm"

    # M4A / MP4 ISO BMFF: ....ftyp<brand>
    if len(header) >= 12 and header[4:8] == b"ftyp":
        major_brand = header[8:12]
        if major_brand in _ISO_BMFF_AUDIO_BRANDS or b"M4A " in header[:64]:
            return "m4a"
        return None

    # MP3: ID3 tag header or valid MPEG Audio Layer I/II/III frame sync
    if header[:3] == b"ID3":
        return "mp3"
    if header[0] == 0xFF and (header[1] & 0xE0) == 0xE0:
        version_bits = (header[1] >> 3) & 0x03
        layer_bits = (header[1] >> 1) & 0x03
        # version_bits != 1 (reserved) and layer_bits != 0 (reserved)
        if version_bits != 1 and layer_bits != 0:
            return "mp3"

    return None


def validate_audio_bytes(data: bytes, filename: str | None = None) -> str:
    """
    Validate uploaded audio bytes against actual container signatures and declared extension.
    Returns canonical detected format ('wav', 'mp3', 'm4a', 'ogg', 'flac', 'webm').
    """
    if not data:
        raise InvalidAudioError("Uploaded audio payload is empty.")

    detected = detect_audio_format(data[:64])
    if detected is None or detected not in SUPPORTED_FORMATS:
        raise UnsupportedAudioFormatError(
            "Unsupported audio format. Supported formats: WAV, MP3, M4A, OGG, FLAC, and WebM."
        )

    if filename:
        ext = Path(filename).suffix.lower()
        if ext:
            expected = _EXTENSION_TO_FORMAT.get(ext)
            if expected is None or expected != detected:
                raise UnsupportedAudioFormatError(
                    "Uploaded file extension does not match its actual audio content."
                )

    return detected


def _can_read_with_soundfile(path: Path) -> bool:
    import soundfile as sf

    try:
        info = sf.info(str(path))
        return info.frames > 0 and info.samplerate > 0
    except (OSError, RuntimeError, ValueError):
        return False


def _transcode_to_pcm_wav(input_path: Path, output_wav_path: Path) -> None:
    """
    Transcode compressed/container audio into uncompressed PCM float32 WAV using
    imageio-ffmpeg without altering sample rate, channel layout, or amplitude.
    """
    import imageio_ffmpeg

    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    cmd = [
        ffmpeg_exe,
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(input_path),
        "-vn",
        "-c:a",
        "pcm_f32le",
        "-f",
        "wav",
        str(output_wav_path),
    ]
    try:
        completed = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=_FFMPEG_TIMEOUT_SECONDS,
            check=False,
            shell=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise InvalidAudioError("Audio decoding timed out.") from exc
    except OSError as exc:
        raise InvalidAudioError("Audio decoder is unavailable.") from exc

    if completed.returncode != 0 or not output_wav_path.is_file() or output_wav_path.stat().st_size < 44:
        raise InvalidAudioError("The uploaded audio file could not be decoded.")


def _compute_acoustic_speech_signals(y: Any, sr: int = 16000) -> dict[str, float]:
    """Compute lightweight acoustic indicators distinguishing articulated speech from noise/tones."""
    import librosa
    import numpy as np

    arr = np.asarray(y, dtype=np.float32)
    yn = (arr - arr.mean()) / (arr.std() + 1e-7)
    flat = float(np.mean(librosa.feature.spectral_flatness(y=yn, n_fft=512, hop_length=256)[0]))
    zcr_std = float(np.std(librosa.feature.zero_crossing_rate(y=yn, frame_length=512, hop_length=256)[0]))
    mfcc = librosa.feature.mfcc(y=yn, sr=sr, n_mfcc=13, n_fft=512, hop_length=256)
    dmfcc_std = float(np.std(np.diff(mfcc[1:], axis=1))) if mfcc.shape[1] > 1 else 0.0

    rms_env = librosa.feature.rms(y=yn, frame_length=512, hop_length=160)[0]
    if len(rms_env) >= 8:
        rms_centered = rms_env - np.mean(rms_env)
        freqs = np.fft.rfftfreq(len(rms_centered), d=0.01)
        spec = np.abs(np.fft.rfft(rms_centered)) ** 2
        total_mod = float(np.sum(spec[freqs >= 0.5]) + 1e-9)
        syllable_mod_ratio = float(np.sum(spec[(freqs >= 2.5) & (freqs <= 8.0)])) / total_mod
    else:
        syllable_mod_ratio = 0.0

    return {
        "spectral_flatness": round(flat, 4),
        "zcr_std": round(zcr_std, 4),
        "mfcc_delta_std": round(dmfcc_std, 3),
        "syllable_mod_ratio": round(syllable_mod_ratio, 4),
    }


def evaluate_speech_ood_gate(
    acoustic: dict[str, float],
    enc_temporal_std: float | None = None,
    embedding_norm: float | None = None,
    max_logit: float | None = None,
) -> dict[str, Any]:
    """
    Evaluate whether an audio clip matches spoken speech within the 3-class model scope.
    Low speech detection triggers `out_of_scope` without claiming a specific sound category (e.g. crying).
    """
    reasons: list[str] = []
    flat = acoustic.get("spectral_flatness", 0.0)
    zcr_std = acoustic.get("zcr_std", 1.0)
    dmfcc_std = acoustic.get("mfcc_delta_std", 99.0)

    if flat >= _MAX_NOISE_FLATNESS and dmfcc_std < 10.5:
        reasons.append("high_spectral_flatness")
    if dmfcc_std < _MIN_SPEECH_DMFCC_STD and zcr_std < _MIN_ZCR_STD_FOR_TONAL:
        reasons.append("low_articulation_dynamics")
    if enc_temporal_std is not None and enc_temporal_std < _MIN_ENC_TEMPORAL_STD:
        reasons.append("low_temporal_speech_dynamics")
    if embedding_norm is not None and embedding_norm > _MAX_EMBEDDING_NORM:
        reasons.append("embedding_out_of_domain")

    metrics: dict[str, float] = dict(acoustic)
    if enc_temporal_std is not None:
        metrics["enc_temporal_std"] = round(enc_temporal_std, 4)
    if embedding_norm is not None:
        metrics["embedding_norm"] = round(embedding_norm, 3)
    if max_logit is not None:
        metrics["max_logit"] = round(max_logit, 3)

    if reasons:
        return {
            "decision": "out_of_scope",
            "is_speech": False,
            "gate": "out_of_scope",
            "reasons": reasons,
            "metrics": metrics,
        }

    abstain_reasons: list[str] = []
    if max_logit is not None and max_logit > _EXTREME_LOGIT_THRESHOLD:
        abstain_reasons.append("extreme_uncalibrated_logit")
    if (
        enc_temporal_std is not None
        and embedding_norm is not None
        and enc_temporal_std < _BORDERLINE_ENC_TEMPORAL_STD
        and embedding_norm > _BORDERLINE_EMBEDDING_NORM
    ):
        abstain_reasons.append("borderline_speech_manifold")

    if abstain_reasons:
        return {
            "decision": "abstained",
            "is_speech": True,
            "gate": "abstained",
            "reasons": abstain_reasons,
            "metrics": metrics,
        }

    return {
        "decision": "pass",
        "is_speech": True,
        "gate": "pass",
        "reasons": [],
        "metrics": metrics,
    }


class VoiceEmotionService:
    """
    Thread-safe wrapper around the external Whisper Small EmotionPredictor.
    Serializes inference calls, applies speech/OOD abstention gates, and guarantees temp cleanup.
    """

    def __init__(
        self,
        predictor: Any,
        model_dir: Path,
        device_name: str,
        inference_mod: ModuleType | None = None,
    ) -> None:
        self._predictor = predictor
        self._model_dir = model_dir
        self._device_name = device_name
        self._inference_mod = inference_mod
        self._infer_lock = Lock()
        cfg = getattr(predictor, "cfg", {}) or {}
        self._model_version = str(cfg.get("model_version", "model-voice-v1"))
        backbone = cfg.get("backbone") or {}
        self._backbone_name = str(backbone.get("name", "openai/whisper-small"))
        self._classes = list(getattr(predictor, "classes", ["calm", "happy", "anger_fear"]))

    @property
    def device_name(self) -> str:
        return self._device_name

    @property
    def model_info(self) -> dict[str, Any]:
        return {
            "model_version": self._model_version,
            "backbone": self._backbone_name,
            "device": self._device_name,
            "classes": self._classes,
        }

    def analyze_audio_bytes(self, data: bytes, filename: str | None = None) -> dict[str, Any]:
        """
        Validate, decode (transcoding if required), and run Whisper Small emotion inference.
        All temporary files are deleted in `finally`. Never returns `stress_experimental`.
        """
        detected_format = validate_audio_bytes(data, filename=filename)

        raw_tmp_path: Path | None = None
        wav_tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                prefix="amal_voice_in_",
                suffix=f".{detected_format}",
                delete=False,
            ) as tmp_in:
                tmp_in.write(data)
                raw_tmp_path = Path(tmp_in.name)

            inference_path = raw_tmp_path
            needs_transcode = detected_format not in _NATIVE_SOUNDFILE_FORMATS or not _can_read_with_soundfile(
                raw_tmp_path
            )
            if needs_transcode:
                with tempfile.NamedTemporaryFile(
                    prefix="amal_voice_wav_",
                    suffix=".wav",
                    delete=False,
                ) as tmp_wav:
                    wav_tmp_path = Path(tmp_wav.name)
                _transcode_to_pcm_wav(raw_tmp_path, wav_tmp_path)
                inference_path = wav_tmp_path

            with self._infer_lock:
                raw_result = self._run_guarded_inference(inference_path)

            return self._format_result(raw_result)
        finally:
            for path in (wav_tmp_path, raw_tmp_path):
                if path is not None:
                    try:
                        if path.exists():
                            os.unlink(path)
                    except OSError:
                        logger.warning("voice_service: failed to remove temporary file")

    def _run_guarded_inference(self, inference_path: Path) -> dict[str, Any]:
        """Run speech/OOD detection alongside exact external model inference without altering weights."""
        inf = self._inference_mod
        pred = self._predictor
        if inf is None or not hasattr(pred, "model") or pred.model is None:
            return pred.predict_emotion(str(inference_path))

        import numpy as np
        import torch

        try:
            y, info = inf.load_audio(str(inference_path))
        except Exception as exc:
            return {"status": "invalid", "message": f"could not read audio: {type(exc).__name__}"}

        if len(y) > int(inf.PREPROC["max_sec_inference"] * inf.SR):
            y = y[: int(inf.PREPROC["max_sec_inference"] * inf.SR)]
            q = inf.quality_report(y)
            q["warnings"].append("truncated_to_max_length")
        else:
            q = inf.quality_report(y)

        if "too_short" in q["warnings"]:
            return {
                "status": "too_short",
                "input": info,
                "quality": q,
                "message": f"audio shorter than {inf.PREPROC['min_sec']}s",
            }
        if "silent_or_near_silent" in q["warnings"]:
            return {
                "status": "silent",
                "input": info,
                "quality": q,
                "message": "audio is silent or almost silent, no prediction made",
            }

        acoustic = _compute_acoustic_speech_signals(y, sr=inf.SR)
        pre_gate = evaluate_speech_ood_gate(acoustic)
        if pre_gate["decision"] == "out_of_scope":
            return {
                "status": "out_of_scope",
                "input": info,
                "quality": q,
                "speech_detection": {
                    "is_speech": False,
                    "gate": "out_of_scope",
                    "reasons": pre_gate["reasons"],
                    "metrics": pre_gate["metrics"],
                },
                "message": (
                    "No reliable spoken-speech signal detected. Non-speech audio (such as noise, tones, or music) "
                    "is outside the scope of the 3-class speech model."
                ),
            }

        wins = inf.make_windows(y)
        pred.model.eval()
        probs_list: list[np.ndarray] = []
        weights: list[int] = []
        temp_stds: list[float] = []
        emb_norms: list[float] = []
        max_logits: list[float] = []
        n_mels = getattr(pred.model.encoder.config, "num_mel_bins", 80)

        with torch.no_grad():
            for w in wins:
                x, m = inf.pad_batch([inf.normalize_segment(w)])
                x_dev = x.to(pred.device)
                m_dev = m.to(pred.device)
                feats_mel = inf.whisper_logmel(x_dev, n_mels)
                enc_out = pred.model.encoder(feats_mel).last_hidden_state
                lengths = m_dev.sum(1)
                flen = torch.clamp((lengths + 319) // 320, 1, enc_out.shape[1])
                valid_len = int(flen[0].item())
                enc_valid = enc_out[0, :valid_len]
                temp_stds.append(float(enc_valid.std(dim=0).mean().item()) if valid_len > 1 else 0.0)

                fmask = (torch.arange(enc_out.shape[1], device=enc_out.device)[None] < flen[:, None]).unsqueeze(-1).to(enc_out.dtype)
                emb = (enc_out * fmask).sum(1) / fmask.sum(1).clamp(min=1)
                emb_norms.append(float(emb.norm().item()))
                lo = pred.model.head(emb)
                max_logits.append(float(lo.max().item()))
                probs_list.append(torch.softmax(lo.float(), -1).cpu().numpy())
                weights.append(len(w))

        w_arr = np.array(weights, dtype=np.float64)
        w_norm = w_arr / w_arr.sum()
        mean_probs = (np.concatenate(probs_list, axis=0) * w_norm[:, None]).sum(axis=0)
        weighted_temp_std = float(np.sum(np.array(temp_stds) * w_norm))
        weighted_emb_norm = float(np.sum(np.array(emb_norms) * w_norm))
        weighted_max_logit = float(np.sum(np.array(max_logits) * w_norm))

        gate = evaluate_speech_ood_gate(
            acoustic,
            enc_temporal_std=weighted_temp_std,
            embedding_norm=weighted_emb_norm,
            max_logit=weighted_max_logit,
        )
        if gate["decision"] == "out_of_scope":
            return {
                "status": "out_of_scope",
                "input": info,
                "quality": q,
                "speech_detection": {
                    "is_speech": False,
                    "gate": "out_of_scope",
                    "reasons": gate["reasons"],
                    "metrics": gate["metrics"],
                },
                "message": (
                    "Audio falls outside the spoken-speech domain supported by this model "
                    "(non-verbal vocalizations, music, or background noise are not classified)."
                ),
            }

        if gate["decision"] == "abstained":
            return {
                "status": "abstained",
                "input": info,
                "quality": q,
                "speech_detection": {
                    "is_speech": True,
                    "gate": "abstained",
                    "reasons": gate["reasons"],
                    "metrics": gate["metrics"],
                },
                "message": "The model abstained because acoustic/embedding reliability criteria were not met.",
            }

        order = np.argsort(-mean_probs)
        probabilities = {c: round(float(p), 4) for c, p in zip(pred.classes, mean_probs)}
        top_label = pred.classes[int(order[0])]
        top_conf = round(float(mean_probs[order[0]]), 4)
        margin = round(float(mean_probs[order[0]] - mean_probs[order[1]]), 4)
        feats = inf.acoustic_features(y)
        clean_feats = {k: (None if v is None else round(v, 3)) for k, v in feats.items()}

        status = "ok"
        message = ""
        if top_conf < pred.conf_threshold or margin < 0.12:
            status = "uncertain"
            message = f"confidence {top_conf:.2f} / margin {margin:.2f} is below reliability threshold; treat the label as unreliable"
        if q["warnings"]:
            message = (message + " | " if message else "") + "audio warnings: " + ", ".join(q["warnings"])

        return {
            "status": status,
            "label": top_label,
            "confidence": top_conf,
            "margin_top1_top2": margin,
            "probabilities": probabilities,
            "input": info,
            "quality": q,
            "features": clean_feats,
            "speech_detection": {
                "is_speech": True,
                "gate": "uncertain" if status == "uncertain" else "pass",
                "reasons": [],
                "metrics": gate["metrics"],
            },
            "message": message,
        }

    def _format_result(self, raw: dict[str, Any]) -> dict[str, Any]:
        status = str(raw.get("status", "invalid"))
        if status not in ("ok", "uncertain", "silent", "too_short", "out_of_scope", "abstained", "invalid"):
            status = "invalid"

        if status == "invalid":
            raise InvalidAudioError("The uploaded audio file could not be decoded.")

        has_prediction = status in ("ok", "uncertain")
        speech_detection = raw.get("speech_detection")
        if speech_detection is None and has_prediction:
            speech_detection = {
                "is_speech": True,
                "gate": "uncertain" if status == "uncertain" else "pass",
                "reasons": [],
                "metrics": None,
            }

        return {
            "status": status,
            "label": raw.get("label") if has_prediction else None,
            "confidence": raw.get("confidence") if has_prediction else None,
            "margin": raw.get("margin_top1_top2") if has_prediction else None,
            "probabilities": raw.get("probabilities") if has_prediction else None,
            "input_info": raw.get("input"),
            "quality": raw.get("quality"),
            "features": raw.get("features") if has_prediction else None,
            "speech_detection": speech_detection,
            "message": str(raw.get("message") or ""),
            "disclaimer": {
                "research_prototype": True,
                "label_source": "HuBERT pseudo-labels",
                "note": str(raw.get("note") or RESEARCH_DISCLAIMER_NOTE),
                "framing": str(raw.get("framing") or RESEARCH_DISCLAIMER_FRAMING),
            },
            "model_info": self.model_info,
        }


def initialize_voice_model(
    model_dir: str | None = None,
    integration_dir: str | None = None,
    device_preference: str | None = None,
) -> None:
    """
    Load the external Whisper Small voice emotion model once into the global singleton.
    Logs errors without raising so unrelated API features still start cleanly.
    """
    global _service, _load_attempted

    from app.config import settings

    with _lock:
        if _load_attempted:
            return
        _load_attempted = True

    raw_model_dir = settings.voice_model_dir if model_dir is None else model_dir
    raw_integration_dir = settings.voice_integration_dir if integration_dir is None else integration_dir
    pref_device = (settings.voice_device if device_preference is None else device_preference) or "cpu"

    resolved_model_dir = _resolve_path(raw_model_dir)
    resolved_integration_dir = _resolve_path(raw_integration_dir)

    if resolved_model_dir is None or not resolved_model_dir.is_dir():
        logger.warning("voice_service: voice model directory not configured or missing")
        return

    if resolved_integration_dir is None or not resolved_integration_dir.is_dir():
        logger.warning("voice_service: voice integration directory not configured or missing")
        return

    device_arg = "cpu" if pref_device == "cpu" else (None if pref_device == "auto" else pref_device)
    try:
        inference_mod = _load_external_inference_module(resolved_integration_dir)
        predictor = inference_mod.load_predictor(model_dir=str(resolved_model_dir), device=device_arg)
        # Whisper runs strictly in float32 on every device (never enable AMP / fp16).
        predictor.model.float()
        predictor.amp = False
        actual_device = str(getattr(predictor, "device", "cpu"))
        service = VoiceEmotionService(
            predictor=predictor,
            model_dir=resolved_model_dir,
            device_name=actual_device,
            inference_mod=inference_mod,
        )
        with _lock:
            _service = service
        logger.info("voice_service: ready (device=%s)", actual_device)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, ImportError) as exc:
        logger.error("voice_service: failed to load — %s", type(exc).__name__)


def get_voice_service() -> VoiceEmotionService | None:
    """Return the loaded VoiceEmotionService singleton, or None if unavailable."""
    return _service


def reset_voice_service() -> None:
    """Reset the singleton state (used in unit tests)."""
    global _service, _load_attempted
    with _lock:
        _service = None
        _load_attempted = False
