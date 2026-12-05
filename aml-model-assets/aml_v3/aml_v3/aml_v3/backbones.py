"""Backbone registry and perf.json schema. UNTESTED: written without a GPU and never run against a model.
It holds metadata only. No weights are downloaded or loaded here, and no speed or memory number is stored."""
import json

STATUS = "UNTESTED (no GPU available when written; nothing here has loaded a model)"

# `checkpoint` is deliberately None: the exact pretrained checkpoint id must be filled in by whoever runs the experiment
# from the v2 notebook, not guessed here. Facts under `v2_facts` were relayed from voice_core.py by the main agent and are
# not re-verified by this package.
REGISTRY = {
    "xlsr": {"family": "XLS-R (wav2vec2 cross-lingual)", "checkpoint": None, "input_kind": "raw_waveform", "sample_rate": 16000,
             "precision": "to be set per run (record in perf.json)", "pooling": "mean over frames", "notes": ""},
    "wavlm": {"family": "WavLM", "checkpoint": None, "input_kind": "raw_waveform", "sample_rate": 16000,
              "precision": "to be set per run (record in perf.json)", "pooling": "mean over frames", "notes": ""},
    "hubert": {"family": "HuBERT", "checkpoint": None, "input_kind": "raw_waveform", "sample_rate": 16000,
               "precision": "to be set per run (record in perf.json)", "pooling": "mean over frames", "notes": ""},
    "whisper": {"family": "Whisper (encoder)", "checkpoint": None, "input_kind": "log_mel_80_bins_30s_padded", "sample_rate": 16000,
                "precision": "fp32 recommended: the v2 run hit NaN embeddings in fp16", "pooling": "mean over frames",
                "notes": "custom whisper_logmel in v2 (STFT 400 Hann, hop 160, 80 mel, log10, clamp 8 dB below max, (x+4)/4)"},
}
V2_FACTS = {"classes": ["calm", "happy", "anger_fear"], "window_s": 6.0, "sr": 16000,
            "head": "Linear(hidden,256)-ReLU-Dropout(0.2)-Linear(256,3) on mean-pooled frames",
            "source": "relayed from voice_core.py, not verified here"}

PERF_SCHEMA = {
    "required": ["backbone", "checkpoint_sha256", "device", "precision"],
    "optional_numbers": ["inference_ms_per_clip", "inference_ms_p95", "peak_gpu_mem_mb", "batch_size", "n_clips_timed", "warmup_clips"],
    "notes": "Numbers must be measured by the run on real hardware. null = not measured. Never fill from estimates.",
}


def perf_template(backbone):
    return {"backbone": backbone, "checkpoint_sha256": None, "device": None, "precision": None, "torch_version": None,
            "batch_size": None, "n_clips_timed": None, "warmup_clips": None,
            "inference_ms_per_clip": None, "inference_ms_p95": None, "peak_gpu_mem_mb": None, "measured_on": None}


def validate_perf(perf):
    """Return a list of problems. Missing numbers are fine (not measured); wrong types and unknown backbones are not."""
    if perf is None:
        return []
    p = []
    for k in PERF_SCHEMA["required"]:
        if k not in perf or perf[k] in (None, ""):
            p.append(f"perf.{k} missing (allowed only when the run did not record it; it will be reported as unknown)")
    if perf.get("backbone") not in (None, *REGISTRY):
        p.append(f"perf.backbone '{perf.get('backbone')}' not in registry {sorted(REGISTRY)}")
    for k in PERF_SCHEMA["optional_numbers"]:
        v = perf.get(k)
        if v is not None and (not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0):
            p.append(f"perf.{k} must be a non-negative number or null")
    return p


def comparison_table(evals):
    """evals: {backbone: evaluation dict from evaluate()}. Returns rows for a comparison; perf numbers stay null when unmeasured.
    Ranking by macro-F1 on the human speaker-held-out test only. Synthetic and pseudo results are never ranked here."""
    rows = []
    for b, rep in evals.items():
        t = rep["roles"].get("test")
        coh = set(t["cohorts"]) if t else set()
        rows.append(dict(backbone=b, test_cohorts=sorted(coh), n=t["pooled"]["n"] if t else None,
                         macro_f1=t["pooled"]["macro_f1"] if t and coh == {"human"} else None,
                         balanced_accuracy=t["pooled"]["balanced_accuracy"] if t and coh == {"human"} else None,
                         speaker_macro_balanced_accuracy=t["speaker_macro_balanced_accuracy"] if t and coh == {"human"} else None,
                         inference_ms_per_clip=rep.get("perf", {}).get("inference_ms_per_clip"),
                         peak_gpu_mem_mb=rep.get("perf", {}).get("peak_gpu_mem_mb"),
                         perf_problems=validate_perf(rep.get("perf") or None)))
    return rows
