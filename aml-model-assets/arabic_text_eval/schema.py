"""
schema.py — Dataset schema validation, deduplication, and train/test leakage guard
for AMAL's Arabic & Egyptian-dialect text evaluation and offline benchmarking pipeline.

Strictly offline / non-invasive: never modifies production models and never invents
synthetic metrics.
"""
from __future__ import annotations

import csv
import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Ensure `salam_nlp.assessment.preprocess` is importable when run from any CWD.
_REPO_ROOT = Path(__file__).resolve().parents[2]
_API_DIR = _REPO_ROOT / "api"
if str(_API_DIR) not in sys.path:
    sys.path.insert(0, str(_API_DIR))

from salam_nlp.assessment.preprocess import (  # noqa: E402
    has_arabic_content,
    has_repetitive_characters,
    is_out_of_scope_input,
    normalize_for_bundle,
)

VALID_DIALECTS = frozenset({"egyptian", "msa", "mixed"})
VALID_SPLITS = frozenset({"train", "val", "test"})
MIN_TEXT_CHARS = 15
MIN_TEXT_WORDS = 3


class DatasetValidationError(ValueError):
    """Raised when a dataset file fails schema, Arabic-content, or split-leakage checks."""


@dataclass(frozen=True)
class TextEvalSample:
    """Single validated Arabic/Egyptian text evaluation or benchmark record."""

    sample_id: str
    text: str
    normalized_text: str
    label: int
    dialect: str
    split: str
    source: str
    annotator_verified: bool


def _parse_label(raw: Any, row_idx: int) -> int:
    if isinstance(raw, bool):
        raise DatasetValidationError(f"Row {row_idx}: boolean label is invalid; expected integer 0 or 1.")
    if isinstance(raw, int) and raw in (0, 1):
        return raw
    if isinstance(raw, str) and raw.strip() in ("0", "1"):
        return int(raw.strip())
    raise DatasetValidationError(f"Row {row_idx}: label must be 0 (balanced) or 1 (distress), got {raw!r}.")


def _parse_bool(raw: Any, default: bool = False) -> bool:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        val = raw.strip().lower()
        if val in ("true", "1", "yes"):
            return True
        if val in ("false", "0", "no", ""):
            return False
    if isinstance(raw, int):
        return bool(raw)
    return default


def load_raw_records(dataset_path: Path) -> tuple[list[dict[str, Any]], str]:
    """Load records from a `.json`, `.jsonl`, or `.csv` file and return `(records, sha256)`."""
    if not dataset_path.is_file():
        raise FileNotFoundError(f"Dataset file not found: {dataset_path}")

    raw_bytes = dataset_path.read_bytes()
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    suffix = dataset_path.suffix.lower()

    if suffix == ".json":
        parsed = json.loads(raw_bytes.decode("utf-8"))
        if isinstance(parsed, dict) and isinstance(parsed.get("records"), list):
            records = parsed["records"]
        elif isinstance(parsed, list):
            records = parsed
        else:
            raise DatasetValidationError("JSON dataset must be a list of objects or {'records': [...]}.")
    elif suffix == ".jsonl":
        records = [
            json.loads(line)
            for line in raw_bytes.decode("utf-8").splitlines()
            if line.strip()
        ]
    elif suffix == ".csv":
        with dataset_path.open("r", encoding="utf-8-sig", newline="") as handle:
            records = list(csv.DictReader(handle))
    else:
        raise DatasetValidationError(f"Unsupported dataset extension {suffix!r}; expected .json, .jsonl, or .csv.")

    return records, sha256


def validate_records(
    raw_records: list[dict[str, Any]],
    *,
    require_verified: bool = False,
    default_split: str = "test",
) -> tuple[list[TextEvalSample], dict[str, int]]:
    """
    Validate schema, Arabic linguistic scope, duplicates, and cross-split leakage.
    Returns `(validated_samples, quality_report)`.
    """
    if not raw_records:
        raise DatasetValidationError("Dataset contains zero records.")

    seen_norms_by_split: dict[str, set[str]] = {s: set() for s in VALID_SPLITS}
    seen_ids: set[str] = set()
    samples: list[TextEvalSample] = []
    skipped_duplicates = 0
    skipped_low_quality = 0

    for idx, row in enumerate(raw_records):
        if not isinstance(row, dict):
            raise DatasetValidationError(f"Row {idx}: expected JSON/CSV object.")

        text = str(row.get("text") or "").strip()
        if len(text) < MIN_TEXT_CHARS or len(text.split()) < MIN_TEXT_WORDS:
            skipped_low_quality += 1
            continue
        if is_out_of_scope_input(text) or has_repetitive_characters(text) or not has_arabic_content(text):
            skipped_low_quality += 1
            continue

        norm = normalize_for_bundle(text)
        if not norm:
            skipped_low_quality += 1
            continue

        label = _parse_label(row.get("label"), idx)
        dialect = str(row.get("dialect") or "egyptian").strip().lower()
        if dialect not in VALID_DIALECTS:
            raise DatasetValidationError(f"Row {idx}: invalid dialect {dialect!r}; expected {sorted(VALID_DIALECTS)}.")

        split = str(row.get("split") or default_split).strip().lower()
        if split not in VALID_SPLITS:
            raise DatasetValidationError(f"Row {idx}: invalid split {split!r}; expected {sorted(VALID_SPLITS)}.")

        verified = _parse_bool(row.get("annotator_verified"), default=False)
        if require_verified and not verified:
            raise DatasetValidationError(f"Row {idx}: annotator_verified must be true when require_verified=True.")

        sample_id = str(row.get("id") or f"row-{idx}").strip()
        if sample_id in seen_ids:
            raise DatasetValidationError(f"Row {idx}: duplicate sample id {sample_id!r}.")
        seen_ids.add(sample_id)

        if norm in seen_norms_by_split[split]:
            skipped_duplicates += 1
            continue
        seen_norms_by_split[split].add(norm)

        samples.append(
            TextEvalSample(
                sample_id=sample_id,
                text=text,
                normalized_text=norm,
                label=label,
                dialect=dialect,
                split=split,
                source=str(row.get("source") or "unspecified").strip(),
                annotator_verified=verified,
            )
        )

    if not samples:
        raise DatasetValidationError("No valid Arabic/Egyptian samples remained after quality filtering.")

    # Cross-split leakage check: test texts must never overlap train or val texts.
    train_val_texts = seen_norms_by_split["train"] | seen_norms_by_split["val"]
    leaked = train_val_texts & seen_norms_by_split["test"]
    if leaked:
        raise DatasetValidationError(
            f"Data leakage detected: {len(leaked)} normalized text(s) appear in both train/val and test splits."
        )

    report = {
        "input_rows": len(raw_records),
        "valid_samples": len(samples),
        "skipped_duplicates": skipped_duplicates,
        "skipped_low_quality": skipped_low_quality,
    }
    return samples, report
