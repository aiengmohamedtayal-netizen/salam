# Findings — Arabic Text Model Inspection

- **Production Bundle**: `salam-app/colab_outputs-20261202T132502Z-1-001/colab_outputs/arabic_text_cpu_bundle.joblib`
  - `TfidfVectorizer`: `12,401` 1–2 n-gram terms (`max_features=35000`).
  - `TruncatedSVD`: `256` components (`explained_variance_ratio_.sum() = 0.2944`).
  - `CalibratedClassifierCV(LinearSVC)`: `3` CV folds, binary classes `[0, 1]`.
- **Preprocessing Contract (`salam_nlp/assessment/preprocess.py`)**:
  - `normalize_for_bundle(text)` strips tashkeel and tatweel only; preserves `أ/إ/آ`, `ة`, `ى` to match TF-IDF vocabulary.
  - Abstains (`matched_tokens < 2`) when fewer than 2 terms match the 12,401-term vocabulary.
- **Semantic Model Cached in Runtime**:
  - Radar already uses `intfloat/multilingual-e5-small`, making it the ideal zero-extra-download candidate for `experiment_semantic.py` side-by-side benchmarking.
