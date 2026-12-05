"""Manifest contract. Empty / NA always means UNKNOWN. Nothing in this package fills an unknown with a guess."""
import numpy as np
import pandas as pd

ANNOTATION_TYPES = ("human_annotated", "human_validated", "pseudo_label", "synthetic_tts", "unknown")
# human_annotated  : individual human annotators labelled each clip (annotator table expected)
# human_validated  : acted/elicited speech whose labels were checked by human judges; per-judge data may be absent
# pseudo_label     : labels produced by a model (e.g. HuBERT). NEVER equivalent to human labels
# synthetic_tts    : generated speech, evaluation only
COHORT_OF = {"human_annotated": "human", "human_validated": "human", "pseudo_label": "pseudo",
             "synthetic_tts": "synthetic", "unknown": "unknown"}
USAGE_TYPES = ("training", "evaluation", "evaluation_only")
LABEL_SOURCES = ("human_consensus", "human_single", "human_validated_acted", "pseudo_model", "synthetic_prompt", "unknown")
COMMERCIAL = ("yes", "no", "unknown")

# (column, required_to_load, description)
COLUMNS = [
    ("sample_id", True, "unique id within the manifest"),
    ("dataset_id", True, "stable dataset key, also scopes local speaker ids"),
    ("dataset_version", False, "version / commit / zenodo record version of the source"),
    ("audio_path", True, "path relative to --audio-root (or absolute)"),
    ("original_filename", False, "verbatim source filename"),
    ("checksum_sha256", False, "sha256 of the audio file, used for duplicate and leakage checks"),
    ("audio_fingerprint", False, "optional perceptual fingerprint for near-duplicate detection"),
    ("duration_s", False, ""), ("sample_rate", False, ""), ("channels", False, ""), ("file_format", False, ""),
    ("language", False, ""), ("dialect", False, "as stated by the source, verbatim"),
    ("dialect_group", False, "egyptian | other_dialect | msa | unknown (derived from dialect map, else unknown)"),
    ("speaker_local_id", False, "speaker id exactly as the dataset defines it (may be NA)"),
    ("speaker_identity_id", False, "declared cross-dataset person id, only from an explicit alias file"),
    ("speaker_key", False, "derived global key: person::<identity> or <dataset_id>::<local>; NA when unknown"),
    ("gender", False, "as coded by the source; code meaning kept in provenance_note if unknown"),
    ("age", False, ""),
    ("text_id", False, "sentence / prompt id, used for text-overlap leakage checks"),
    ("original_label", True, "verbatim source label, never overwritten"),
    ("canonical_label", False, "derived from the versioned dataset map; NA when no documented mapping"),
    ("label_map_version", False, "which map produced canonical_label"),
    ("label_source", False, "see LABEL_SOURCES"),
    ("annotation_type", True, "see ANNOTATION_TYPES"),
    ("annotation_method", False, "free text: who labelled, how"),
    ("n_annotators", False, "from the annotation table when present"),
    ("agreement", False, "fraction of annotators agreeing with the majority label, from the annotation table"),
    ("cohort", False, "derived: human | pseudo | synthetic | unknown"),
    ("usage_type", True, "training | evaluation | evaluation_only"),
    ("license", False, ""), ("license_evidence_url", False, ""), ("license_verified_on", False, "date the license was checked"),
    ("commercial_use", False, "yes | no | unknown (repository license only, not consent scope)"),
    ("consent_notes", False, "consent / publicity rights notes, free text"),
    ("source_url", False, ""), ("provenance_note", False, ""),
    ("quality_status", False, ""),
    ("unknown_fields", False, "derived: semicolon list of expected fields that are unknown for this row"),
]
COLUMN_NAMES = [c for c, _, _ in COLUMNS]
REQUIRED = [c for c, r, _ in COLUMNS if r]
# fields whose absence is worth recording per row in unknown_fields
TRACKED_UNKNOWN = ["speaker_local_id", "dialect", "license", "license_evidence_url", "checksum_sha256",
                   "duration_s", "sample_rate", "n_annotators", "gender"]

ANNOTATION_COLUMNS = ["sample_id", "annotator_id", "annotator_label_original", "annotator_label_canonical", "timestamp"]


def blank(df):
    """Normalise empty strings and 'nan' text to real NA."""
    df = df.copy()
    for c in df.columns:
        if df[c].dtype == object:
            df[c] = df[c].map(lambda v: np.nan if (v is None or (isinstance(v, str) and v.strip() in ("", "nan", "NaN", "None", "NA"))) else v)
    return df


def has(v):
    return not pd.isna(v)
