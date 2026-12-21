"""
evaluate_bundle.py — Held-out evaluation harness for AMAL's production Arabic text
bundle (`arabic_text_cpu_bundle.joblib`).

Non-invasive: loads the existing production bundle read-only and applies the exact
production preprocessing (`normalize_for_bundle`) and `matched_tokens >= 2` abstention
gate to generate a verified `eval.json` report.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.metrics import (
    accuracy_score,
    brier_score_loss,
    confusion_matrix,
    f1_score,
    precision_recall_fscore_support,
)

_EVAL_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _EVAL_DIR.parents[1]
_API_DIR = _REPO_ROOT / "api"
for _p in (str(_EVAL_DIR), str(_API_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from salam_nlp.assessment.model import ArabicTextBundleModel  # noqa: E402
from schema import TextEvalSample, load_raw_records, validate_records  # noqa: E402

DEFAULT_BUNDLE_PATH = _REPO_ROOT / "colab_outputs-20261202T132502Z-1-001" / "colab_outputs" / "arabic_text_cpu_bundle.joblib"
CLASS_NAMES = {0: "balanced", 1: "distress"}


def _compute_classification_metrics(
    y_true: list[int],
    y_pred: list[int],
    y_prob: list[float],
) -> dict[str, Any]:
    labels = [0, 1]
    acc = float(accuracy_score(y_true, y_pred))
    macro_f1 = float(f1_score(y_true, y_pred, labels=labels, average="macro", zero_division=0))
    weighted_f1 = float(f1_score(y_true, y_pred, labels=labels, average="weighted", zero_division=0))
    prec, rec, f1_arr, sup = precision_recall_fscore_support(
        y_true, y_pred, labels=labels, zero_division=0
    )
    cm = confusion_matrix(y_true, y_pred, labels=labels).tolist()
    brier = float(brier_score_loss(y_true, y_prob)) if len(set(y_true)) > 1 else None

    per_class = {
        CLASS_NAMES[lbl]: {
            "label": lbl,
            "precision": round(float(prec[idx]), 4),
            "recall": round(float(rec[idx]), 4),
            "f1": round(float(f1_arr[idx]), 4),
            "support": int(sup[idx]),
        }
        for idx, lbl in enumerate(labels)
    }

    counts = Counter(y_true)
    maj_label = max(counts, key=counts.get)
    maj_preds = [maj_label] * len(y_true)
    maj_acc = float(accuracy_score(y_true, maj_preds))
    maj_f1 = float(f1_score(y_true, maj_preds, labels=labels, average="macro", zero_division=0))

    return {
        "n": len(y_true),
        "accuracy": round(acc, 4),
        "macro_f1": round(macro_f1, 4),
        "weighted_f1": round(weighted_f1, 4),
        "brier_score": round(brier, 4) if brier is not None else None,
        "per_class": per_class,
        "confusion_matrix": cm,
        "labels": [CLASS_NAMES[0], CLASS_NAMES[1]],
        "majority_baseline": {
            "majority_class": CLASS_NAMES[maj_label],
            "accuracy": round(maj_acc, 4),
            "macro_f1": round(maj_f1, 4),
        },
    }


def evaluate_bundle_on_samples(
    bundle_model: ArabicTextBundleModel,
    samples: list[TextEvalSample],
    *,
    dataset_sha256: str = "",
    split: str = "test",
) -> dict[str, Any]:
    """Run read-only bundle predictions on validated samples and compute held-out metrics."""
    split_samples = [s for s in samples if s.split == split]
    if not split_samples:
        raise ValueError(f"No validated samples found for split={split!r}.")

    y_true_answered: list[int] = []
    y_pred_answered: list[int] = []
    y_prob_answered: list[float] = []
    dialect_buckets: dict[str, tuple[list[int], list[int], list[float]]] = {}
    abstained_count = 0
    matched_tokens_list: list[int] = []

    for sample in split_samples:
        pred = bundle_model.predict(sample.normalized_text)
        matched = int(pred["matched_tokens"])
        is_semantic = bool(pred.get("is_semantic"))
        matched_tokens_list.append(matched)
        if not is_semantic and matched < 2:
            abstained_count += 1
            continue

        prob = float(pred["distress_prob"])
        pred_label = 1 if prob >= 0.5 else 0
        y_true_answered.append(sample.label)
        y_pred_answered.append(pred_label)
        y_prob_answered.append(prob)

        bucket = dialect_buckets.setdefault(sample.dialect, ([], [], []))
        bucket[0].append(sample.label)
        bucket[1].append(pred_label)
        bucket[2].append(prob)

    if not y_true_answered:
        raise ValueError("All test samples were abstained (matched_tokens < 2); cannot compute metrics.")

    combined = _compute_classification_metrics(y_true_answered, y_pred_answered, y_prob_answered)
    combined["total_split_samples"] = len(split_samples)
    combined["abstained_count"] = abstained_count
    combined["abstention_rate"] = round(abstained_count / len(split_samples), 4)
    combined["mean_matched_tokens"] = round(float(np.mean(matched_tokens_list)), 2)

    per_dialect: dict[str, Any] = {}
    for dialect, (dt, dp, dprob) in sorted(dialect_buckets.items()):
        per_dialect[dialect] = _compute_classification_metrics(dt, dp, dprob)

    report: dict[str, Any] = {
        "model_name": bundle_model.model_name,
        "vocab_size": len(bundle_model.vectorizer.vocabulary_),
        "split": split,
        "dataset_sha256": dataset_sha256,
        "combined": combined,
        "per_dialect": per_dialect,
        "non_diagnostic": True,
    }
    if bundle_model.is_semantic and bundle_model.semantic_model_name:
        report["embedding_model"] = bundle_model.semantic_model_name
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate AMAL Arabic text joblib bundle on a held-out test set.")
    parser.add_argument("--dataset", required=True, help="Path to held-out .json, .jsonl, or .csv dataset")
    parser.add_argument("--bundle", default=str(DEFAULT_BUNDLE_PATH), help="Path to arabic_text_cpu_bundle.joblib")
    parser.add_argument("--split", default="test", help="Dataset split to evaluate (default: test)")
    parser.add_argument("--out", required=True, help="Output eval.json path")
    parser.add_argument("--require-verified", action="store_true", help="Require annotator_verified=true on all rows")
    args = parser.parse_args()

    raw_records, sha256 = load_raw_records(Path(args.dataset))
    samples, quality = validate_records(
        raw_records,
        require_verified=args.require_verified,
        default_split=args.split,
    )
    bundle = ArabicTextBundleModel(Path(args.bundle))
    report = evaluate_bundle_on_samples(bundle, samples, dataset_sha256=sha256, split=args.split)
    report["data_quality"] = quality

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {out_path} (n={report['combined']['n']}, accuracy={report['combined']['accuracy']}, macro_f1={report['combined']['macro_f1']})")


if __name__ == "__main__":
    main()
