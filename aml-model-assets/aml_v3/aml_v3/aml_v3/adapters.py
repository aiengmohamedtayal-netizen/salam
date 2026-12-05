"""Dataset adapters: map a source's own metadata into manifest rows. They read metadata files only, never audio.
Anything a source does not state stays NA."""
import re
import numpy as np
import pandas as pd
from .schema import blank

_YSED_RE = re.compile(r"^([nfhsa][1-5])-(\d+)-(\d+)-(\d+)-(\d+)\.wav$")


def adapt_ysed(meta_csv, dataset_version="YSED-v1.0.0 (Zenodo 15227219)"):
    """Manus ysed_metadata.csv. Speaker = LAST filename field (emotion, sentence, repetition, gender, participant)."""
    m = blank(pd.read_csv(meta_csv, dtype=str))
    rows = []
    for _, r in m.iterrows():
        parts = str(r["original_filename"])[:-4].split("-")
        ok = len(parts) == 5 and all(p.isdigit() for p in parts[1:])
        spk = str(int(parts[4])) if ok else np.nan
        rows.append(dict(
            sample_id=r["sample_id"], dataset_id="ysed", dataset_version=dataset_version, audio_path=r["file_path"],
            original_filename=r["original_filename"], checksum_sha256=str(r["checksum"]).replace("sha256:", "") if pd.notna(r["checksum"]) else np.nan,
            duration_s=r["duration_seconds"], sample_rate=r["sample_rate"], channels=r["channels"], file_format=r["file_format"],
            language="Arabic", dialect="Yemeni", speaker_local_id=spk, gender=parts[3] if ok else np.nan,
            text_id=("s" + parts[1]) if ok else np.nan,
            original_label=r["emotion_original"], label_source="human_validated_acted", annotation_type="human_validated",
            annotation_method="Acted/elicited speech; labels validated by 6 native judges, >=4/6 agreement (paper). Per-judge labels not in delivery.",
            usage_type="training", license=r["license"], license_evidence_url=r["source_url"],
            license_verified_on="2026-12-02", commercial_use="yes",
            consent_notes="Repository license CC BY 4.0 only. Paper describes research consent incl. guardians for minors; voice-use rights beyond that not clarified.",
            source_url=r["source_url"], quality_status=r["quality_status"],
            provenance_note="Gender code meaning (01/02) not in delivery. Participant 20 carries both gender codes. Speaker count in source inconsistent (71 vs 68)."))
    return pd.DataFrame(rows)


def adapt_vvw(meta_csv, dataset_version="HF arabic-emotion-voice-vs-words"):
    m = blank(pd.read_csv(meta_csv, dtype=str))
    rows = []
    for _, r in m.iterrows():
        sub = str(r["file_path"]).split("/")[-2]
        rows.append(dict(
            sample_id=r["sample_id"], dataset_id="voice-vs-words", dataset_version=dataset_version, audio_path=r["file_path"],
            original_filename=r["original_filename"], checksum_sha256=str(r["checksum"]).replace("sha256:", "") if pd.notna(r["checksum"]) else np.nan,
            duration_s=r["duration_seconds"], sample_rate=r["sample_rate"], channels=r["channels"], file_format=r["file_format"],
            language="Arabic", dialect="Saudi (Najdi)", speaker_local_id=np.nan,
            original_label=r["emotion_original"], label_source="synthetic_prompt", annotation_type="synthetic_tts",
            annotation_method=f"TTS prompt emotion (voice_emotion); subset={sub}. Synthetic voices Sulafat/Kore/Charon, not speakers.",
            usage_type="evaluation_only", license=r["license"], license_evidence_url=r["source_url"], license_verified_on="2026-12-02",
            commercial_use="yes", source_url=r["source_url"], quality_status=r["quality_status"],
            provenance_note=f"subset={sub}. TTS voice identity is not a speaker id."))
    return pd.DataFrame(rows)


def adapt_generic(csv_path, colmap, constants=None):
    """colmap: {manifest_column: source_column}. constants: {manifest_column: fixed value}. Unmapped manifest columns stay NA."""
    m = blank(pd.read_csv(csv_path, dtype=str))
    out = pd.DataFrame({k: m[v] for k, v in colmap.items()})
    for k, v in (constants or {}).items():
        out[k] = v
    return out
