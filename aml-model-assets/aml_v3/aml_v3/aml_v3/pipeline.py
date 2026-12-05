import json, os
import pandas as pd
from . import backbones, adapters, annotations as A, evaluate as E, manifest as M, quality as Q, splits as S, taxonomy
from .config import ExperimentConfig
from .runs import Run


def load_config(path):
    txt = open(path).read()
    if path.endswith((".yaml", ".yml")):
        import yaml; d = yaml.safe_load(txt)
    else:
        d = json.loads(txt)
    return ExperimentConfig.from_dict(d)


def build_manifest(spec_path, out_csv):
    """spec json/yaml: {"datasets":[{"adapter":"ysed|vvw|generic","csv":"...", "colmap":{...}, "constants":{...}}], "identity_aliases":"optional.csv"}"""
    txt = open(spec_path).read()
    if spec_path.endswith((".yaml", ".yml")):
        import yaml; spec = yaml.safe_load(txt)
    else:
        spec = json.loads(txt)
    base = os.path.dirname(os.path.abspath(spec_path))
    fr = []
    for d in spec["datasets"]:
        p = d["csv"] if os.path.isabs(d["csv"]) else os.path.join(base, d["csv"])
        if d["adapter"] == "ysed": fr.append(adapters.adapt_ysed(p))
        elif d["adapter"] == "vvw": fr.append(adapters.adapt_vvw(p))
        elif d["adapter"] == "generic": fr.append(adapters.adapt_generic(p, d["colmap"], d.get("constants")))
        else: raise ValueError(f"unknown adapter {d['adapter']}")
    df = M.merge_manifests(fr)
    if spec.get("identity_aliases"):
        a = spec["identity_aliases"]; df = M.apply_identity_aliases(df, a if os.path.isabs(a) else os.path.join(base, a))
    df, f = M.finalize(df)
    f += M.validate(df)
    df.to_csv(out_csv, index=False)
    return df, f


def check(manifest_path, annotations_path=None, audio_root=None, check_files=False, cfg=None, allow_inactive=False):
    df, f = M.load_manifest(manifest_path, allow_inactive=allow_inactive)
    ann = None
    if annotations_path:
        ann = A.load_annotations(annotations_path)
        df, info = A.merge_into_manifest(df, ann)
    f += Q.audio_validation(df, cfg, audio_root, check_files)
    df_f, dups = Q.duplicates(df); f += df_f
    dist, f3 = Q.distributions(df); f += f3
    lq, f4 = Q.label_quality(df, ann); f += f4
    return df, ann, f, dict(distributions=dist, label_quality=lq, duplicates=dups)


def plan_run(manifest_path, cfg, runs_dir, annotations_path=None, audio_root=None, check_files=False):
    cfg.validate()
    df, ann, findings, rep = check(manifest_path, annotations_path, audio_root, check_files, cfg, cfg.allow_inactive_maps)
    df = taxonomy.apply_regime(df, cfg.label_regime)
    sp, srep = S.make_splits(df, cfg)
    findings += Q.leakage(sp, df, cfg)
    run = Run.create(runs_dir, cfg)   # created only after everything computed, so a failed plan leaves no half-run
    cfg.run_id = run.run_id
    run.write("config.json", cfg.to_dict())
    run.write("manifest_snapshot.csv", df)
    if ann is not None: run.write("annotations_snapshot.csv", ann)
    run.write("splits.csv", sp)
    run.write("split_report.json", srep)
    run.write("reports/quality.json", dict(distributions={str(k): v for k, v in rep["distributions"].items()}, label_quality=rep["label_quality"]))
    run.write("reports/duplicates.csv", rep["duplicates"])
    run.write("reports/findings.json", [dict(severity=a, code=b, message=c) for a, b, c in findings])
    _, note = taxonomy.load_regime(cfg.label_regime)
    errs = [x for x in findings if x[0] == "error"]
    run.write("README_RUN.md", f"# Run {run.run_id}\nmode={cfg.cohort_mode} regime={cfg.label_regime}\nRegime note: {note}\n"
              f"errors={len(errs)} warnings={len([x for x in findings if x[0]=='warn'])}\nTraining must not start while errors exist.\n")
    run.seal()
    return run, sp, findings, srep


def evaluate_run(runs_dir, run_id, predictions_path, perf_path=None, B=1000):
    run = Run.open_existing(runs_dir, run_id)
    cfg = ExperimentConfig.from_dict(json.load(open(run.path("config.json"))))
    sp = pd.read_csv(run.path("splits.csv"), dtype={"sample_id": str})
    labels = sorted({v for v in taxonomy.load_regime(cfg.label_regime)[0].values()} |
                    {v for v in sp["experiment_label"].dropna().unique()})
    preds = E.load_predictions(predictions_path, labels)
    perf = json.load(open(perf_path)) if perf_path else None
    perf_problems = backbones.validate_perf(perf) if perf else []
    rep = E.evaluate(sp, preds, labels, perf=perf, B=B)
    rep['perf_problems'] = perf_problems
    tag = 0
    while os.path.exists(run.path(f"evaluation/evaluation_{tag}.json")): tag += 1
    run.write(f"evaluation/evaluation_{tag}.json", rep)
    md = E.render_markdown(rep, taxonomy.load_regime(cfg.label_regime)[1])
    run.write(f"evaluation/report_{tag}.md", md)
    run.write(f"evaluation/predictions_{tag}.csv", preds)
    run.seal()
    return rep, md
