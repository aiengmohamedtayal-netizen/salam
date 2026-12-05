# Unknown until real data is present

Model and pipeline (v2 facts relayed from voice_core.py are NOT re-verified by this code):
- Whether the v2 Egyptian pseudo-label file uses the exact strings calm / happy / anger_fear. The map `egyptian_pseudo@v1` ASSUMES them. Mismatches show up as `unmapped_original_label` warnings.
- Column names of the real Egyptian metadata. Needs a `generic` adapter colmap once the file is seen. No speaker ids for that file are assumed beyond the 4 speakers reported.
- Egyptian dataset license, consent and commercial clearance: unknown. Rows stay uncleared (cannot be training rows) until a license is recorded.

YSED:
- Gender code meaning (01/02), true speaker count (67 observed IDs; source says 71 or 68), whether participant 20 is one person.
- Per-judge labels and per-clip agreement: not in the delivery, so `n_annotators` and `agreement` stay unknown. Only the paper's claim (6 judges, 4/6, kappa 0.9) exists.
- Consent scope for voice use beyond research; creators not asked.

Audio:
- Nothing here opened audio. Decode success, true durations, clipping, silence, actual sample rates, channel layout and checksums versus the files are unverified until `check --check-files` runs against the real files (and non-WAV needs a decoder).
- Near-duplicate audio across datasets cannot be found without `audio_fingerprint` values, which no delivered metadata has.

Cross-dataset people:
- Whether any speaker appears in more than one dataset. Only a declared alias file can say so.

Evaluation:
- Inference speed and GPU memory: measured by whoever runs the model, passed in as `--perf`.
- Whether speaker-independent scores are meaningful for classes with few speakers: shown by the split report once real speaker counts exist (v2 Egyptian: 4 speakers, 392 of 398 anger/fear clips from one).
- Backbone comparison: only an UNTESTED registry stub and perf.json schema exist (aml_v3/backbones.py). Checkpoint ids, speed and GPU memory are unknown until a GPU run.

Not covered, by decision: Alconost, Emirati and any non-licensed set (their maps are `inactive`).
