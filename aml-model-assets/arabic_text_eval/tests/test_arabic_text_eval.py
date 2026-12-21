from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

_EVAL_DIR = Path(__file__).resolve().parents[1]
if str(_EVAL_DIR) not in sys.path:
    sys.path.insert(0, str(_EVAL_DIR))

from evaluate_bundle import DEFAULT_BUNDLE_PATH, evaluate_bundle_on_samples  # noqa: E402
from experiment_semantic import run_cv_comparison  # noqa: E402
from salam_nlp.assessment.model import ArabicTextBundleModel  # noqa: E402
from schema import DatasetValidationError, load_raw_records, validate_records  # noqa: E402


def test_schema_rejects_leakage_duplicates_and_non_arabic():
    # Rejects train/test leakage
    leaky = [
        {"id": "1", "text": "أشعر بضغط شديد في العمل اليوم", "label": 1, "dialect": "msa", "split": "train"},
        {"id": "2", "text": "أشعر بضغط شديد في العمل اليوم", "label": 1, "dialect": "msa", "split": "test"},
    ]
    with pytest.raises(DatasetValidationError, match="leakage"):
        validate_records(leaky)

    # Rejects non-Arabic and short rows cleanly -> leaves 0 valid samples
    bad_rows = [
        {"id": "a", "text": "I feel sad today because of work", "label": 1, "dialect": "msa", "split": "test"},
        {"id": "b", "text": "قصير", "label": 0, "dialect": "egyptian", "split": "test"},
    ]
    with pytest.raises(DatasetValidationError, match="No valid Arabic"):
        validate_records(bad_rows)

    # Deduplicates within the same split while keeping valid unique entries
    dup_same_split = [
        {"id": "1", "text": "حاسس بضغط كبير جداً في الشغل ومش قادر أنام", "label": 1, "dialect": "egyptian", "split": "test"},
        {"id": "2", "text": "حاسس بضغط كبير جداً في الشغل ومش قادر أنام", "label": 1, "dialect": "egyptian", "split": "test"},
        {"id": "3", "text": "الحمد لله يومي كان هادي وجميل مع عائلتي", "label": 0, "dialect": "egyptian", "split": "test"},
    ]
    samples, quality = validate_records(dup_same_split)
    assert len(samples) == 2
    assert quality["skipped_duplicates"] == 1


def test_load_raw_records_json_and_csv(tmp_path: Path):
    json_path = tmp_path / "sample.json"
    json_path.write_text(
        json.dumps(
            {
                "records": [
                    {"id": "r1", "text": "بقالي فترة حاسس بتعب وضغط نفسي كبير", "label": 1, "dialect": "egyptian", "split": "test"},
                    {"id": "r2", "text": "شعرت اليوم براحة وسعادة كبيرة مع أصدقائي", "label": 0, "dialect": "msa", "split": "test"},
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    recs, sha = load_raw_records(json_path)
    assert len(recs) == 2
    assert len(sha) == 64

    csv_path = tmp_path / "sample.csv"
    csv_path.write_text(
        "id,text,label,dialect,split,annotator_verified\n"
        "c1,بقالي فترة حاسس بتعب وضغط نفسي كبير,1,egyptian,test,true\n"
        "c2,شعرت اليوم براحة وسعادة كبيرة مع أصدقائي,0,msa,test,true\n",
        encoding="utf-8",
    )
    csv_recs, _ = load_raw_records(csv_path)
    samples, _ = validate_records(csv_recs, require_verified=True)
    assert len(samples) == 2
    assert samples[0].annotator_verified is True


def test_evaluate_bundle_on_samples_produces_valid_eval_json():
    assert DEFAULT_BUNDLE_PATH.is_file(), "Production arabic_text_cpu_bundle.joblib must exist"
    bundle = ArabicTextBundleModel(DEFAULT_BUNDLE_PATH)

    records = [
        {"id": "t1", "text": "بقالي فترة حاسس بضغط كبير جداً ومش عارف أنام كويس", "label": 1, "dialect": "egyptian", "split": "test"},
        {"id": "t2", "text": "حاسس إني مخنوق وتعبان ومش قادر أركز في أي حاجة", "label": 1, "dialect": "egyptian", "split": "test"},
        {"id": "t3", "text": "أشعر بالحزن والإرهاق المستمر وفقدان الطاقة منذ أيام", "label": 1, "dialect": "msa", "split": "test"},
        {"id": "t4", "text": "اليوم كان جميل جداً وشعرت بالسعادة والهدوء والراحة مع عائلتي", "label": 0, "dialect": "msa", "split": "test"},
        {"id": "t5", "text": "الحمد لله مبسوط ومرتاح نفسياً واليوم عدى بسلام وهدوء", "label": 0, "dialect": "egyptian", "split": "test"},
        {"id": "t6", "text": "قضيت وقتاً ممتعاً ومريحاً مع أصدقائي وأشعر بتفاؤل كبير", "label": 0, "dialect": "msa", "split": "test"},
        # Out-of-vocab rare words -> exercises matched_tokens < 2 abstention accounting
        {"id": "t7", "text": "تشنش شنشنش بنبنب قرقرق", "label": 0, "dialect": "egyptian", "split": "test"},
    ]
    samples, _ = validate_records(records)
    report = evaluate_bundle_on_samples(bundle, samples, dataset_sha256="abc123", split="test")

    assert report["model_name"] == bundle.model_name
    if bundle.is_semantic:
        assert report["embedding_model"] == bundle.semantic_model_name
    assert report["vocab_size"] == 12401
    assert report["non_diagnostic"] is True
    combined = report["combined"]
    assert combined["total_split_samples"] == 7
    assert combined["abstained_count"] == 0
    assert combined["n"] == 7
    assert 0.0 <= combined["accuracy"] <= 1.0
    assert 0.0 <= combined["macro_f1"] <= 1.0
    assert set(combined["per_class"].keys()) == {"balanced", "distress"}
    assert set(report["per_dialect"].keys()) == {"egyptian", "msa"}

    # Verify legacy backup bundle still reports its own model_name and exercises matched_tokens < 2 abstention
    bak_path = DEFAULT_BUNDLE_PATH.with_suffix(".joblib.bak")
    if bak_path.is_file():
        bak_bundle = ArabicTextBundleModel(bak_path)
        bak_report = evaluate_bundle_on_samples(bak_bundle, samples, dataset_sha256="abc123", split="test")
        assert bak_report["model_name"] == "arabic-text-svc-calibrated"
        assert "embedding_model" not in bak_report
        assert bak_report["combined"]["abstained_count"] == 1
        assert bak_report["combined"]["n"] == 6


def test_cv_comparison_runs_tfidf_pipeline_leak_free():
    records = [
        {"id": f"d{i}", "text": f"بقالي فترة حاسس بضغط وتعب وإرهاق شديد رقم {i}", "label": 1, "dialect": "egyptian", "split": "train"}
        for i in range(6)
    ] + [
        {"id": f"b{i}", "text": f"اليوم جميل ومريح وشعرت بسعادة وهدوء رقم {i}", "label": 0, "dialect": "msa", "split": "train"}
        for i in range(6)
    ]
    samples, _ = validate_records(records)
    res = run_cv_comparison(samples, n_splits=3, include_semantic=False)
    assert res["n_samples"] == 12
    assert res["cv_folds"] == 3
    assert 0.0 <= res["tfidf_word_char_svd_svc"]["accuracy"] <= 1.0
    assert 0.0 <= res["tfidf_word_char_svd_svc"]["macro_f1"] <= 1.0


def test_leakage_norm_key_catches_punctuation_and_arabic_orthography_variants():
    from download_hf_dataset import _leakage_norm_key

    a = ": حاسه ان فيه مرحله ذعر قادمه مش عايزه اخش فيها. انا خايفه."
    b = "حاسة ان فيه مرحلة ذعر قادمة مش عايزة اخش فيها انا خايفة"
    assert _leakage_norm_key(a) == _leakage_norm_key(b)
    assert _leakage_norm_key("أشعر بإرهاق") == _leakage_norm_key("اشعر بارهاق")
    assert _leakage_norm_key("على مدى الأيام") == _leakage_norm_key("علي مدي الايام")
