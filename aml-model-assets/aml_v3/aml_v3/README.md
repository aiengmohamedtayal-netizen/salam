# aml_v3: multi-dataset loader and speaker-aware evaluation (design and plumbing only)

Pure Python + numpy + pandas (PyYAML optional for yaml configs). No audio is downloaded, no model is loaded, no GPU is used.
It never touches the v2 research run or its files. Tested: `python3 -m unittest discover -s tests` (22 tests).

## What it does
1. `build`: adapters turn each dataset's own metadata into one **unified manifest** (original and canonical labels side by side).
2. `check`: validates the manifest, audio metadata, duplicates, speaker/label distributions, label quality, licenses.
3. `plan`: makes **StratifiedGroupKFold-by-speaker** splits with per-speaker caps, runs **leakage checks**, and preserves everything under `runs/<run_id>/`.
4. `evaluate`: scores a predictions file against a run's splits (speaker-aware, cohort-separated).
5. `verify`: confirms a run's artifacts are unchanged.

```
python3 -m aml_v3 build    --spec examples/build_spec.json --out manifest.csv
python3 -m aml_v3 check    --manifest manifest.csv [--annotations ann.csv] [--audio-root DIR --check-files]
python3 -m aml_v3 plan     --manifest manifest.csv --config examples/config_human_model3.json --runs-dir runs [--annotations ann.csv]
python3 -m aml_v3 evaluate --runs-dir runs --run-id RUN --predictions preds.csv [--perf perf.json]
python3 -m aml_v3 verify   --runs-dir runs --run-id RUN
```
Exit code is 1 when any finding has severity `error`. **No training may start from a run that has errors.**

## Manifest contract (`aml_v3/schema.py` is the source of truth)
One row per audio clip. **Empty means unknown. Nothing is guessed or filled.** Required to load: `sample_id, dataset_id, audio_path, original_label, annotation_type, usage_type`.

| Group | Columns |
|---|---|
| Identity / audio | sample_id, dataset_id, dataset_version, audio_path, original_filename, checksum_sha256, audio_fingerprint, duration_s, sample_rate, channels, file_format |
| Language | language, dialect (verbatim), dialect_group (derived: egyptian / msa / other_dialect / unknown) |
| Speaker | speaker_local_id (as the dataset defines it), speaker_identity_id (only from an explicit alias file), **speaker_key** (derived, global), gender, age, text_id |
| Labels | original_label (never overwritten), canonical_label + label_map_version (from versioned map, NA when no documented mapping), label_source |
| Annotation | annotation_type, annotation_method, n_annotators, agreement, **cohort** (derived) |
| Use / license | usage_type, license, license_evidence_url, license_verified_on, commercial_use, consent_notes, source_url, provenance_note, quality_status |
| Unknowns | unknown_fields (derived list of expected fields that are NA for the row) |

### Globally scoped speaker keys
`speaker_key = "<dataset_id>::<speaker_local_id>"`, so participant 20 in YSED and speaker 20 in another dataset never collide. The same person across datasets is merged **only** by an explicit alias CSV (`dataset_id, speaker_local_id, speaker_identity_id`), which gives `person::<identity>`. Names, voices or timing never merge speakers. Unknown speaker = NA key.

### Annotation types and cohorts (kept strictly apart)
- `human_annotated` and `human_validated` -> cohort `human`. (`human_validated` = acted speech checked by judges, e.g. YSED; `human_annotated` = individual annotators labelled each clip.)
- `pseudo_label` -> cohort `pseudo` (model-generated, e.g. HuBERT). Never equivalent to human labels.
- `synthetic_tts` -> cohort `synthetic`, `usage_type=evaluation_only`, never in any train/val/test of a human or pseudo cohort.
- `unknown` -> cohort `unknown`, excluded from every experiment.
Validation errors: synthetic rows not `evaluation_only`, pseudo rows claiming a human label source (and vice versa), training rows without `commercial_use=yes` (unknown counts as not cleared).

### Human annotators and agreement
Optional annotation table, one row per (sample, annotator): `sample_id, annotator_id, annotator_label_original[, annotator_label_canonical, timestamp]`. Annotator ids are scoped per dataset. `check` computes per-sample majority, tie flag, agreement fraction, per-annotator agreement with majority, and Fleiss' kappa (over clips with the modal rater count; others are counted as dropped). `n_annotators` and `agreement` in the manifest come only from this table. Without it they stay unknown and `check` warns that agreement cannot be verified. A paper's kappa is not stored per clip.

### License evidence
`license`, `license_evidence_url`, `license_verified_on`, `commercial_use` record the **repository license only**. `consent_notes` carries consent/publicity caveats (e.g. YSED: research consent per the paper, voice-use rights beyond that not clarified). Unknown license fields produce warnings; non-cleared rows cannot be training rows.

## Labels
- Versioned maps in `aml_v3/maps/<dataset_id>@<version>.json`. `status` must be `active`; `inactive` maps (Alconost, Emirati: no license/permission) raise an error if the dataset appears. Unmapped original labels give NA canonical and a warning, never a guess.
- Canonical set: neutral, calm, happy, sad, angry, fearful, anxious, stressed (anxious/stressed/calm have no source in any collected dataset).
- **Label regime** (experiment switch, `label_regime`): `canonical8` (separate classes, nothing merged) or `model3` (the v2 model's classes: neutral->calm as the operational mapping `neutral_as_calm` with the documented caveat that Neutral and Calm are not semantically identical, angry+fearful->anger_fear, sad etc. unmapped and excluded from metrics but counted). Custom regimes: a JSON `{"map": {canonical: class}, "note": "..."}` path. Per-label `regime_overrides` handle combined source labels (the v2 pseudo-label `anger_fear` has no canonical8 label).

## Experiment modes (`cohort_mode`)
| mode | train/val | test | other |
|---|---|---|---|
| human_only | human | human, speaker-held-out | pseudo rows excluded |
| pseudo_only | pseudo | pseudo, speaker-held-out (**agreement with pseudo-labels, not accuracy**) | human cohort kept as `human_reference_eval`, never trained on |
| combined | pseudo + human | **human only**, speaker-held-out | pseudo rows of a declared test identity are dropped |
Synthetic is always `external_eval` only.

## Splits
- `stratified_group_kfold` (own implementation of the greedy StratifiedGroupKFold idea, deterministic per seed, no scikit-learn needed; fold assignment can differ from scikit-learn's).
- Group = speaker_key. Unknown speakers: `unknown_speaker_policy=pool` puts all unknown-speaker rows of a dataset into ONE group (so they sit in one role per fold); `exclude` drops them.
- Validation: a second grouped split of the non-test pool. Test speakers never appear in train or val.
- **Per-speaker caps** (`speaker_cap_train`, `speaker_class_cap_train`) apply to TRAIN only, seeded. Capped-out rows get role `train_capped_out`. Test is never capped, so per-speaker results are not biased.
- The split report warns when a class has fewer speaker groups than folds (it then cannot appear in every test fold, and a score for it is not speaker-independent evidence), and reports top-speaker training share.
- Also available: `dialect_filter` (e.g. `["egyptian"]`), clip-length bounds, `allow_inactive_maps`.

## Quality and leakage (`quality.py`)
Audio metadata validation (optionally opens WAV headers with `--check-files`; non-WAV is reported unverified), duplicates (exact checksum, fingerprint, name+duration across datasets), distributions (per dataset/cohort/dialect/label/speaker, speaker dominance, class held by one speaker), label quality. Leakage per fold: speaker, declared identity, identical audio, near-duplicate fingerprint, shared `text_id` (severity configurable, default warn because datasets like YSED reuse 5 sentences for all speakers), synthetic or unknown cohort in train/val/test, cohort-mode violations.

## Evaluation (`evaluate.py`)
Input `predictions.csv`: `sample_id, fold, pred_label` or `p_<class>` columns (argmax). Reports per role (`test`, `human_reference_eval`, `external_eval` kept separate): macro-F1, balanced accuracy, accuracy, majority-class baseline, per-class P/R/F1, confusion, per-fold macro-F1, per-speaker accuracy and balanced accuracy, speaker-macro balanced accuracy, speaker-bootstrap CI. Classes with no true examples are **listed as not measurable**, never scored as 0. The metric meaning is printed per role (pseudo-label agreement / synthetic-only / human labels). Inference speed and GPU memory are not measured here: pass them in `--perf perf.json` and they are recorded with the evaluation.

## Run artifacts
`runs/<run_id>/`: config.json, manifest_snapshot.csv, annotations_snapshot.csv, splits.csv, split_report.json, reports/{quality,duplicates,findings}, README_RUN.md, evaluation/*, ARTIFACTS.<n>.sha256. Files are written once and set read-only; an existing run_id or file is never overwritten; `verify` re-hashes. A failed `plan` creates no run directory.

## Real-data smoke test (metadata only)
With Manus's `ysed_metadata.csv` and `voice-vs-words_metadata.csv`: 1,720 rows, 67 YSED speaker keys, human_only/model3 splits give about 1,129 scored human clips (calm 305, happy 294, anger_fear 530), 303 sad unscored, 288 synthetic external_eval, zero leakage errors, text_overlap warnings only.

## Backbone registry (UNTESTED stub)
`aml_v3/backbones.py` lists XLS-R, WavLM, HuBERT and Whisper with input kind, sample rate and precision notes, `checkpoint: null` (the exact pretrained checkpoint must come from the v2 notebook, it is not guessed), a `perf.json` schema (`perf-template --backbone NAME`, validated by `evaluate --perf`), and `comparison_table()` which ranks only human speaker-held-out test results. It was written without a GPU, never loaded a model, and stores no speed or GPU-memory number: those fields are `null` until a run measures them on real hardware. Pseudo-label and synthetic results are never ranked.
