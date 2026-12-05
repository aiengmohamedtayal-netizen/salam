"""Speaker-aware evaluation from a predictions file. No model is loaded here.
predictions.csv: sample_id, [fold], and either pred_label or p_<class> columns (argmax is taken). Optional perf json."""
import json
import numpy as np
import pandas as pd


def _confusion(t, p, labels):
    ix = {l: i for i, l in enumerate(labels)}
    M = np.zeros((len(labels), len(labels)), int)
    for a, b in zip(t, p):
        if a in ix and b in ix: M[ix[a], ix[b]] += 1
    return M


def metrics(t, p, labels):
    """t, p: sequences of true / predicted class names. Classes absent from truth are listed as not measurable, not scored as 0."""
    t = list(t); p = list(p)
    present = [l for l in labels if l in set(t)]
    M = _confusion(t, p, labels)
    per = {}
    for l in labels:
        i = labels.index(l)
        tp = M[i, i]; fn = M[i].sum() - tp; fp = M[:, i].sum() - tp
        per[l] = dict(support=int(M[i].sum()), recall=float(tp / (tp + fn)) if tp + fn else None,
                      precision=float(tp / (tp + fp)) if tp + fp else None,
                      f1=float(2 * tp / (2 * tp + fp + fn)) if 2 * tp + fp + fn and l in present else None)
    rec = [per[l]["recall"] for l in present if per[l]["recall"] is not None]
    f1 = [per[l]["f1"] for l in present if per[l]["f1"] is not None]
    cnt = pd.Series(t).value_counts()
    return dict(n=len(t), macro_f1=float(np.mean(f1)) if f1 else None, balanced_accuracy=float(np.mean(rec)) if rec else None,
                accuracy=float(np.mean([a == b for a, b in zip(t, p)])) if t else None,
                majority_baseline_accuracy=float(cnt.iloc[0] / cnt.sum()) if len(cnt) else None, majority_class=str(cnt.index[0]) if len(cnt) else None,
                per_class=per, classes_not_measurable=[l for l in labels if l not in present], confusion=dict(labels=labels, matrix=M.tolist()))


def speaker_bootstrap(df, labels, B=1000, seed=0):
    by = {k: g for k, g in df.groupby("group_key")}
    keys = list(by); rng = np.random.RandomState(seed); vals = []
    if len(keys) < 3: return None
    for _ in range(B):
        pick = rng.choice(len(keys), len(keys), replace=True)
        g = pd.concat([by[keys[i]] for i in pick])
        m = metrics(g["experiment_label"], g["pred"], labels)
        if m["macro_f1"] is not None: vals.append(m["macro_f1"])
    return None if not vals else dict(macro_f1_ci95=[float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))], n_speakers=len(keys), B=B)


def load_predictions(path, labels):
    p = pd.read_csv(path, dtype={"sample_id": str})
    if "pred_label" not in p.columns:
        cols = [f"p_{l}" for l in labels]
        miss = [c for c in cols if c not in p.columns]
        if miss: raise ValueError(f"predictions need pred_label or probability columns; missing {miss}")
        pc = p[cols].astype(float)
        p["pred_label"] = [labels[i] for i in pc.values.argmax(1)]
        p["rejected"] = p.get("rejected", 0)
    if "fold" not in p.columns: p["fold"] = 0
    return p


def evaluate(splits, preds, labels, cohort_of_label_note=None, perf=None, B=1000):
    """Returns a dict. Roles are scored separately; synthetic and human-reference sets never mix with the main test."""
    s = splits.merge(preds[["sample_id", "fold", "pred_label"]].rename(columns={"pred_label": "pred"}), on=["sample_id", "fold"], how="inner")
    rep = dict(labels=labels, perf=perf or {}, roles={}, notes=[])
    miss = len(splits[splits["role"].isin(["test"])]) - int((s["role"] == "test").sum())
    if miss: rep["notes"].append(f"{miss} test rows have no prediction and are NOT scored")
    for role in ("test", "human_reference_eval", "external_eval"):
        g = s[(s["role"] == role) & s["experiment_label"].notna()]
        if g.empty: continue
        r = dict(cohorts=g["cohort"].value_counts().to_dict())
        pooled = metrics(g["experiment_label"], g["pred"], labels)
        r["pooled"] = pooled
        r["per_fold"] = {int(k): metrics(x["experiment_label"], x["pred"], labels)["macro_f1"] for k, x in g.groupby("fold")}
        # per speaker
        ps = []
        for k, x in g.groupby("group_key"):
            m = metrics(x["experiment_label"], x["pred"], labels)
            ps.append(dict(speaker=k, n=m["n"], accuracy=m["accuracy"], balanced_accuracy=m["balanced_accuracy"],
                           classes=x["experiment_label"].value_counts().to_dict()))
        r["per_speaker"] = ps
        accs = [x["balanced_accuracy"] for x in ps if x["balanced_accuracy"] is not None and len(x["classes"]) > 1]
        r["speaker_macro_balanced_accuracy"] = float(np.mean(accs)) if accs else None
        r["speaker_bootstrap"] = speaker_bootstrap(g, labels, B) if role == "test" else None
        cohs = set(g["cohort"])
        if "pseudo" in cohs:
            r["metric_meaning"] = "AGREEMENT WITH PSEUDO-LABELS (model-generated), not emotion accuracy"
        elif cohs == {"synthetic"}:
            r["metric_meaning"] = "SYNTHETIC TTS evaluation only. Not evidence of human emotion recognition"
        else:
            r["metric_meaning"] = "agreement with human labels (acted/elicited speech unless the manifest says otherwise)"
        if role != "test": r["metric_meaning"] += " | pooled over folds: every clip is scored once per fold model, so n counts repeats"
        rep["roles"][role] = r
    return rep


def render_markdown(rep, notes_regime=""):
    L = ["# Evaluation report", ""]
    if notes_regime: L += [f"Label regime note: {notes_regime}", ""]
    for n in rep.get("notes", []): L.append(f"- {n}")
    if rep.get("perf"): L += ["", f"Performance (reported by the run, not measured here): {json.dumps(rep['perf'])}"] + [f"- perf problem: {x}" for x in rep.get("perf_problems", [])]
    for role, r in rep["roles"].items():
        p = r["pooled"]
        L += ["", f"## {role} ({r['metric_meaning']})", f"n={p['n']}, cohorts={r['cohorts']}",
              f"macro-F1 {p['macro_f1']:.3f}, balanced accuracy {p['balanced_accuracy']:.3f}, accuracy {p['accuracy']:.3f}; majority-class baseline {p['majority_baseline_accuracy']:.3f} ({p['majority_class']})"
              if p["macro_f1"] is not None else "no scorable rows"]
        if r.get("speaker_bootstrap"): L.append(f"speaker-bootstrap 95% CI for macro-F1: {r['speaker_bootstrap']['macro_f1_ci95']} over {r['speaker_bootstrap']['n_speakers']} speakers")
        L.append(f"speaker-macro balanced accuracy: {r['speaker_macro_balanced_accuracy']}")
        L.append("per-class: " + "; ".join(f"{l}: n={v['support']} recall={v['recall'] if v['recall'] is None else round(v['recall'],3)} f1={v['f1'] if v['f1'] is None else round(v['f1'],3)}" for l, v in p["per_class"].items()))
        if p["classes_not_measurable"]: L.append(f"NOT MEASURABLE (no true examples): {p['classes_not_measurable']}")
        L.append(f"per-fold macro-F1: {r['per_fold']}")
        L.append(f"per-speaker rows: {len(r['per_speaker'])} (see evaluation.json)")
    return "\n".join(L)
