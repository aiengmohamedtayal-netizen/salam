# voice_core.py - shared code for training AND inference (model voice / Aml speech emotion).
# One preprocessing path, used by the notebook and by the exported model. No prior model existed;
# the encoder is wav2vec2-xls-r-300m by default and can be swapped through the config dict.
import io, json, os
import numpy as np
import torch
import torch.nn as nn

SR = 16000
CLASSES = ["calm", "happy", "anger_fear"]
PREPROC = {
    "sr": SR,                    # target sampling rate
    "mono": True,                # channels averaged
    "normalize": "zero_mean_unit_var",   # applied per segment, after cropping
    "win_sec": 6.0,              # window length used for training crops and inference windows
    "min_sec": 0.5,              # shorter audio is rejected
    "min_tail_sec": 1.0,         # a trailing window shorter than this is dropped (unless it is the only one)
    "silence_rms_db": -50.0,     # whole-clip RMS below this = silent (on a -1..1 scale)
    "max_sec_inference": 120.0,  # longer audio is truncated with a warning
}


# ---------------------------------------------------------------- audio io + preprocessing
def load_audio(src):
    # src: file path or bytes. Returns (float32 mono waveform at SR, info dict). Raises on unreadable audio.
    import soundfile as sf
    import librosa
    data = io.BytesIO(src) if isinstance(src, (bytes, bytearray)) else src
    try:
        y, sr = sf.read(data, dtype="float32", always_2d=True)
        channels = y.shape[1]
        y = y.mean(1)
    except Exception:
        if not isinstance(src, (bytes, bytearray)):
            y, sr = librosa.load(src, sr=None, mono=False)
            channels = 1 if y.ndim == 1 else y.shape[0]
            y = y if y.ndim == 1 else y.mean(0)
        else:
            raise
    if sr != SR:
        y = librosa.resample(y, orig_sr=sr, target_sr=SR)
    y = np.nan_to_num(y.astype(np.float32), nan=0.0, posinf=0.0, neginf=0.0)
    return y, {"orig_sr": int(sr), "channels": int(channels), "duration_sec": round(len(y) / SR, 3)}


def normalize_segment(y):
    y = np.asarray(y, dtype=np.float32)
    return (y - y.mean()) / (y.std() + 1e-7)


def make_windows(y, win_sec=None, min_tail_sec=None):
    win = int((win_sec or PREPROC["win_sec"]) * SR)
    tail = int((min_tail_sec or PREPROC["min_tail_sec"]) * SR)
    if len(y) <= win:
        return [y]
    out = [y[s:s + win] for s in range(0, len(y), win) if len(y[s:s + win]) >= tail]
    return out or [y[:win]]


def quality_report(y):
    # y: float waveform at SR (not normalized). Returns metrics and human-readable warnings.
    import librosa
    dur = len(y) / SR
    rms = float(np.sqrt(np.mean(y ** 2)) + 1e-10)
    rms_db = 20 * np.log10(rms)
    peak = float(np.max(np.abs(y))) if len(y) else 0.0
    clip_ratio = float(np.mean(np.abs(y) >= 0.999)) if len(y) else 0.0
    frames = librosa.feature.rms(y=y, frame_length=1024, hop_length=512)[0] if len(y) >= 1024 else np.array([rms])
    fdb = 20 * np.log10(frames + 1e-10)
    dyn_range_db = float(np.percentile(fdb, 90) - np.percentile(fdb, 10))   # small value = constant noise floor / no speech gaps
    silence_ratio = float(np.mean(fdb < (np.percentile(fdb, 95) - 35)))
    warns = []
    if dur < PREPROC["min_sec"]:
        warns.append("too_short")
    elif dur < 1.5:
        warns.append("very_short_clip_unreliable")
    if rms_db < PREPROC["silence_rms_db"]:
        warns.append("silent_or_near_silent")
    if peak < 0.02:
        warns.append("very_low_amplitude")
    if clip_ratio > 0.001:
        warns.append("clipping")
    if dyn_range_db < 8 and rms_db >= PREPROC["silence_rms_db"]:
        warns.append("possible_constant_noise_or_no_pauses")
    if dur > PREPROC["max_sec_inference"]:
        warns.append("truncated_to_max_length")
    return {"duration_sec": round(dur, 2), "rms_db": round(rms_db, 1), "peak": round(peak, 3),
            "clip_ratio": round(clip_ratio, 4), "dyn_range_db": round(dyn_range_db, 1),
            "silence_ratio": round(silence_ratio, 3), "warnings": warns}


# ---------------------------------------------------------------- model
# Backbone spec (dict): {"name": HF id, "kind": "wav2vec2" | "whisper", "encoder_config": dict or None}
# kind "wav2vec2" covers wav2vec2 / XLS-R / HuBERT / WavLM (anything AutoModel loads and that takes raw audio).
# kind "whisper" uses only the Whisper encoder on log-mel features. Every backbone gets the same preprocessed waveform.
def build_encoder(bb):
    from transformers import AutoConfig, AutoModel, WhisperConfig, WhisperModel
    kind = bb["kind"]
    if bb.get("encoder_config") is not None:                      # rebuild architecture offline (export / debug)
        d = dict(bb["encoder_config"])
        if kind == "whisper":
            from transformers.models.whisper.modeling_whisper import WhisperEncoder
            return WhisperEncoder(WhisperConfig.from_dict(d))
        mt = d.pop("model_type")
        return AutoModel.from_config(AutoConfig.for_model(mt, **d))
    if kind == "whisper":
        enc = WhisperModel.from_pretrained(bb["name"]).encoder       # real pretrained weights, decoder dropped
        return enc
    return AutoModel.from_pretrained(bb["name"], layerdrop=0.0, mask_time_prob=0.05)


_MEL = {}
def whisper_logmel(x, n_mels=80):
    # Log-mel as in OpenAI Whisper (n_fft 400, hop 160, 80 mels, 30 s padded). x: (B, T) normalized waveform on any device.
    import librosa
    n = 30 * SR
    x = x[:, :n]
    if x.shape[1] < n:
        x = torch.nn.functional.pad(x, (0, n - x.shape[1]))
    win = torch.hann_window(400, device=x.device)
    st = torch.stft(x.float(), 400, 160, window=win, return_complex=True)
    mag = st[..., :-1].abs() ** 2
    key = (n_mels, str(x.device))
    if key not in _MEL:
        _MEL[key] = torch.from_numpy(librosa.filters.mel(sr=SR, n_fft=400, n_mels=n_mels)).to(x.device).float()
    mel = _MEL[key] @ mag
    lg = torch.clamp(mel, min=1e-10).log10()
    lg = torch.maximum(lg, lg.amax(dim=(1, 2), keepdim=True) - 8.0)
    return (lg + 4.0) / 4.0


class EmotionNet(nn.Module):
    def __init__(self, encoder, n_classes=3, head_hidden=256, dropout=0.2, kind="wav2vec2"):
        super().__init__()
        self.encoder, self.kind = encoder, kind
        h = encoder.config.hidden_size if kind == "wav2vec2" else encoder.config.d_model
        self.hidden = h
        self.head = nn.Sequential(nn.Linear(h, head_hidden), nn.ReLU(), nn.Dropout(dropout), nn.Linear(head_hidden, n_classes))

    def embed(self, x, mask):
        lengths = mask.sum(1)
        if self.kind == "whisper":
            feats = whisper_logmel(x, getattr(self.encoder.config, "num_mel_bins", 80))
            out = self.encoder(feats).last_hidden_state                       # (B, 1500, H) for 30 s
            flen = torch.clamp((lengths + 319) // 320, 1, out.shape[1])        # 50 frames/s
        else:
            use_mask = getattr(self.encoder.config, "feat_extract_norm", "layer") == "layer"   # base models (group norm) were trained without a mask
            out = self.encoder(x, attention_mask=mask if use_mask else None).last_hidden_state
            flen = torch.clamp(self.encoder._get_feat_extract_output_lengths(lengths), 1, out.shape[1])
        fmask = (torch.arange(out.shape[1], device=out.device)[None] < flen[:, None]).unsqueeze(-1).to(out.dtype)
        return (out * fmask).sum(1) / fmask.sum(1).clamp(min=1)

    def forward(self, x, mask):
        return self.head(self.embed(x, mask))


def pad_batch(segments):
    L = max(len(s) for s in segments)
    x = np.zeros((len(segments), L), np.float32)
    m = np.zeros((len(segments), L), np.int64)
    for i, s in enumerate(segments):
        x[i, :len(s)] = s
        m[i, :len(s)] = 1
    return torch.from_numpy(x), torch.from_numpy(m)


@torch.no_grad()
def forward_windows(model, y, device, amp=False, want_embed=False, batch=8):
    # THE inference path. y: waveform at SR (already loaded, unnormalized). Returns (mean probs, mean embedding or None).
    model.eval()
    if getattr(model, "kind", None) == "whisper":
        amp = False   # whisper fp16 overflows on T4 (NaN): always fp32
    wins = make_windows(y)
    probs, embs, weights = [], [], []
    for s in range(0, len(wins), batch):
        chunk = wins[s:s + batch]
        x, m = pad_batch([normalize_segment(w) for w in chunk])
        with torch.autocast(device_type="cuda", dtype=torch.float16, enabled=amp):
            e = model.embed(x.to(device), m.to(device))
            lo = model.head(e)
        probs.append(torch.softmax(lo.float(), -1).cpu().numpy())
        if want_embed:
            embs.append(e.float().cpu().numpy())
        weights += [len(w) for w in chunk]
    P = np.concatenate(probs)
    w = np.array(weights, dtype=np.float64)
    w /= w.sum()
    pm = (P * w[:, None]).sum(0)
    em = (np.concatenate(embs) * w[:, None]).sum(0) if want_embed else None
    return pm, em


# ---------------------------------------------------------------- vocal features + experimental stress indicator
FEATURE_NAMES = ["f0_median_hz", "f0_std_semitones", "voiced_ratio", "energy_db_mean", "energy_cv",
                 "pause_ratio", "onset_rate_per_sec"]


def acoustic_features(y):
    # Cheap, deterministic features (librosa.yin for F0, energy gate for voicing). Returns dict of floats / None.
    import librosa
    y = np.asarray(y, dtype=np.float32)
    f = {k: None for k in FEATURE_NAMES}
    if len(y) < 2048:
        return f
    hop = 512
    rms = librosa.feature.rms(y=y, frame_length=2048, hop_length=hop)[0]
    f0 = librosa.yin(y, fmin=65, fmax=400, sr=SR, frame_length=2048, hop_length=hop)
    n = min(len(rms), len(f0))
    rms, f0 = rms[:n], f0[:n]
    gate = rms > max(np.percentile(rms, 50), 1e-4)
    f0v = f0[gate]
    if len(f0v) >= 5:
        f["f0_median_hz"] = float(np.median(f0v))
        f["f0_std_semitones"] = float(np.std(12 * np.log2(f0v / np.median(f0v))))
    f["voiced_ratio"] = float(np.mean(gate))
    f["energy_db_mean"] = float(20 * np.log10(np.mean(rms) + 1e-10))
    f["energy_cv"] = float(np.std(rms) / (np.mean(rms) + 1e-10))
    intervals = librosa.effects.split(y, top_db=30)
    voiced_sec = sum(e - s for s, e in intervals) / SR
    f["pause_ratio"] = float(1 - voiced_sec / (len(y) / SR))
    onsets = librosa.onset.onset_detect(y=y, sr=SR, hop_length=hop)
    f["onset_rate_per_sec"] = float(len(onsets) / max(voiced_sec, 0.2))
    return f


def experimental_stress_indicator(probs, feats, norms=None):
    # EXPERIMENTAL. Not validated against any stress ground truth, not a medical measure.
    # 0.5 * P(anger_fear) + 0.25 * pitch variability + 0.25 * energy variability,
    # each variability scaled to 0..1 with dataset percentiles (norms) when available.
    def scale(name, v, fallback_hi):
        if v is None:
            return 0.0
        lo, hi = (norms or {}).get(name, (0.0, fallback_hi))
        return float(np.clip((v - lo) / max(hi - lo, 1e-6), 0, 1))
    p_af = float(probs[CLASSES.index("anger_fear")])
    pv = scale("f0_std_semitones", feats.get("f0_std_semitones"), 6.0)
    ev = scale("energy_cv", feats.get("energy_cv"), 1.0)
    score = 0.5 * p_af + 0.25 * pv + 0.25 * ev
    return {"score_0_100": int(round(100 * score)), "experimental": True, "validated": False,
            "components": {"p_anger_fear": round(p_af, 3), "pitch_variability_scaled": round(pv, 3),
                           "energy_variability_scaled": round(ev, 3)},
            "note": "Experimental heuristic. Not a medical or psychological measurement."}


# ---------------------------------------------------------------- predictor
class EmotionPredictor:
    def __init__(self, model, cfg, device="cpu", amp=False):
        self.model, self.cfg, self.device, self.amp = model.to(device).eval(), cfg, device, amp
        self.classes = cfg.get("classes", CLASSES)
        self.conf_threshold = cfg.get("conf_threshold", 0.5)
        self.norms = cfg.get("feature_norms")

    @classmethod
    def from_export(cls, export_dir, device=None):
        with open(os.path.join(export_dir, "config.json")) as fh:
            cfg = json.load(fh)
        device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        bb = dict(cfg["backbone"]);
        enc = build_encoder(bb)
        model = EmotionNet(enc, len(cfg["classes"]), cfg["head_hidden"], cfg["head_dropout"], kind=bb["kind"])
        sd = torch.load(os.path.join(export_dir, "model.pt"), map_location="cpu")
        model.load_state_dict(sd["state_dict"])
        return cls(model, cfg, device=device, amp=(device == "cuda"))

    def predict_waveform(self, y):
        return forward_windows(self.model, y, self.device, self.amp)[0]

    def predict_emotion(self, audio_path):
        res = {"status": "ok", "label": None, "confidence": None, "probabilities": None,
               "quality": None, "features": None, "stress_experimental": None, "message": ""}
        try:
            y, info = load_audio(audio_path)
        except Exception as e:
            res.update(status="invalid", message=f"could not read audio: {type(e).__name__}")
            return res
        res["input"] = info
        if len(y) > int(PREPROC["max_sec_inference"] * SR):
            y = y[: int(PREPROC["max_sec_inference"] * SR)]
            q = quality_report(y)
            q["warnings"].append("truncated_to_max_length")
        else:
            q = quality_report(y)
        res["quality"] = q
        if "too_short" in q["warnings"]:
            res.update(status="too_short", message=f"audio shorter than {PREPROC['min_sec']}s")
            return res
        if "silent_or_near_silent" in q["warnings"]:
            res.update(status="silent", message="audio is silent or almost silent, no prediction made")
            return res
        probs = self.predict_waveform(y)
        order = np.argsort(-probs)
        res["probabilities"] = {c: round(float(p), 4) for c, p in zip(self.classes, probs)}
        res["label"] = self.classes[int(order[0])]
        res["confidence"] = round(float(probs[order[0]]), 4)
        res["margin_top1_top2"] = round(float(probs[order[0]] - probs[order[1]]), 4)
        feats = acoustic_features(y)
        res["features"] = {k: (None if v is None else round(v, 3)) for k, v in feats.items()}
        res["stress_experimental"] = experimental_stress_indicator(probs, feats, self.norms)
        if res["confidence"] < self.conf_threshold:
            res["status"] = "uncertain"
            res["message"] = f"confidence {res['confidence']:.2f} is below {self.conf_threshold}; treat the label as unreliable"
        if q["warnings"]:
            res["message"] = (res["message"] + " | " if res["message"] else "") + "audio warnings: " + ", ".join(q["warnings"])
        res["note"] = "Label = agreement with HuBERT pseudo-labels learned from the dataset, not verified human emotion."
        res["framing"] = "Vocal emotion and well-being indicators for Aml. Not a psychological, medical or diagnostic result."
        return res


# ---------------------------------------------------------------- integration helpers
# Everything ABOVE this line is the exact code that was trained, evaluated and exported. Do not edit it.
# Everything below only adds a model-path argument / env var and a cached module-level predict_emotion().
_PREDICTORS = {}


def default_model_dir():
    # 1) env var VOICE_MODEL_DIR  2) ./model_voice_export next to this file
    return os.environ.get("VOICE_MODEL_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "model_voice_export")


def load_predictor(model_dir=None, device=None):
    # Loads once per (model_dir, device) and caches. device: "cpu" | "cuda" | None (env VOICE_DEVICE, else cuda if available).
    d = os.path.abspath(model_dir or default_model_dir())
    dev = device or os.environ.get("VOICE_DEVICE") or None
    for fname in ("config.json", "model.pt"):
        if not os.path.isfile(os.path.join(d, fname)):
            raise FileNotFoundError(f"model file missing: {os.path.join(d, fname)} (unzip model_voice_export.zip, then pass model_dir=... or set VOICE_MODEL_DIR)")
    key = (d, dev)
    if key not in _PREDICTORS:
        _PREDICTORS[key] = EmotionPredictor.from_export(d, device=dev)
    return _PREDICTORS[key]


def predict_emotion(audio_path, model_dir=None, device=None):
    # Main entry point. audio_path: path to a wav/flac/ogg/mp3 file (anything soundfile or librosa can read).
    # Returns the result dict (see INTEGRATION.md). Never raises on bad audio: check result["status"].
    return load_predictor(model_dir, device).predict_emotion(audio_path)
