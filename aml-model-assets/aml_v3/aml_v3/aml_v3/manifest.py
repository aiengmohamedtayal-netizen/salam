"""Build, finalise, validate and load the unified manifest."""
import numpy as np
import pandas as pd
from . import taxonomy
from .schema import (COLUMN_NAMES, REQUIRED, ANNOTATION_TYPES, USAGE_TYPES, LABEL_SOURCES, COMMERCIAL,
                     COHORT_OF, TRACKED_UNKNOWN, blank)

DIALECT_GROUP = {"egyptian": "egyptian", "msa": "msa", "modern standard arabic": "msa"}


def _group_of_dialect(d):
    if pd.isna(d):
        return "unknown"
    k = str(d).strip().lower()
    if k in DIALECT_GROUP:
        return DIALECT_GROUP[k]
    return "other_dialect"


def finalize(df, maps_dir=None, allow_inactive=False):
    """Add derived columns. Returns (manifest, findings). Never fills an unknown value."""
    findings = []
    df = blank(df).reset_index(drop=True)
    miss = [c for c in REQUIRED if c not in df.columns]
    if miss:
        raise ValueError(f"manifest missing required columns {miss}")
    for c in COLUMN_NAMES:
        if c not in df.columns:
            df[c] = np.nan
    df["cohort"] = df["annotation_type"].map(COHORT_OF)
    # derived speaker key. Dataset-scoped unless an explicit identity alias was declared.
    def key(r):
        if pd.notna(r["speaker_identity_id"]):
            return "person::" + str(r["speaker_identity_id"])
        if pd.notna(r["speaker_local_id"]):
            return f"{r['dataset_id']}::{r['speaker_local_id']}"
        return np.nan
    df["speaker_key"] = df.apply(key, axis=1)
    df["dialect_group"] = df["dialect"].map(_group_of_dialect)
    df, f2 = taxonomy.apply_canonical(df, maps_dir, allow_inactive)
    findings += f2
    df["unknown_fields"] = df.apply(lambda r: ";".join(c for c in TRACKED_UNKNOWN if pd.isna(r[c])), axis=1)
    return df[COLUMN_NAMES], findings


def validate(df):
    """Structural checks. Returns list of (severity, code, message)."""
    f = []
    df = df.reset_index(drop=True).assign(cohort=lambda x: x["annotation_type"].map(COHORT_OF))
    if df["sample_id"].duplicated().any():
        f.append(("error", "duplicate_sample_id", f"{int(df['sample_id'].duplicated().sum())} duplicate sample_ids"))
    bad = df[~df["annotation_type"].isin(ANNOTATION_TYPES)]
    if len(bad):
        f.append(("error", "bad_annotation_type", f"{len(bad)} rows with annotation_type outside {ANNOTATION_TYPES}"))
    bad = df[~df["usage_type"].isin(USAGE_TYPES)]
    if len(bad):
        f.append(("error", "bad_usage_type", f"{len(bad)} rows with usage_type outside {USAGE_TYPES}"))
    for col, allowed in (("label_source", LABEL_SOURCES), ("commercial_use", COMMERCIAL)):
        bad = df[df[col].notna() & ~df[col].isin(allowed)]
        if len(bad):
            f.append(("error", f"bad_{col}", f"{len(bad)} rows with {col} outside {allowed}"))
    syn = df[(df["cohort"] == "synthetic") & (df["usage_type"] != "evaluation_only")]
    if len(syn):
        f.append(("error", "synthetic_not_eval_only", f"{len(syn)} synthetic rows are not usage_type=evaluation_only"))
    # pseudo-labels must not claim human label source and vice versa
    p = df[(df["cohort"] == "pseudo") & df["label_source"].fillna("").str.startswith("human")]
    h = df[(df["cohort"] == "human") & (df["label_source"] == "pseudo_model")]
    if len(p) or len(h):
        f.append(("error", "cohort_label_source_conflict", f"{len(p)} pseudo rows claim human label_source, {len(h)} human rows claim pseudo_model"))
    if df["original_label"].isna().any():
        f.append(("error", "missing_original_label", f"{int(df['original_label'].isna().sum())} rows without original_label"))
    for c in ("license", "license_evidence_url"):
        n = int(df[c].isna().sum())
        if n:
            f.append(("warn", f"unknown_{c}", f"{n} rows with unknown {c}"))
    lic = df[(df["commercial_use"].fillna("unknown") != "yes") & (df["usage_type"] == "training")]
    if len(lic):
        f.append(("error", "training_without_commercial_clearance", f"{len(lic)} training rows are not commercial_use=yes (unknown counts as not cleared)"))
    if df["speaker_key"].isna().any():
        f.append(("warn", "unknown_speakers", f"{int(df['speaker_key'].isna().sum())} rows without speaker id; see unknown_speaker_policy"))
    return f


def load_manifest(path, maps_dir=None, allow_inactive=False, audio_root=None):
    df = pd.read_csv(path, dtype=str)
    for c in ("duration_s", "sample_rate", "channels", "n_annotators", "agreement", "age"):
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    df, f1 = finalize(df, maps_dir, allow_inactive)
    f1 += validate(df)
    if audio_root is not None:
        import os
        df["audio_abspath"] = df["audio_path"].map(lambda p: p if os.path.isabs(p) else os.path.join(audio_root, p))
    return df, f1


def merge_manifests(frames):
    df = pd.concat(frames, ignore_index=True)
    return df


def apply_identity_aliases(df, alias_csv):
    """alias_csv columns: dataset_id, speaker_local_id, speaker_identity_id. Only declared aliases merge speakers.
    Same-looking ids in different datasets stay separate unless listed here."""
    a = blank(pd.read_csv(alias_csv, dtype=str))
    if "speaker_identity_id" not in df.columns:
        df = df.assign(speaker_identity_id=np.nan)
    m = df.merge(a, on=["dataset_id", "speaker_local_id"], how="left", suffixes=("", "_alias"))
    m["speaker_identity_id"] = m["speaker_identity_id"].combine_first(m["speaker_identity_id_alias"])
    return m.drop(columns=["speaker_identity_id_alias"])
