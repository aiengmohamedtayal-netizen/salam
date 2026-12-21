# AMAL facial-affect model v0.1

Estimates **facial affect** from a face video: six expressions, angry, disgust,
fear, happy, neutral and sad, each with a probability.

**Research prototype only. Non-commercial use only.**
It is **not** a depression detector, not a diagnostic tool and not a clinical
instrument. A sad-looking face is not depression. Do not use it to make decisions
about a person.

**Single corpus.** This version was trained on RAVDESS only. It has not been
trained on, or validated against, any other corpus, and it has not been validated
on Egyptian users or on real-world (non-acted) video.

## What it was trained on

- Corpus: RAVDESS (Zenodo record 1188976), 24 professional actors, North American
  English, acted expressions.
- 4,904 RAVDESS video clips were on disk; **1,884 were usable** after the label
  mapping below.
- Label mapping to the six target emotions: RAVDESS `neutral` maps to `neutral`,
  `happy`, `sad`, `angry`, `fearful` and `disgust` map to `happy`, `sad`, `angry`,
  `fear` and `disgust`. RAVDESS `calm` and `surprised` are **dropped**, because the
  six-emotion set this model targets has no counterpart for them. Song clips are
  included where their emotion is in the mapping.
- Split: **actor-wise**, no actor appears in more than one split.
  - train: actors 01, 02, 05, 06, 08, 09, 11, 13, 14, 18, 19, 20, 21, 22, 23, 24 (16 actors)
  - validation: actors 07, 10, 16, 17 (4 actors)
  - test (held out): actors **03, 04, 12, 15** (4 actors, 320 clips)

## Model

- Frame CNN: EfficientNet-B0 (timm, ImageNet-pretrained), 16 frames sampled
  uniformly across the clip, 224×224 face crops (YuNet detector, 15% margin),
  ImageNet normalization, mean-pooled over the 16 frames, dropout 0.2, linear
  head to 6 classes.
- Training: 20 epochs, AdamW, lr 3e-4, weight decay 0.01, batch 16, balanced
  class weights, cosine schedule, seed 20261215, single T4 GPU.
- Checkpoint selected by **validation macro-F1**: epoch 17, validation macro-F1
  0.7685.

## Results on the held-out actors (test split)

Test actors 03, 04, 12, 15. n = 320 clips. These are real numbers from this run's
`eval.json`.

| metric | value |
| --- | --- |
| accuracy | **0.7500** |
| macro-F1 | **0.7382** |
| majority-class baseline (accuracy) | 0.2000 |
| majority-class baseline (macro-F1) | 0.0556 |

| class | precision | recall | F1 | support |
| --- | --- | --- | --- | --- |
| angry | 0.803 | 0.891 | 0.844 | 64 |
| disgust | 0.547 | 0.906 | 0.682 | 32 |
| fear | 0.804 | 0.641 | 0.713 | 64 |
| happy | 1.000 | 0.734 | 0.847 | 64 |
| neutral | 0.941 | 0.500 | 0.653 | 32 |
| sad | 0.617 | 0.781 | 0.690 | 64 |

Confusion matrix (rows = true, columns = predicted, order angry, disgust, fear,
happy, neutral, sad):

```
true\pred  angry  disgust  fear  happy  neutral  sad
angry         57        0     1      0        1    5
disgust        0       29     1      0        0    2
fear           7        5    41      0        0   11
happy          0       13     0     47        0    4
neutral        5        0     2      0       16    9
sad            2        6     6      0        0   50
```

Where it is weak: `neutral` recall 0.50 (half of the neutral clips go to angry or
sad), `disgust` precision 0.547 (happy clips are read as disgust), and `fear`
recall 0.641. Treat anything in those three classes as a hint, not a result.

## How to use it

```python
from predict import AffectModel

model = AffectModel("best.pt")          # CPU by default, pass device="cuda" if you have one
out = model.predict("clip.mp4")
print(out)
# {'angry': 0.0004, 'disgust': 0.0001, 'fear': 0.0000, 'happy': 0.0000,
#  'neutral': 0.0000, 'sad': 0.9995, 'top': 'sad', 'top_probability': 0.9995}
```

From a shell:

```bash
python predict.py clip.mp4 --checkpoint best.pt
```

The input is a video file containing a face (mp4/flv/avi/mov). The largest face in
each sampled frame is used; frames with no detection reuse the last good crop. If
a clip is shorter than 16 sampled frames the last frame repeats.

Requirements: Python 3, `torch`, `timm`, `opencv-python-headless`, `numpy`.
The Colab environment that trained this used torch 2.14.1, timm 1.0.32 and
opencv 4.14.0; the checkpoint loads and runs on CPU.

## Files

| file | what it is |
| --- | --- |
| `best.pt` | the checkpoint (state dict + config + label order), epoch 17 |
| `predict.py` | inference module: `AffectModel.predict(path)` returns the six probabilities |
| `labels.json` | label order and input description |
| `eval.json`, `eval.md` | the full evaluation output this card's numbers come from |
| `face_detection_yunet_2023mar.onnx` | the face detector used for the crops |

## Limits worth saying out loud

- Acted expressions from 24 North American actors; real faces, other cultures and
  spontaneous expression are out of scope.
- Single corpus, so the accuracy above is RAVDESS accuracy, not "accuracy on
  people".
- Frame-level mean pooling ignores motion; a clip-level temporal model is the next
  step, not this.
- No calibration, no confidence thresholding, no rejection of non-face video.
- Research and non-commercial use only. RAVDESS has its own terms of use; this
  package does not redistribute any audio or video from it.
