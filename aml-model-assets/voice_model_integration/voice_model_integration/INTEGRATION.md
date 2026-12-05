# INTEGRATION.md: wire the Aml voice-emotion model into the project

Audience: an AI coding agent. Follow the steps in order. Do not edit the code above the
"integration helpers" line in `inference.py`; it is the exact code that was trained, evaluated and exported.

Status: research prototype. Not final, not production, not a diagnostic tool. Labels are agreement with HuBERT
pseudo-labels, not verified human emotion.

## What is in this folder

| File | Purpose |
|---|---|
| `inference.py` | The model code plus `predict_emotion(audio_path)`. Importable, no UI, no Colab paths. |
| `predict_cli.py` | One-file terminal runner and self-test. |
| `requirements.txt` | Only what inference needs. |
| `app.py` | Optional local Gradio demo (microphone or upload, playback, probabilities). |
| `requirements-demo.txt` | Optional extra: gradio, only for `app.py`. |
| `INTEGRATION.md` | This file. |

The model weights are NOT in this folder. They are in `model_voice_export.zip` (about 314 MB, sha256
`8e268e1f7c2cf09d5551890fa67d0afc11b4e197c1b1caba528b6495cd65b91d`). Unzip it; it creates a folder
`model_voice_export/` containing `config.json`, `model.pt` and others.

## Step 1: place files

```
<project>/voice_model_integration/inference.py
<project>/voice_model_integration/predict_cli.py
<project>/voice_model_integration/requirements.txt
<project>/models/model_voice_export/config.json      <- from the unzipped model_voice_export.zip
<project>/models/model_voice_export/model.pt
```

Any location works. The code finds the model folder in this order:
1. the `model_dir=` argument,
2. the env var `VOICE_MODEL_DIR`,
3. a `model_voice_export/` folder next to `inference.py`.

Optional env var `VOICE_DEVICE` = `cpu` or `cuda`. Default is cuda if available, else cpu. CPU is fine for single clips.

## Step 2: install

```
pip install -r voice_model_integration/requirements.txt
```

Tested with: Python 3.13, torch 2.14.1, transformers 5.24.0, librosa 0.11.0, soundfile 0.14.0, numpy 2.4.6, scipy 1.16.3
(CPU and Tesla T4). Other versions are untested. The model runs fully offline: it rebuilds the Whisper-small encoder
from `config.json` and loads `model.pt`. It does not download anything.

## Step 3: use it

```python
import sys
sys.path.insert(0, "voice_model_integration")          # or install the folder as a package
import inference

result = inference.predict_emotion("clip.wav", model_dir="models/model_voice_export")
```

The first call loads the model (several seconds on CPU) and caches it per (model_dir, device). Later calls reuse it.
For a server, call `inference.load_predictor(model_dir)` once at startup.

## Input

- `audio_path`: a path to an audio file (wav, flac, ogg, mp3, anything soundfile or librosa can read). Raw bytes are not accepted by `predict_emotion`.
- Any sample rate. It is resampled to 16000 Hz internally.
- Any channel count. It is averaged to mono internally.
- Do not pre-process the audio (no extra normalization, no denoising, no trimming). The code applies the same
  preprocessing that was used in training: mono, 16 kHz, zero-mean unit-variance per window, 6 s windows.
- Length: under 0.5 s returns `too_short`. Clips under 1.5 s run but are flagged unreliable. Clips longer than 6 s are
  split into 6 s windows and their probabilities are averaged (weighted by window length). Audio beyond 120 s is truncated.
- Silent audio (RMS below -50 dBFS) returns `silent` and no label.
- The function does not raise on bad audio. It returns a status.

## Output

A dict. The fields to rely on:

```json
{
  "status": "ok",                      // ok | uncertain | silent | too_short | invalid
  "label": "calm",                     // calm | happy | anger_fear, or null when no prediction was made
  "confidence": 0.9964,                // probability of the label, or null
  "probabilities": {"calm": 0.9964, "happy": 0.0028, "anger_fear": 0.0008},   // sums to 1, or null
  "margin_top1_top2": 0.9937,
  "message": "",                       // human-readable reason when status is not ok, plus audio warnings
  "input": {"orig_sr": 16000, "channels": 1, "duration_sec": 5.32},
  "quality": {"duration_sec": 5.32, "rms_db": -24.1, "warnings": []},
  "features": {"f0_median_hz": 0.0, "...": 0.0},   // acoustic descriptors, informational
  "stress_experimental": {"score_0_100": 0, "experimental": true, "validated": false},
  "note": "...", "framing": "..."
}
```

Rules for handling the result:
- Check `status` first. If it is `silent`, `too_short` or `invalid`, `label` and `probabilities` are `null`.
- `uncertain` means top probability is below 0.50. Show the probabilities, but do not act on the label.
- Use only `label` and `probabilities` for the product. Treat `features` and `stress_experimental` as experimental.
  The stress score has no ground truth and must not be shown as a measurement of stress.
- Show the user-facing framing: vocal emotion and well-being indicator, not a psychological or medical result.

## Test with one command

Terminal, one real file (prints full JSON on stdout and a one-line summary on stderr):

```
python voice_model_integration/predict_cli.py clip.wav --model-dir models/model_voice_export
```

Self-test with a synthetic clip (checks the output shape, not accuracy):

```
python voice_model_integration/predict_cli.py --selftest --model-dir models/model_voice_export
```

Expected: the last line on stderr is `SELFTEST PASS`. Exit codes: 0 = ok or uncertain, 2 = silent / too_short / invalid, 1 = error
(missing file or missing model folder).

Checked on the exported model: the CLI result matched the training notebook's in-memory prediction exactly (max probability
difference 0.0); the env-var path gave the same probabilities; a missing model folder, a missing file, a corrupt file,
a silent file and a 0.125 s file all returned the exit codes above.

## Optional: local demo (microphone and upload)

Not needed for integration. Runs on your own machine, serves only on http://127.0.0.1:7860, no public link.

```
pip install -r voice_model_integration/requirements.txt -r voice_model_integration/requirements-demo.txt
python voice_model_integration/app.py --model-dir models/model_voice_export
```

The model folder is resolved like `inference.py`: `--model-dir`, then `VOICE_MODEL_DIR`, then `./model_voice_export` next to `app.py`.
Add `--port N` to change the port. The microphone needs browser permission and works on localhost.
`app.py` only calls `inference.predict_emotion`; it does not change the model code.

## Caveats the integration must keep

1. Labels are HuBERT pseudo-labels from a dataset (OmarAhmedSobhy/egyption-with-emotion-dataset). Scores measure agreement with HuBERT, not real emotion accuracy.
2. The train/test split was random, not speaker independent. The same speaker can appear in train and test, so the test score
   (macro-F1 0.808, 95% CI 0.75 to 0.86, n=382) is probably optimistic for new speakers.
3. Only three classes: calm, happy, anger_fear. Sad and surprised were dropped.
4. The training audio is YouTube-style Egyptian Arabic speech. Phone calls and noisy audio may behave differently. Robustness tests ran on dataset clips, not on human-labeled field recordings.
5. Whisper runs in fp32 on every device on purpose. fp16 overflows to NaN on T4. Do not enable half precision.
6. Do not edit the model code above the integration helpers line. Preprocessing and the model must stay identical to training.
7. This is a research prototype. Do not describe it as production-ready or as a diagnosis.
