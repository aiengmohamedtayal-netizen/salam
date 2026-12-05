"""Speaker-independent splits. StratifiedGroupKFold by speaker (own implementation, same greedy idea as sklearn,
so it runs without scikit-learn), per-speaker caps applied to TRAIN only, deterministic for a seed."""
import math
import numpy as np
import pandas as pd
from . import taxonomy


def stratified_group_kfold(groups, y, n_splits, seed=0):
    """Return array of fold ids (0..n_splits-1), one per sample. A group is never split. Greedy: groups are placed
    largest-class-imbalance first into the fold that best preserves class proportions."""
    groups = np.asarray(groups); y = np.asarray(y)
    ug = pd.unique(groups)
    if len(ug) < n_splits:
        raise ValueError(f"{len(ug)} groups < n_splits={n_splits}")
    classes = pd.unique(y)
    cidx = {c: i for i, c in enumerate(classes)}
    gcounts = {g: np.zeros(len(classes)) for g in ug}
    for g, c in zip(groups, y):
        gcounts[g][cidx[c]] += 1
    total = np.sum(list(gcounts.values()), axis=0)
    rng = np.random.RandomState(seed)
    order = list(ug); rng.shuffle(order)
    order.sort(key=lambda g: -np.std(gcounts[g] / np.maximum(total, 1)))
    fold_counts = np.zeros((n_splits, len(classes)))
    fold_sizes = np.zeros(n_splits)
    assign = {}
    for g in order:
        best, best_score = None, None
        for f in range(n_splits):
            fc = fold_counts.copy(); fc[f] += gcounts[g]
            score = np.mean(np.std(fc / np.maximum(total, 1), axis=0))
            key = (round(score, 12), fold_sizes[f], f)
            if best_score is None or key < best_score:
                best, best_score = f, key
        assign[g] = best
        fold_counts[best] += gcounts[g]; fold_sizes[best] += gcounts[g].sum()
    return np.array([assign[g] for g in groups])


def _prepare(df, cfg):
    """Attach experiment_label, group_key and the static role for rows that can never train/test."""
    d = taxonomy.apply_regime(df, cfg.label_regime).copy()
    d["group_key"] = d["speaker_key"]
    unk = d["group_key"].isna()
    if cfg.unknown_speaker_policy == "pool":
        d.loc[unk, "group_key"] = d.loc[unk, "dataset_id"] + "::UNKNOWN_SPEAKER_POOL"
    d["static_role"] = ""; d["reason"] = ""
    def mark(mask, role, why):
        m = mask & (d["static_role"] == "")
        d.loc[m, "static_role"] = role; d.loc[m, "reason"] = why
    mark(d["cohort"] == "unknown", "excluded", "unknown_cohort")
    mark((d["cohort"] == "synthetic") | (d["usage_type"] == "evaluation_only"), "external_eval", "synthetic_or_evaluation_only")
    if cfg.dialect_filter:
        mark(~d["dialect_group"].isin(cfg.dialect_filter), "excluded", "dialect_filter")
    dur = d["duration_s"]
    mark(dur.notna() & ((dur < cfg.min_clip_s) | (dur > cfg.max_clip_s)), "excluded", "duration_out_of_bounds")
    if cfg.unknown_speaker_policy == "exclude":
        mark(unk, "excluded", "unknown_speaker")
    mark(d["experiment_label"].isna(), "unscored", "no_class_in_regime")
    return d


def _cap(train_idx, d, cfg, rng):
    keep = set(train_idx)
    dropped = []
    if cfg.speaker_cap_train is None and cfg.speaker_class_cap_train is None:
        return keep, dropped
    for g, gi in d.loc[list(train_idx)].groupby("group_key").groups.items():
        gi = list(gi); rng.shuffle(gi)
        if cfg.speaker_class_cap_train is not None:
            cnt, kept = {}, []
            for i in gi:
                c = d.at[i, "experiment_label"]; cnt[c] = cnt.get(c, 0) + 1
                (kept if cnt[c] <= cfg.speaker_class_cap_train else dropped).append(i)
            gi = kept
        if cfg.speaker_cap_train is not None and len(gi) > cfg.speaker_cap_train:
            dropped += gi[cfg.speaker_cap_train:]; gi = gi[:cfg.speaker_cap_train]
    dropped = set(dropped)
    return keep - dropped, sorted(dropped)


def make_splits(df, cfg):
    """Return (splits_long, report). splits_long: one row per (fold, sample_id) with role in
    train | val | test | train_capped_out | external_eval | human_reference_eval | unscored | excluded."""
    cfg.validate()
    d = _prepare(df, cfg)
    warns = []
    cand = d["static_role"] == ""
    human = d[cand & (d["cohort"] == "human")]
    pseudo = d[cand & (d["cohort"] == "pseudo")]
    if cfg.cohort_mode == "human_only":
        dev, extra_train, ref = human, d.iloc[0:0], d.iloc[0:0]
    elif cfg.cohort_mode == "pseudo_only":
        dev, extra_train, ref = pseudo, d.iloc[0:0], human   # human rows only as a reference set, never trained on
    else:  # combined: test folds come from HUMAN speakers only; pseudo rows only ever train/val
        dev, extra_train, ref = human, pseudo, d.iloc[0:0]
    if len(dev) == 0:
        raise ValueError(f"cohort_mode={cfg.cohort_mode}: no eligible rows in the evaluation cohort")
    fold_of = stratified_group_kfold(dev["group_key"].values, dev["experiment_label"].values, cfg.n_splits, cfg.seed)
    fold_of = pd.Series(fold_of, index=dev.index)
    rows = []
    rng_master = np.random.RandomState(cfg.seed)
    for k in range(cfg.n_splits):
        test_idx = set(dev.index[fold_of == k])
        test_groups = set(d.loc[list(test_idx), "group_key"])
        pool = pd.concat([dev.loc[~dev.index.isin(test_idx)], extra_train])
        # a pseudo row that shares a (declared) speaker with a test speaker is dropped, never trained on
        leak = pool.index[pool["group_key"].isin(test_groups)]
        pool = pool.drop(index=leak)
        val_idx = set()
        npool_groups = pool["group_key"].nunique()
        kv = max(2, int(round(1 / cfg.val_fraction)))
        if npool_groups >= kv and len(pool):
            vf = stratified_group_kfold(pool["group_key"].values, pool["experiment_label"].values, kv, cfg.seed + k + 1)
            val_idx = set(pool.index[vf == 0])
        else:
            warns.append(f"fold {k}: {npool_groups} training groups < {kv}; no validation split made")
        train_idx = set(pool.index) - val_idx
        keep, dropped = _cap(train_idx, d, cfg, np.random.RandomState(cfg.seed * 1000 + k))
        role = {}
        for i in test_idx: role[i] = ("test", "")
        for i in val_idx: role[i] = ("val", "")
        for i in keep: role[i] = ("train", "")
        for i in dropped: role[i] = ("train_capped_out", "speaker_cap")
        for i in leak: role[i] = ("excluded", "speaker_in_test_fold")
        for i in ref.index: role[i] = ("human_reference_eval", "human cohort held out of training")
        for i in d.index:
            if i in role: continue
            sr = d.at[i, "static_role"]
            if sr: role[i] = (sr, d.at[i, "reason"])
            else: role[i] = ("excluded", f"cohort_not_in_mode_{cfg.cohort_mode}")
        for i, (r, why) in role.items():
            rows.append((k, d.at[i, "sample_id"], r, d.at[i, "group_key"], d.at[i, "experiment_label"], d.at[i, "cohort"], why))
    sp = pd.DataFrame(rows, columns=["fold", "sample_id", "role", "group_key", "experiment_label", "cohort", "reason"])
    return sp, split_report(sp, d, cfg, warns)


def split_report(sp, d, cfg, warns):
    rep = {"config": cfg.to_dict(), "warnings": list(warns), "folds": {}}
    dev_roles = ("train", "val", "test")
    cls_groups = sp[sp["role"].isin(dev_roles)].groupby("experiment_label")["group_key"].nunique().to_dict()
    rep["groups_per_class"] = {str(k): int(v) for k, v in cls_groups.items()}
    for c, n in cls_groups.items():
        if n < cfg.n_splits:
            rep["warnings"].append(f"class '{c}' has only {n} speaker group(s) < n_splits={cfg.n_splits}: it cannot appear in every test fold and any score for it is not speaker-independent evidence")
    for k, g in sp.groupby("fold"):
        fr = {}
        for r, gg in g.groupby("role"):
            fr[r] = {"n": int(len(gg)), "speakers": int(gg["group_key"].nunique()),
                     "classes": {str(a): int(b) for a, b in gg["experiment_label"].value_counts(dropna=True).items()}}
        rep["folds"][int(k)] = fr
        top = g[g["role"] == "train"]["group_key"].value_counts()
        if len(top):
            fr["train_top_speaker_share"] = float(top.iloc[0] / top.sum())
    return rep
