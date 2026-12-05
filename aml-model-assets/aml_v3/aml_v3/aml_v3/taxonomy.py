"""Versioned label maps. Original labels are never overwritten. Unmapped = NA, never guessed."""
import json, os
import pandas as pd

CANONICAL8 = ["neutral", "calm", "happy", "sad", "angry", "fearful", "anxious", "stressed"]
MAPS_DIR = os.path.join(os.path.dirname(__file__), "maps")

# Label regimes: canonical label -> experiment class. A regime is an experiment switch, not a data property.
REGIMES = {
    "canonical8": {c: c for c in CANONICAL8},
    "model3": {"neutral": "calm", "calm": "calm", "happy": "happy", "angry": "anger_fear", "fearful": "anger_fear"},
}
REGIME_NOTES = {
    "canonical8": "Separate classes wherever a dataset has a reliable label. Incompatible taxonomies stay unmapped.",
    "model3": ("Operational mapping 'neutral_as_calm': Neutral and Calm are NOT semantically identical. angry+fearful are "
               "combined into anger_fear, so anger-vs-fear discrimination is not measured. sad/anxious/stressed have no class "
               "and are excluded from metrics but counted."),
}


def load_regime(name_or_path):
    if name_or_path in REGIMES:
        return dict(REGIMES[name_or_path]), REGIME_NOTES.get(name_or_path, "")
    with open(name_or_path) as f:
        j = json.load(f)
    return dict(j["map"]), j.get("note", "custom regime")


def available_maps():
    return sorted(f[:-5] for f in os.listdir(MAPS_DIR) if f.endswith(".json"))


def load_dataset_map(dataset_id, version=None, maps_dir=None):
    d = maps_dir or MAPS_DIR
    cands = sorted(f for f in os.listdir(d) if f.startswith(dataset_id + "@") and f.endswith(".json"))
    if version:
        cands = [f for f in cands if f == f"{dataset_id}@{version}.json"]
    if not cands:
        return None
    with open(os.path.join(d, cands[-1])) as f:
        return json.load(f)


def apply_canonical(df, maps_dir=None, allow_inactive=False):
    """Fill canonical_label / label_map_version from dataset maps. Never overwrites a provided canonical that disagrees:
    disagreement is returned as a finding."""
    df = df.copy()
    for c in ("canonical_label", "label_map_version"):
        df[c] = df[c].astype(object)
    findings = []
    for ds, idx in df.groupby("dataset_id").groups.items():
        dmap = load_dataset_map(ds, df.loc[idx, "label_map_version"].dropna().iloc[0] if df.loc[idx, "label_map_version"].notna().any() else None, maps_dir)
        if dmap is None:
            findings.append(("warn", "no_label_map", f"{ds}: no versioned label map; canonical_label left as provided/unknown"))
            continue
        if dmap.get("status") != "active" and not allow_inactive:
            findings.append(("error", "inactive_map", f"{ds}: map status is {dmap.get('status')} ({dmap.get('status_note','')}); dataset must not enter an experiment"))
        ver = dmap["version"]
        for i in idx:
            orig = df.at[i, "original_label"]
            ent = dmap["map"].get(str(orig))
            canon = None if ent is None else (ent if isinstance(ent, str) else ent.get("canonical"))
            prov = df.at[i, "canonical_label"]
            if pd.notna(prov) and prov != canon:
                findings.append(("error", "canonical_mismatch", f"{ds}/{df.at[i,'sample_id']}: provided canonical '{prov}' != map '{canon}'"))
            df.at[i, "canonical_label"] = canon
            df.at[i, "label_map_version"] = ver
            if ent is None:
                findings.append(("warn", "unmapped_original_label", f"{ds}: original label '{orig}' not in map {ver}"))
    # dedupe repeated findings
    seen, out = set(), []
    for f in findings:
        k = (f[0], f[1], f[2] if f[1] != "unmapped_original_label" else f[2])
        if k not in seen:
            seen.add(k); out.append(f)
    return df, out


def apply_regime(df, regime):
    """Add experiment_label: class under the chosen regime, NA when the regime has no class for the label."""
    rmap, _ = load_regime(regime)
    df = df.copy()
    exp = []
    for ds_id, orig, canon in zip(df["dataset_id"], df["original_label"], df["canonical_label"]):
        dmap = load_dataset_map(ds_id)
        over = None
        if dmap is not None:
            ent = dmap["map"].get(str(orig))
            if isinstance(ent, dict):
                over = ent.get("regime_overrides", {}).get(regime)
        if over is not None:
            exp.append(over)
        elif pd.notna(canon):
            exp.append(rmap.get(canon))
        else:
            exp.append(None)
    df["experiment_label"] = exp
    return df
