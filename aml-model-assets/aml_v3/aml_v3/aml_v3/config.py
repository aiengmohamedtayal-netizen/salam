import dataclasses, hashlib, json

COHORT_MODES = ("pseudo_only", "human_only", "combined")


@dataclasses.dataclass
class ExperimentConfig:
    cohort_mode: str = "human_only"        # which label sources may train: pseudo_only | human_only | combined
    label_regime: str = "model3"           # canonical8 | model3 | path to custom regime json (switchable experiment mode)
    n_splits: int = 5
    seed: int = 0
    speaker_cap_train: int = None          # max train clips per speaker (None = no cap)
    speaker_class_cap_train: int = None    # max train clips per (speaker, class)
    val_fraction: float = 0.15
    unknown_speaker_policy: str = "pool"   # pool: all unknown-speaker rows of a dataset form ONE group; exclude: drop them
    min_clip_s: float = 0.5
    max_clip_s: float = 120.0
    dialect_filter: list = None            # e.g. ["egyptian"]; None = all dialect groups
    text_overlap_severity: str = "warn"    # leakage severity for shared text_id across splits: warn | error
    allow_inactive_maps: bool = False
    run_id: str = None

    def validate(self):
        assert self.cohort_mode in COHORT_MODES, f"cohort_mode must be one of {COHORT_MODES}"
        assert self.unknown_speaker_policy in ("pool", "exclude")
        assert self.n_splits >= 2
        assert 0 < self.val_fraction < 0.5
        assert self.text_overlap_severity in ("warn", "error")
        return self

    def to_dict(self):
        return dataclasses.asdict(self)

    def hash(self):
        return hashlib.sha256(json.dumps(self.to_dict(), sort_keys=True, default=str).encode()).hexdigest()[:8]

    @classmethod
    def from_dict(cls, d):
        return cls(**{k: v for k, v in d.items() if k in {f.name for f in dataclasses.fields(cls)}}).validate()
