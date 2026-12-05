import argparse, json, sys
from . import pipeline as P


def _print(findings, quiet=False):
    for sev, code, msg in sorted(findings, key=lambda x: (x[0] != "error", x[1])):
        if not quiet or sev == "error": print(f"[{sev.upper():5s}] {code}: {msg}")
    return sum(1 for f in findings if f[0] == "error")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="aml_v3")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="adapters -> unified manifest.csv"); b.add_argument("--spec", required=True); b.add_argument("--out", required=True)
    c = sub.add_parser("check", help="validate manifest, quality, duplicates, distributions")
    c.add_argument("--manifest", required=True); c.add_argument("--annotations"); c.add_argument("--audio-root"); c.add_argument("--check-files", action="store_true"); c.add_argument("--allow-inactive", action="store_true")
    p = sub.add_parser("plan", help="make splits + leakage checks and preserve everything under runs/<run_id>")
    p.add_argument("--manifest", required=True); p.add_argument("--config", required=True); p.add_argument("--runs-dir", default="runs")
    p.add_argument("--annotations"); p.add_argument("--audio-root"); p.add_argument("--check-files", action="store_true")
    e = sub.add_parser("evaluate", help="score a predictions file against a run's splits")
    e.add_argument("--runs-dir", default="runs"); e.add_argument("--run-id", required=True); e.add_argument("--predictions", required=True); e.add_argument("--perf")
    v = sub.add_parser("verify", help="verify a run's artifact checksums"); v.add_argument("--runs-dir", default="runs"); v.add_argument("--run-id", required=True)
    t = sub.add_parser("perf-template", help="print an empty perf.json for a backbone (UNTESTED stub, no numbers)"); t.add_argument("--backbone", required=True)
    sub.add_parser("backbones", help="list the backbone registry (UNTESTED stub)")
    a = ap.parse_args(argv)
    if a.cmd == "build":
        df, f = P.build_manifest(a.spec, a.out); n = _print(f); print(f"{len(df)} rows -> {a.out}"); return 1 if n else 0
    if a.cmd == "check":
        df, ann, f, rep = P.check(a.manifest, a.annotations, a.audio_root, a.check_files, None, a.allow_inactive)
        n = _print(f); print(json.dumps(rep["distributions"]["top_speaker"], indent=1, default=str)); return 1 if n else 0
    if a.cmd == "plan":
        cfg = P.load_config(a.config)
        run, sp, f, srep = P.plan_run(a.manifest, cfg, a.runs_dir, a.annotations, a.audio_root, a.check_files)
        n = _print(f); print(f"run dir: {run.dir}"); [print("WARN:", w) for w in srep["warnings"]]
        return 1 if n else 0
    if a.cmd == "evaluate":
        rep, md = P.evaluate_run(a.runs_dir, a.run_id, a.predictions, a.perf); print(md); return 0
    if a.cmd == "perf-template":
        from . import backbones as B; print(json.dumps(B.perf_template(a.backbone), indent=2)); return 0
    if a.cmd == "backbones":
        from . import backbones as B; print(B.STATUS); print(json.dumps(B.REGISTRY, indent=2)); return 0
    if a.cmd == "verify":
        from .runs import Run
        bad = Run.open_existing(a.runs_dir, a.run_id).verify(); print("OK" if not bad else f"MODIFIED: {bad}"); return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
