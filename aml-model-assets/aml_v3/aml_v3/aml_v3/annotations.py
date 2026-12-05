"""Human annotator table: one row per (sample, annotator). Computes per-sample and dataset agreement.
Nothing is invented: a dataset without this table keeps n_annotators / agreement unknown."""
import numpy as np
import pandas as pd
from .schema import ANNOTATION_COLUMNS, blank


def load_annotations(path, dataset_id=None):
    df = blank(pd.read_csv(path, dtype=str))
    missing = [c for c in ("sample_id", "annotator_id", "annotator_label_original") if c not in df.columns]
    if missing:
        raise ValueError(f"annotation table missing {missing}")
    for c in ANNOTATION_COLUMNS:
        if c not in df.columns:
            df[c] = np.nan
    if dataset_id:  # globally scope annotator ids so '1' in two datasets are different people
        df["annotator_id"] = dataset_id + "::" + df["annotator_id"].astype(str)
    dups = df.duplicated(["sample_id", "annotator_id"], keep=False)
    if dups.any():
        raise ValueError(f"{int(dups.sum())} duplicate (sample_id, annotator_id) rows")
    return df[ANNOTATION_COLUMNS]


def per_sample(ann):
    """Majority label, n_annotators, agreement fraction, tie flag per sample (original labels)."""
    rows = []
    for sid, g in ann.groupby("sample_id"):
        counts = g["annotator_label_original"].value_counts()
        top = counts.iloc[0]
        tie = int((counts == top).sum()) > 1
        rows.append(dict(sample_id=sid, n_annotators=len(g), majority_label=None if tie else counts.index[0],
                         agreement=top / len(g), tie=tie, n_distinct_labels=len(counts)))
    return pd.DataFrame(rows)


def fleiss_kappa(ann):
    """Fleiss' kappa over samples that have the modal number of raters (others dropped and counted).
    Returns dict(kappa, n_items, n_raters, n_dropped) or kappa None when undefined."""
    ps = ann.groupby("sample_id").size()
    if ps.empty:
        return dict(kappa=None, n_items=0, n_raters=0, n_dropped=0)
    n = int(ps.mode().iloc[0])
    keep = ps[ps == n].index
    sub = ann[ann["sample_id"].isin(keep)]
    cats = sorted(sub["annotator_label_original"].dropna().unique())
    if n < 2 or len(cats) < 2 or len(keep) < 2:
        return dict(kappa=None, n_items=len(keep), n_raters=n, n_dropped=len(ps) - len(keep))
    M = np.zeros((len(keep), len(cats)))
    ix = {s: i for i, s in enumerate(keep)}; cx = {c: j for j, c in enumerate(cats)}
    for s, l in zip(sub["sample_id"], sub["annotator_label_original"]):
        M[ix[s], cx[l]] += 1
    Pi = (np.sum(M ** 2, axis=1) - n) / (n * (n - 1))
    pj = M.sum(axis=0) / M.sum()
    Pe = np.sum(pj ** 2)
    kappa = None if np.isclose(Pe, 1) else float((Pi.mean() - Pe) / (1 - Pe))
    return dict(kappa=kappa, n_items=len(keep), n_raters=n, n_dropped=len(ps) - len(keep))


def annotator_report(ann):
    """Per annotator: n labelled, agreement with the per-sample majority (ties skipped)."""
    ps = per_sample(ann).set_index("sample_id")
    m = ann.join(ps["majority_label"], on="sample_id")
    m = m[m["majority_label"].notna()]
    r = m.assign(agree=m["annotator_label_original"] == m["majority_label"]).groupby("annotator_id").agg(
        n=("agree", "size"), agree_with_majority=("agree", "mean")).reset_index()
    return r


def merge_into_manifest(man, ann):
    """Attach n_annotators / agreement and, when a clear majority exists, record label_source=human_consensus.
    Does not change original_label. Samples with a tied or absent majority keep their original_label and are flagged."""
    ps = per_sample(ann).set_index("sample_id")
    out = man.copy()
    out = out.drop(columns=[c for c in ("n_annotators", "agreement") if c in out.columns]).join(ps[["n_annotators", "agreement"]], on="sample_id")
    tie_ids = set(ps.index[ps["tie"]])
    unk = set(ann["sample_id"]) - set(man["sample_id"])
    return out, dict(tied_samples=sorted(tie_ids), annotation_rows_without_manifest_sample=sorted(unk),
                     manifest_human_samples_without_annotations=int(((out["cohort"] == "human") & out["n_annotators"].isna()).sum()))
