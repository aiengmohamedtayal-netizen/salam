"""Dataset quality: audio metadata validation, duplicates, distributions, label quality, leakage checks.
Every check returns findings as (severity, code, message). severity 'error' blocks a run."""
import os, wave
import numpy as np
import pandas as pd
from . import annotations as A


def audio_validation(df, cfg=None, audio_root=None, check_files=False, allowed_sr=(16000, 22050, 24000, 44100, 48000)):
    f = []
    min_s = cfg.min_clip_s if cfg else 0.5; max_s = cfg.max_clip_s if cfg else 120.0
    for col in ("duration_s", "sample_rate", "channels", "checksum_sha256"):
        n = int(df[col].isna().sum())
        if n: f.append(("warn", f"unknown_{col}", f"{n} rows have unknown {col}"))
    d = df["duration_s"]
    n = int((d < min_s).sum()); n2 = int((d > max_s).sum())
    if n: f.append(("warn", "too_short", f"{n} clips < {min_s}s (the v2 model rejects these)"))
    if n2: f.append(("warn", "too_long", f"{n2} clips > {max_s}s (truncated by the v2 model)"))
    odd = df[df["sample_rate"].notna() & ~df["sample_rate"].isin(allowed_sr)]
    if len(odd): f.append(("warn", "unusual_sample_rate", f"{len(odd)} clips with sample rate outside {allowed_sr}"))
    mixed = df.groupby("dataset_id")["sample_rate"].nunique()
    for ds, n in mixed.items():
        if n > 1: f.append(("warn", "mixed_sample_rate", f"{ds}: {n} different sample rates (resampling must be explicit)"))
    if check_files:
        if audio_root is None: raise ValueError("check_files needs audio_root")
        missing, bad, unver = 0, 0, 0
        for p, dur, sr in zip(df["audio_path"], df["duration_s"], df["sample_rate"]):
            ap = p if os.path.isabs(p) else os.path.join(audio_root, p)
            if not os.path.exists(ap): missing += 1; continue
            if ap.lower().endswith(".wav"):
                try:
                    with wave.open(ap) as w:
                        fd = w.getnframes() / w.getframerate()
                        if pd.notna(dur) and abs(fd - dur) > 0.05 or (pd.notna(sr) and w.getframerate() != int(sr)): bad += 1
                except Exception: bad += 1
            else: unver += 1
        if missing: f.append(("error", "missing_audio_file", f"{missing} audio files not found under {audio_root}"))
        if bad: f.append(("error", "audio_header_mismatch", f"{bad} WAV files unreadable or disagree with manifest duration / sample rate"))
        if unver: f.append(("warn", "non_wav_unverified", f"{unver} non-WAV files not decoded here (header check only covers WAV)"))
    else:
        f.append(("warn", "files_not_checked", "audio files were not opened; only manifest metadata was validated"))
    return f


def duplicates(df):
    """Exact (checksum), fingerprint, and name+duration duplicates. Returns (findings, groups_df)."""
    f, groups = [], []
    def add(kind, mask_col):
        s = df[df[mask_col].notna()]
        dup = s[s.duplicated(mask_col, keep=False)]
        for k, g in dup.groupby(mask_col):
            groups.append(dict(kind=kind, key=str(k), sample_ids=";".join(g["sample_id"]), datasets=";".join(sorted(set(g["dataset_id"]))),
                               speakers=";".join(sorted(set(g["speaker_key"].dropna()))), cross_dataset=g["dataset_id"].nunique() > 1))
    add("checksum", "checksum_sha256"); add("fingerprint", "audio_fingerprint")
    nd = df[df["original_filename"].notna() & df["duration_s"].notna()].copy()
    nd["_nd"] = nd["original_filename"].astype(str) + "|" + nd["duration_s"].round(3).astype(str)
    cross = nd[nd.duplicated("_nd", keep=False)]
    cross = cross.groupby("_nd").filter(lambda g: g["dataset_id"].nunique() > 1) if len(cross) else cross
    for k, g in cross.groupby("_nd"):
        groups.append(dict(kind="name_duration_cross_dataset", key=k, sample_ids=";".join(g["sample_id"]), datasets=";".join(sorted(set(g["dataset_id"]))),
                           speakers="", cross_dataset=True))
    gd = pd.DataFrame(groups, columns=["kind", "key", "sample_ids", "datasets", "speakers", "cross_dataset"])
    for kind, g in gd.groupby("kind") if len(gd) else []:
        f.append(("error" if kind in ("checksum", "fingerprint") else "warn", f"duplicates_{kind}", f"{len(g)} duplicate groups ({int(g['cross_dataset'].sum())} cross-dataset)"))
    return f, gd


def distributions(df, label_col="experiment_label", dominance=0.5):
    """Counts by dataset/cohort/dialect/label/speaker and dominance flags."""
    out, f = {}, []
    lab = label_col if label_col in df.columns else "original_label"
    out["by_dataset_cohort"] = df.groupby(["dataset_id", "cohort"]).size().to_dict()
    out["by_dialect_group"] = df["dialect_group"].value_counts().to_dict()
    out["by_label"] = df.groupby(["dataset_id", lab], dropna=False).size().rename(lambda x: x).to_dict()
    out["speakers_per_dataset"] = df.groupby("dataset_id")["speaker_key"].nunique().to_dict()
    sp = df.dropna(subset=["speaker_key"])
    top = {}
    for ds, g in sp.groupby("dataset_id"):
        vc = g["speaker_key"].value_counts()
        top[ds] = dict(top_speaker=vc.index[0], share=float(vc.iloc[0] / vc.sum()), n_speakers=int(len(vc)))
        if vc.iloc[0] / vc.sum() > dominance:
            f.append(("warn", "speaker_dominance", f"{ds}: speaker {vc.index[0]} supplies {vc.iloc[0]/vc.sum():.0%} of clips"))
        for c, gc in g.groupby(lab):
            v = gc["speaker_key"].value_counts()
            if len(gc) >= 20 and v.iloc[0] / v.sum() > 0.8:
                f.append(("warn", "class_single_speaker", f"{ds}: {v.iloc[0]/v.sum():.0%} of class '{c}' ({len(gc)} clips) is one speaker ({v.index[0]})"))
    out["top_speaker"] = top
    unk = df.groupby("dataset_id")["speaker_key"].apply(lambda s: float(s.isna().mean()))
    out["unknown_speaker_fraction"] = unk.to_dict()
    return out, f


def label_quality(df, ann=None):
    f, out = [], {}
    pse = df[df["cohort"] == "pseudo"]
    if len(pse):
        f.append(("warn", "pseudo_labels_present", f"{len(pse)} pseudo-label rows. Any score against them is agreement with a model, not emotion accuracy"))
    hum = df[df["cohort"] == "human"]
    out["human_rows"] = int(len(hum))
    out["human_rows_with_annotator_table"] = int(hum["n_annotators"].notna().sum())
    if len(hum) and hum["n_annotators"].isna().all():
        f.append(("warn", "no_annotator_level_data", "no human row has per-annotator labels; agreement is whatever the source paper claims and cannot be checked"))
    if ann is not None and len(ann):
        ps = A.per_sample(ann)
        out["fleiss_kappa"] = A.fleiss_kappa(ann)
        out["annotators"] = A.annotator_report(ann).to_dict("records")
        out["samples_with_tie"] = int(ps["tie"].sum())
        m = df.set_index("sample_id")["original_label"]
        ps = ps.dropna(subset=["majority_label"])
        dis = ps[ps["majority_label"] != ps["sample_id"].map(m)]
        if len(dis): f.append(("warn", "majority_vs_original_label", f"{len(dis)} samples where the annotator majority differs from original_label"))
        un = set(ann["sample_id"]) - set(df["sample_id"])
        if un: f.append(("error", "annotations_without_sample", f"{len(un)} annotation rows reference sample_ids not in the manifest"))
    return out, f


def leakage(sp, df, cfg=None):
    """Checks on a splits table: speaker, checksum, text and cohort leakage between train/val/test (per fold)."""
    f = []
    m = sp.merge(df[["sample_id", "speaker_key", "speaker_identity_id", "checksum_sha256", "text_id", "dataset_id", "audio_fingerprint"]],
                 on="sample_id", how="left")
    sev_text = cfg.text_overlap_severity if cfg else "warn"
    for k, g in m.groupby("fold"):
        r = {x: g[g["role"] == x] for x in ("train", "val", "test")}
        for a, b in (("train", "test"), ("train", "val"), ("val", "test")):
            gs = set(r[a]["group_key"]) & set(r[b]["group_key"])
            if gs: f.append(("error", "speaker_leakage", f"fold {k}: {len(gs)} group(s) in both {a} and {b}: {sorted(gs)[:5]}"))
            ids = set(r[a]["speaker_identity_id"].dropna()) & set(r[b]["speaker_identity_id"].dropna())
            if ids: f.append(("error", "identity_leakage", f"fold {k}: declared identities in both {a} and {b}: {sorted(ids)[:5]}"))
            for col, code in (("checksum_sha256", "audio_duplicate_leakage"), ("audio_fingerprint", "near_duplicate_leakage")):
                cs = set(r[a][col].dropna()) & set(r[b][col].dropna())
                if cs: f.append(("error", code, f"fold {k}: {len(cs)} identical audio item(s) in both {a} and {b}"))
            ts = set(zip(r[a]["dataset_id"], r[a]["text_id"].dropna())) & set(zip(r[b]["dataset_id"], r[b]["text_id"].dropna()))
            if ts: f.append((sev_text, "text_overlap", f"fold {k}: {len(ts)} sentence id(s) shared by {a} and {b} (content, not speaker, leakage; unavoidable when all speakers read the same prompts)"))
        for x in ("train", "val", "test"):
            if (r[x]["cohort"] == "synthetic").any():
                f.append(("error", "synthetic_in_" + x, f"fold {k}: synthetic rows in {x}"))
            if (r[x]["cohort"] == "unknown").any():
                f.append(("error", "unknown_cohort_in_" + x, f"fold {k}: rows with unknown annotation provenance in {x}"))
        if (r["test"]["cohort"] == "pseudo").any() and not g["role"].eq("human_reference_eval").any() and (r["test"]["cohort"] == "pseudo").all():
            f.append(("warn", "pseudo_test_only", f"fold {k}: test set is pseudo-labelled, scores are agreement with a model"))
    if cfg is not None:
        need = {"human_only": {"train": "human", "val": "human", "test": "human"},
                "pseudo_only": {"train": "pseudo", "val": "pseudo", "test": "pseudo"},
                "combined": {"test": "human"}}[cfg.cohort_mode]
        for role, coh in need.items():
            bad = m[(m["role"] == role) & (m["cohort"] != coh)]
            if len(bad): f.append(("error", "cohort_mode_violation", f"{len(bad)} {role} rows are not cohort '{coh}' under cohort_mode={cfg.cohort_mode}"))
    # dedupe messages across folds
    seen, out = set(), []
    for s, c, msg in f:
        key = (s, c, msg.split(": ", 1)[1] if ": " in msg else msg)
        if key not in seen: seen.add(key); out.append((s, c, msg))
    return out
