"""
compare_e5_heldout.py — Trains `intfloat/multilingual-e5-small` + calibrated scikit-learn
classifier strictly on `hf_emotone_ar_train.json` (using 5-fold CV on train only for
C selection) and compares it side-by-side against the current production
`arabic_text_cpu_bundle.joblib` on the exact same held-out `hf_emotone_ar_test.json`.

Writes `comparison_report.json` and optionally exports the upgraded hybrid bundle +
`eval.json` (only after creating a backup of the old bundle and only if Macro-F1 > baseline).
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any

import joblib
import numpy as np
from sentence_transformers import SentenceTransformer
from sklearn.calibration import CalibratedClassifierCV
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedKFold, cross_val_score
from sklearn.svm import LinearSVC

_EVAL_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _EVAL_DIR.parents[1]
_API_DIR = _REPO_ROOT / "api"
for _p in (str(_EVAL_DIR), str(_API_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from evaluate_bundle import (  # noqa: E402
    DEFAULT_BUNDLE_PATH,
    _compute_classification_metrics,
    evaluate_bundle_on_samples,
)
from salam_nlp.assessment.model import ArabicTextBundleModel  # noqa: E402
from schema import load_raw_records, validate_records  # noqa: E402

EMBEDDING_MODEL_ID = "intfloat/multilingual-e5-small"


def _encode_e5(encoder: SentenceTransformer, texts: list[str]) -> np.ndarray:
    inputs = [f"query: {t}" for t in texts]
    return encoder.encode(
        inputs,
        batch_size=64,
        normalize_embeddings=True,
        show_progress_bar=False,
    )


def _select_best_train_classifier(x_train: np.ndarray, y_train: np.ndarray, seed: int = 42) -> tuple[str, Any, float]:
    """Select regularization C strictly via 5-fold CV on train split (never touching test)."""
    skf = StratifiedKFold(n_splits=5, shuffle=True, random_state=seed)
    best_name = ""
    best_cv_f1 = -1.0
    best_est: Any = None

    candidates = [
        ("logreg_c1", LogisticRegression(C=1.0, max_iter=1000, class_weight="balanced", random_state=seed)),
        ("logreg_c2", LogisticRegression(C=2.0, max_iter=1000, class_weight="balanced", random_state=seed)),
        ("logreg_c4", LogisticRegression(C=4.0, max_iter=1000, class_weight="balanced", random_state=seed)),
        ("linearsvc_c05", LinearSVC(C=0.5, class_weight="balanced", random_state=seed)),
        ("linearsvc_c1", LinearSVC(C=1.0, class_weight="balanced", random_state=seed)),
    ]
    for name, est in candidates:
        scores = cross_val_score(est, x_train, y_train, cv=skf, scoring="f1_macro")
        mean_f1 = float(np.mean(scores))
        if mean_f1 > best_cv_f1:
            best_cv_f1 = mean_f1
            best_name = name
            best_est = est

    calibrated = CalibratedClassifierCV(best_est, cv=5, method="sigmoid")
    calibrated.fit(x_train, y_train)
    return best_name, calibrated, round(best_cv_f1, 4)


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare TF-IDF bundle vs E5-small on held-out test set.")
    parser.add_argument("--train", default=str(_EVAL_DIR / "data" / "hf_emotone_ar_train.json"))
    parser.add_argument("--test", default=str(_EVAL_DIR / "data" / "hf_emotone_ar_test.json"))
    parser.add_argument("--bundle", default=str(DEFAULT_BUNDLE_PATH))
    parser.add_argument("--promote", action="store_true", help="Backup old bundle and promote E5 model if Macro-F1 improves")
    args = parser.parse_args()

    train_raw, train_sha = load_raw_records(Path(args.train))
    test_raw, test_sha = load_raw_records(Path(args.test))
    train_samples, _ = validate_records(train_raw, require_verified=True, default_split="train")
    test_samples, _ = validate_records(test_raw, require_verified=True, default_split="test")
    # Also run combined leakage check across both files
    validate_records(train_raw + test_raw, require_verified=True)

    bundle_path = Path(args.bundle)
    old_model = ArabicTextBundleModel(bundle_path)
    old_eval = evaluate_bundle_on_samples(old_model, test_samples, dataset_sha256=test_sha, split="test")

    # Also compute effective old metrics treating abstained predictions as misses vs answered-only
    try:
        encoder = SentenceTransformer(EMBEDDING_MODEL_ID, device="cpu", local_files_only=True)
    except Exception:
        encoder = SentenceTransformer(EMBEDDING_MODEL_ID, device="cpu")
    x_tr = _encode_e5(encoder, [s.normalized_text for s in train_samples])
    y_tr = np.array([s.label for s in train_samples], dtype=np.int64)
    x_te = _encode_e5(encoder, [s.normalized_text for s in test_samples])
    y_te = [s.label for s in test_samples]

    best_name, e5_clf, train_cv_f1 = _select_best_train_classifier(x_tr, y_tr)
    e5_probs = e5_clf.predict_proba(x_te)[:, 1].tolist()
    e5_preds = [1 if p >= 0.5 else 0 for p in e5_probs]

    e5_combined = _compute_classification_metrics(y_te, e5_preds, e5_probs)
    e5_combined["total_split_samples"] = len(test_samples)
    e5_combined["abstained_count"] = 0
    e5_combined["abstention_rate"] = 0.0

    # Dialect breakdown for E5
    e5_per_dialect: dict[str, Any] = {}
    for dialect in sorted({s.dialect for s in test_samples}):
        idxs = [i for i, s in enumerate(test_samples) if s.dialect == dialect]
        e5_per_dialect[dialect] = _compute_classification_metrics(
            [y_te[i] for i in idxs],
            [e5_preds[i] for i in idxs],
            [e5_probs[i] for i in idxs],
        )

    old_c = old_eval["combined"]
    comparison = {
        "dataset": {
            "train_samples": len(train_samples),
            "test_samples": len(test_samples),
            "train_sha256": train_sha,
            "test_sha256": test_sha,
        },
        "old_tfidf_bundle": {
            "accuracy_on_answered": old_c["accuracy"],
            "macro_f1_on_answered": old_c["macro_f1"],
            "answered_n": old_c["n"],
            "abstained_count": old_c["abstained_count"],
            "abstention_rate": old_c["abstention_rate"],
            "egyptian_macro_f1": (old_eval["per_dialect"].get("egyptian") or {}).get("macro_f1"),
        },
        "new_e5_small": {
            "embedding_model": EMBEDDING_MODEL_ID,
            "selected_head": best_name,
            "train_5fold_cv_macro_f1": train_cv_f1,
            "accuracy": e5_combined["accuracy"],
            "macro_f1": e5_combined["macro_f1"],
            "answered_n": e5_combined["n"],
            "abstained_count": 0,
            "abstention_rate": 0.0,
            "egyptian_macro_f1": (e5_per_dialect.get("egyptian") or {}).get("macro_f1"),
        },
        "e5_wins_macro_f1": e5_combined["macro_f1"] > old_c["macro_f1"],
    }

    (_EVAL_DIR / "comparison_report.json").write_text(
        json.dumps(comparison, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(json.dumps(comparison, indent=2, ensure_ascii=False))

    if args.promote:
        if not comparison["e5_wins_macro_f1"]:
            print("E5 Macro-F1 did NOT exceed old bundle; keeping old bundle untouched.")
            return

        # 1. Backup existing production bundle
        backup_path = bundle_path.with_suffix(".joblib.bak")
        if not backup_path.exists():
            shutil.copy2(bundle_path, backup_path)
            print(f"Backed up old bundle to {backup_path}")

        # 2. Save upgraded hybrid bundle preserving vectorizer+svd+model for TriModal/XAI
        #    while placing `semantic_classifier` + `semantic_model_name` for primary scoring.
        raw_old_bundle = joblib.load(backup_path)
        upgraded_bundle = dict(raw_old_bundle)
        upgraded_bundle["semantic_model_name"] = EMBEDDING_MODEL_ID
        upgraded_bundle["semantic_classifier"] = e5_clf
        upgraded_bundle["semantic_head_name"] = best_name
        upgraded_bundle["model_version"] = "arabic-text-e5-small-v1"
        joblib.dump(upgraded_bundle, bundle_path, compress=3)
        print(f"Saved upgraded E5 bundle to {bundle_path}")

        # 3. Write verified eval.json alongside the upgraded bundle
        eval_payload = {
            "model_name": "arabic-text-e5-small-calibrated",
            "embedding_model": EMBEDDING_MODEL_ID,
            "selected_head": best_name,
            "dataset_id": "KFUPM-JRCAI/emotone_ar_experimental",
            "split": "test",
            "dataset_sha256": test_sha,
            "combined": e5_combined,
            "per_dialect": e5_per_dialect,
            "baseline_comparison": comparison["old_tfidf_bundle"],
            "non_diagnostic": True,
        }
        eval_out = bundle_path.parent / "eval.json"
        eval_out.write_text(json.dumps(eval_payload, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Wrote verified {eval_out}")


if __name__ == "__main__":
    main()
