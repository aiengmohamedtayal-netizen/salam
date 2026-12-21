"""
download_hf_dataset.py — Automatically downloads a real Arabic & Egyptian-dialect
emotion dataset (`KFUPM-JRCAI/emotone_ar_experimental`, 10,065 tweets across
official `train` and `test` splits) from Hugging Face via `huggingface_hub`,
maps clear psychological-distress vs balanced emotion classes, validates via
`schema.py`, and writes clean `train` + `held-out test` JSON files.

No synthetic sentences are ever placed in the held-out `test` split.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import pandas as pd
from huggingface_hub import hf_hub_download

_EVAL_DIR = Path(__file__).resolve().parent
if str(_EVAL_DIR) not in sys.path:
    sys.path.insert(0, str(_EVAL_DIR))

from schema import normalize_for_bundle, validate_records  # noqa: E402

DATASET_ID = "KFUPM-JRCAI/emotone_ar_experimental"
EMOTONE_LABELS = ("none", "anger", "joy", "sadness", "love", "sympathy", "surprise", "fear")

# Map clear distress-related emotions -> 1, and clearly positive/neutral -> 0.
# Ambiguous `sympathy` (often prayers for public news) and `surprise` are excluded
# for cleaner signal separation.
EMOTION_TO_BINARY: dict[str, int] = {
    "sadness": 1,
    "fear": 1,
    "anger": 1,
    "none": 0,
    "joy": 0,
    "love": 0,
}

_EGYPTIAN_MARKERS_RE = re.compile(
    r"(?:^|\s)(?:مش|عشان|علشان|دلوقتي|كده|كدا|اوي|أوي|ايه|إيه|ازاي|إزاي|بجد|عايز|عايزة|نفسي|حاسس|حاسة|مبقتش|مبقاش|مفيش|اللي|بتاع|بتاعت|كويس|جدا|خالص|برضو|بردو|يعني|يا\s+ريت|هباب|نيله|ده|دي|دول|بقي|بقى)(?:\s|$)"
)
_URL_MENTION_RE = re.compile(r"https?://\S+|@\w+")


def _detect_dialect(text: str) -> str:
    if _EGYPTIAN_MARKERS_RE.search(text):
        return "egyptian"
    return "mixed"


def _leakage_norm_key(text: str) -> str:
    """Aggressive Arabic normalization used strictly for train/test near-duplicate detection."""
    cleaned = normalize_for_bundle(text)
    cleaned = re.sub(r"[أإآ]", "ا", cleaned)
    cleaned = cleaned.replace("ة", "ه").replace("ى", "ي")
    cleaned = re.sub(r"[^\u0600-\u06FFa-zA-Z0-9]+", " ", cleaned).strip().lower()
    return cleaned


def _clean_tweet(raw_text: str) -> str:
    cleaned = _URL_MENTION_RE.sub(" ", raw_text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _fetch_split_rows(dataset_id: str, split: str) -> list[dict[str, Any]]:
    """Download the split parquet file directly via `huggingface_hub` (2 requests total, no 429 paging)."""
    local_parquet = hf_hub_download(
        repo_id=dataset_id,
        repo_type="dataset",
        filename=f"data/{split}-00000-of-00001.parquet",
    )
    df = pd.read_parquet(local_parquet, engine="fastparquet")
    return df.to_dict(orient="records")


def build_hf_dataset(out_dir: Path) -> dict[str, Any]:
    """Download `train` and `test` splits from HF, convert to schema.py format, and verify zero leakage."""
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_train = _fetch_split_rows(DATASET_ID, "train")
    raw_test = _fetch_split_rows(DATASET_ID, "test")

    records: list[dict[str, Any]] = []
    emotion_counts: dict[str, Counter[str]] = {"train": Counter(), "test": Counter()}

    for split_name, raw_rows in (("train", raw_train), ("test", raw_test)):
        for idx, row in enumerate(raw_rows):
            raw_lbl = int(row["label"])
            emotion_name = EMOTONE_LABELS[raw_lbl]
            if emotion_name not in EMOTION_TO_BINARY:
                continue
            cleaned = _clean_tweet(str(row.get("tweet") or ""))
            if not cleaned:
                continue
            binary_label = EMOTION_TO_BINARY[emotion_name]
            emotion_counts[split_name][emotion_name] += 1
            records.append(
                {
                    "id": f"hf-{split_name}-{idx}",
                    "text": cleaned,
                    "label": binary_label,
                    "dialect": _detect_dialect(cleaned),
                    "split": split_name,
                    "source": f"{DATASET_ID}:{emotion_name}",
                    "annotator_verified": True,
                }
            )

    # Deduplicate against test leakage BEFORE validation using both exact and deep Arabic keys.
    test_norms = {normalize_for_bundle(r["text"]) for r in records if r["split"] == "test"}
    test_deep_keys = {_leakage_norm_key(r["text"]) for r in records if r["split"] == "test"}
    leakage_removed = 0
    deduped_records: list[dict[str, Any]] = []
    for r in records:
        if r["split"] == "train" and (
            normalize_for_bundle(r["text"]) in test_norms
            or _leakage_norm_key(r["text"]) in test_deep_keys
        ):
            leakage_removed += 1
            continue
        deduped_records.append(r)

    samples, quality = validate_records(deduped_records, require_verified=True)

    train_records = [
        {
            "id": s.sample_id,
            "text": s.text,
            "label": s.label,
            "dialect": s.dialect,
            "split": "train",
            "source": s.source,
            "annotator_verified": s.annotator_verified,
        }
        for s in samples
        if s.split == "train"
    ]
    test_records = [
        {
            "id": s.sample_id,
            "text": s.text,
            "label": s.label,
            "dialect": s.dialect,
            "split": "test",
            "source": s.source,
            "annotator_verified": s.annotator_verified,
        }
        for s in samples
        if s.split == "test"
    ]

    full_path = out_dir / "hf_emotone_ar_full.json"
    train_path = out_dir / "hf_emotone_ar_train.json"
    test_path = out_dir / "hf_emotone_ar_test.json"

    for path, recs in (
        (full_path, train_records + test_records),
        (train_path, train_records),
        (test_path, test_records),
    ):
        payload = {
            "dataset_id": DATASET_ID,
            "label_mapping": EMOTION_TO_BINARY,
            "records": recs,
        }
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    summary = {
        "dataset_id": DATASET_ID,
        "raw_train_rows": len(raw_train),
        "raw_test_rows": len(raw_test),
        "leakage_removed_from_train": leakage_removed,
        "valid_train_samples": len(train_records),
        "valid_test_samples": len(test_records),
        "train_label_counts": dict(Counter(r["label"] for r in train_records)),
        "test_label_counts": dict(Counter(r["label"] for r in test_records)),
        "train_dialect_counts": dict(Counter(r["dialect"] for r in train_records)),
        "test_dialect_counts": dict(Counter(r["dialect"] for r in test_records)),
        "train_emotions": dict(emotion_counts["train"]),
        "test_emotions": dict(emotion_counts["test"]),
        "test_sha256": hashlib.sha256(test_path.read_bytes()).hexdigest(),
        "quality": quality,
    }
    (out_dir / "hf_emotone_ar_manifest.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Download real Arabic/Egyptian HF emotion dataset.")
    parser.add_argument(
        "--out-dir",
        default=str(_EVAL_DIR / "data"),
        help="Output directory for converted schema.py JSON splits",
    )
    args = parser.parse_args()
    summary = build_hf_dataset(Path(args.out_dir))
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
