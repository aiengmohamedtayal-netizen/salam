"""
experiment_semantic.py — Offline, non-invasive scikit-learn benchmark comparing:
  1. TF-IDF (word + char_wb n-grams) + TruncatedSVD + Calibrated LinearSVC
  2. Dense Arabic Semantic Embeddings (`intfloat/multilingual-e5-small`) + Calibrated Classifier

Runs StratifiedKFold cross-validation strictly inside each fold (no data leakage) and
writes a comparison report JSON without modifying any production model artifact.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.calibration import CalibratedClassifierCV
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, f1_score
from sklearn.model_selection import StratifiedKFold
from sklearn.pipeline import FeatureUnion, Pipeline
from sklearn.svm import LinearSVC

_EVAL_DIR = Path(__file__).resolve().parent
if str(_EVAL_DIR) not in sys.path:
    sys.path.insert(0, str(_EVAL_DIR))

from schema import TextEvalSample, load_raw_records, validate_records  # noqa: E402

DEFAULT_EMBEDDING_MODEL = "intfloat/multilingual-e5-small"


def _build_tfidf_pipeline(max_features: int = 35000, svd_dim: int = 256, seed: int = 42) -> Pipeline:
    """Word + character subword TF-IDF pipeline to capture Egyptian spelling variants."""
    features = FeatureUnion(
        [
            ("word_tfidf", TfidfVectorizer(ngram_range=(1, 2), max_features=max_features, sublinear_tf=True)),
            ("char_tfidf", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), max_features=max_features, sublinear_tf=True)),
        ]
    )
    return Pipeline(
        [
            ("features", features),
            ("svd", TruncatedSVD(n_components=svd_dim, random_state=seed)),
            ("clf", CalibratedClassifierCV(LinearSVC(random_state=seed), cv=3)),
        ]
    )


def run_cv_comparison(
    samples: list[TextEvalSample],
    *,
    n_splits: int = 5,
    embedding_model_name: str = DEFAULT_EMBEDDING_MODEL,
    include_semantic: bool = True,
    seed: int = 42,
) -> dict[str, Any]:
    """Run leak-free StratifiedKFold CV comparing TF-IDF+SVD+SVC vs E5 semantic embeddings."""
    texts = [s.normalized_text for s in samples]
    y = np.array([s.label for s in samples], dtype=np.int64)
    if len(set(y.tolist())) < 2:
        raise ValueError("Need at least two classes (0 and 1) to run StratifiedKFold comparison.")

    min_class_count = min(int(np.sum(y == 0)), int(np.sum(y == 1)))
    effective_splits = min(n_splits, min_class_count)
    if effective_splits < 2:
        raise ValueError("Each class must have at least 2 samples for cross-validation.")

    skf = StratifiedKFold(n_splits=effective_splits, shuffle=True, random_state=seed)
    splits = list(skf.split(texts, y))

    tfidf_oof = np.zeros_like(y)
    for train_idx, val_idx in splits:
        x_tr = [texts[i] for i in train_idx]
        x_va = [texts[i] for i in val_idx]
        y_tr = y[train_idx]
        # Adapt SVD dim safely on tiny datasets while using 256 on full corpora
        svd_dim = min(256, max(2, len(x_tr) - 1))
        pipe = _build_tfidf_pipeline(svd_dim=svd_dim, seed=seed)
        pipe.fit(x_tr, y_tr)
        tfidf_oof[val_idx] = pipe.predict(x_va)

    results: dict[str, Any] = {
        "n_samples": len(samples),
        "cv_folds": effective_splits,
        "tfidf_word_char_svd_svc": {
            "accuracy": round(float(accuracy_score(y, tfidf_oof)), 4),
            "macro_f1": round(float(f1_score(y, tfidf_oof, average="macro", zero_division=0)), 4),
        },
    }

    if include_semantic:
        from sentence_transformers import SentenceTransformer

        try:
            encoder = SentenceTransformer(embedding_model_name, device="cpu", local_files_only=True)
        except Exception:
            encoder = SentenceTransformer(embedding_model_name, device="cpu")
        e5_inputs = [f"passage: {t}" for t in texts]
        embeddings = encoder.encode(e5_inputs, normalize_embeddings=True, show_progress_bar=False)

        sem_oof = np.zeros_like(y)
        for train_idx, val_idx in splits:
            clf = CalibratedClassifierCV(
                LogisticRegression(max_iter=1000, class_weight="balanced", random_state=seed),
                cv=min(3, min_class_count),
            )
            clf.fit(embeddings[train_idx], y[train_idx])
            sem_oof[val_idx] = clf.predict(embeddings[val_idx])

        results["semantic_e5_small_logreg"] = {
            "embedding_model": embedding_model_name,
            "accuracy": round(float(accuracy_score(y, sem_oof)), 4),
            "macro_f1": round(float(f1_score(y, sem_oof, average="macro", zero_division=0)), 4),
        }

    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Offline comparison of TF-IDF+SVD vs Arabic semantic embeddings.")
    parser.add_argument("--dataset", required=True, help="Path to labeled .json, .jsonl, or .csv dataset")
    parser.add_argument("--out", required=True, help="Output JSON report path")
    parser.add_argument("--folds", type=int, default=5, help="Number of StratifiedKFold splits")
    parser.add_argument("--no-semantic", action="store_true", help="Skip SentenceTransformer embedding branch")
    args = parser.parse_args()

    raw_records, sha256 = load_raw_records(Path(args.dataset))
    samples, quality = validate_records(raw_records)
    report = run_cv_comparison(samples, n_splits=args.folds, include_semantic=not args.no_semantic)
    report["dataset_sha256"] = sha256
    report["data_quality"] = quality

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
