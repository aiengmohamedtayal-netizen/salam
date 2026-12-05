"""runs/<run_id>/ artifacts. A run directory is write-once: existing artifacts are never overwritten or deleted."""
import hashlib, json, os, stat, time
import pandas as pd


def jsonable(o):
    if isinstance(o, dict): return {(k if isinstance(k, str) else "|".join(map(str, k)) if isinstance(k, tuple) else str(k)): jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)): return [jsonable(x) for x in o]
    return o


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()


class Run:
    def __init__(self, runs_dir, run_id):
        self.dir = os.path.join(runs_dir, run_id)
        self.run_id = run_id
        os.makedirs(self.dir, exist_ok=True)

    @classmethod
    def create(cls, runs_dir, cfg):
        rid = cfg.run_id or time.strftime("%Y%m%d-%H%M%S") + "-" + cfg.hash()
        if os.path.exists(os.path.join(runs_dir, rid)):
            raise FileExistsError(f"run_id {rid} already exists; runs are never overwritten. Choose a new run_id.")
        return cls(runs_dir, rid)

    @classmethod
    def open_existing(cls, runs_dir, run_id):
        p = os.path.join(runs_dir, run_id)
        if not os.path.isdir(p): raise FileNotFoundError(p)
        return cls(runs_dir, run_id)

    def path(self, *p): return os.path.join(self.dir, *p)

    def write(self, rel, content, mode="w"):
        p = self.path(rel)
        if os.path.exists(p): raise FileExistsError(f"{rel} already exists in run {self.run_id}; artifacts are write-once")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if isinstance(content, pd.DataFrame): content.to_csv(p, index=False)
        elif isinstance(content, (dict, list)):
            with open(p, "w") as f: json.dump(jsonable(content), f, indent=2, default=str)
        else:
            with open(p, mode) as f: f.write(content)
        os.chmod(p, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
        return p

    def seal(self):
        """Write ARTIFACTS.sha256 covering every file so far (excluding itself). Re-sealing appends a new numbered file."""
        files = sorted(os.path.relpath(os.path.join(r, f), self.dir) for r, _, fs in os.walk(self.dir) for f in fs if not f.startswith("ARTIFACTS"))
        n = 0
        while os.path.exists(self.path(f"ARTIFACTS.{n}.sha256")): n += 1
        self.write(f"ARTIFACTS.{n}.sha256", "".join(f"{sha256_file(self.path(f))}  {f}\n" for f in files))

    def verify(self):
        bad = []
        n = 0
        while os.path.exists(self.path(f"ARTIFACTS.{n}.sha256")):
            for line in open(self.path(f"ARTIFACTS.{n}.sha256")):
                h, f = line.rstrip("\n").split("  ", 1)
                if not os.path.exists(self.path(f)) or sha256_file(self.path(f)) != h: bad.append(f)
            n += 1
        return sorted(set(bad))
