import os, sys, tempfile, unittest
import numpy as np, pandas as pd
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from aml_v3 import manifest as M, splits as S, quality as Q, annotations as A, evaluate as E, taxonomy as T
from aml_v3.config import ExperimentConfig
from aml_v3.runs import Run


def synth(n_spk=20, per=30, ds="ysed", ann="human_validated", labels=("neutral", "happy", "angry", "fearful"), seed=0, usage="training", prefix="s"):
    rng = np.random.RandomState(seed); rows = []
    for s in range(n_spk):
        for i in range(per):
            rows.append(dict(sample_id=f"{prefix}{ds}_{s}_{i}", dataset_id=ds, audio_path=f"a/{ds}_{s}_{i}.wav", original_label=labels[(s + i) % len(labels)],
                             annotation_type=ann, usage_type=usage, speaker_local_id=str(s), duration_s=2.0, sample_rate=16000,
                             checksum_sha256=f"h{ds}{s}_{i}", commercial_use="yes", license="CC BY 4.0", license_evidence_url="u", text_id=f"t{i % 5}"))
    return pd.DataFrame(rows)


def fin(df):
    out, f = M.finalize(df, allow_inactive=True); return out


class T1(unittest.TestCase):
    def test_speaker_key_scoped_per_dataset(self):
        a = fin(synth(3, 2, "ysed")); b = fin(synth(3, 2, "egy", "pseudo_label", ("calm", "happy", "anger_fear")))
        self.assertTrue(set(a.speaker_key).isdisjoint(set(b.speaker_key)))
        self.assertEqual(a.speaker_key.iloc[0], "ysed::0")

    def test_declared_identity_merges_only_when_declared(self):
        df = pd.concat([synth(2, 2, "ysed"), synth(2, 2, "egy", "pseudo_label", ("calm", "happy"))])
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False) as f:
            f.write("dataset_id,speaker_local_id,speaker_identity_id\nysed,1,P1\negy,1,P1\n")
        out = fin(M.apply_identity_aliases(df, f.name))
        self.assertEqual(set(out[out.speaker_local_id == "1"].speaker_key), {"person::P1"})
        self.assertEqual(set(out[out.speaker_local_id == "0"].speaker_key), {"ysed::0", "egy::0"})

    def test_unknown_not_invented(self):
        df = synth(2, 2); df["speaker_local_id"] = np.nan; df["license"] = np.nan
        out = fin(df)
        self.assertTrue(out.speaker_key.isna().all()); self.assertIn("speaker_local_id", out.unknown_fields.iloc[0])
        self.assertTrue(out.license.isna().all())

    def test_taxonomy_and_inactive_map(self):
        out = fin(synth(2, 4))
        self.assertEqual(set(out.canonical_label), {"neutral", "happy", "angry", "fearful"})
        d = synth(2, 2, "alconost", labels=("Neutral", "Fear"))
        _, f = M.finalize(d)
        self.assertTrue(any(c == "inactive_map" for _, c, _ in f))
        eg = fin(synth(2, 3, "egyptian_pseudo", "pseudo_label", ("calm", "anger_fear", "happy")))
        self.assertTrue(eg[eg.original_label == "anger_fear"].canonical_label.isna().all())   # no canonical8 label for the combined class
        e3 = T.apply_regime(eg, "model3")
        self.assertEqual(set(e3.experiment_label), {"calm", "anger_fear", "happy"})

    def test_model3_regime(self):
        out = T.apply_regime(fin(synth(2, 8, labels=("neutral", "happy", "angry", "fearful", "sad"))), "model3")
        m = dict(zip(out.original_label, out.experiment_label))
        self.assertEqual((m["neutral"], m["angry"], m["fearful"], m["happy"]), ("calm", "anger_fear", "anger_fear", "happy"))
        self.assertTrue(pd.isna(m["sad"]))

    def test_validate_catches_bad_rows(self):
        df = fin(synth(2, 2)); df.loc[0, "annotation_type"] = "synthetic_tts"
        f = M.validate(df); self.assertTrue(any(c == "synthetic_not_eval_only" for _, c, _ in f))
        df = fin(synth(2, 2)); df.loc[0, "commercial_use"] = np.nan
        self.assertTrue(any(c == "training_without_commercial_clearance" for _, c, _ in M.validate(df)))


class T2(unittest.TestCase):
    def test_sgkf_never_splits_groups_and_stratifies(self):
        df = fin(synth(30, 20)); d = T.apply_regime(df, "canonical8")
        f = S.stratified_group_kfold(d.speaker_key, d.experiment_label, 5, 1)
        for g, gg in pd.Series(f).groupby(d.speaker_key.values): self.assertEqual(gg.nunique(), 1)
        self.assertEqual(sorted(set(f)), [0, 1, 2, 3, 4])
        counts = pd.crosstab(f, d.experiment_label); self.assertLess((counts.max() - counts.min()).max(), 60)

    def test_deterministic(self):
        d = T.apply_regime(fin(synth(30, 10)), "canonical8")
        a = S.stratified_group_kfold(d.speaker_key, d.experiment_label, 5, 3); b = S.stratified_group_kfold(d.speaker_key, d.experiment_label, 5, 3)
        self.assertTrue((a == b).all())

    def test_human_only_split_and_leakage_clean(self):
        cfg = ExperimentConfig(cohort_mode="human_only", label_regime="canonical8", speaker_cap_train=10)
        df = pd.concat([synth(25, 20), synth(5, 12, "voice-vs-words", "synthetic_tts", ("happy", "anger", "sad"), usage="evaluation_only")])
        df = fin(df); sp, rep = S.make_splits(df, cfg)
        self.assertFalse([x for x in Q.leakage(sp, df, cfg) if x[0] == "error"])
        self.assertTrue((sp[sp.cohort == "synthetic"].role == "external_eval").all())
        tr = sp[(sp.fold == 0) & (sp.role == "train")]
        self.assertLessEqual(tr.groupby("group_key").size().max(), 10)
        self.assertTrue((sp[(sp.fold == 0) & (sp.role == "train_capped_out")].shape[0]) > 0)
        # every human sample is test exactly once across folds
        t = sp[sp.role == "test"]; self.assertEqual(t.sample_id.duplicated().sum(), 0)

    def test_combined_tests_on_human_only_and_pseudo_never_tested(self):
        cfg = ExperimentConfig(cohort_mode="combined", label_regime="model3")
        h = synth(20, 20, "ysed", labels=("neutral", "happy", "angry", "fearful"))
        p = synth(4, 60, "egyptian_pseudo", "pseudo_label", ("calm", "happy", "anger_fear"), prefix="p"); p["label_source"] = "pseudo_model"
        df = fin(pd.concat([h, p])); sp, _ = S.make_splits(df, cfg)
        self.assertEqual(set(sp[sp.role == "test"].cohort), {"human"})
        self.assertIn("pseudo", set(sp[sp.role == "train"].cohort))
        self.assertFalse([x for x in Q.leakage(sp, df, cfg) if x[0] == "error"])

    def test_pseudo_only_keeps_human_as_reference(self):
        cfg = ExperimentConfig(cohort_mode="pseudo_only", label_regime="model3", n_splits=2)
        h = synth(10, 8); p = synth(6, 30, "egyptian_pseudo", "pseudo_label", ("calm", "happy", "anger_fear"), prefix="p")
        df = fin(pd.concat([h, p])); sp, _ = S.make_splits(df, cfg)
        self.assertEqual(set(sp[sp.role.isin(["train", "val", "test"])].cohort), {"pseudo"})
        self.assertEqual(set(sp[sp.role == "human_reference_eval"].cohort), {"human"})

    def test_identity_alias_drops_pseudo_rows_of_test_speaker(self):
        cfg = ExperimentConfig(cohort_mode="combined", label_regime="model3", n_splits=2)
        h = synth(6, 10, labels=("neutral", "happy", "angry", "fearful")); p = synth(3, 20, "egyptian_pseudo", "pseudo_label", ("calm", "happy", "anger_fear"), prefix="p")
        h.loc[h.speaker_local_id == "0", "speaker_identity_id"] = "P0"; p.loc[p.speaker_local_id == "0", "speaker_identity_id"] = "P0"
        df = fin(pd.concat([h, p])); sp, _ = S.make_splits(df, cfg)
        self.assertFalse([x for x in Q.leakage(sp, df, cfg) if x[0] == "error"])
        self.assertTrue((sp[(sp.role == "excluded") & (sp.reason == "speaker_in_test_fold")].shape[0]) > 0)

    def test_unknown_speaker_policy(self):
        df = synth(10, 10); df.loc[:29, "speaker_local_id"] = np.nan
        for pol, want in (("pool", True), ("exclude", False)):
            cfg = ExperimentConfig(label_regime="canonical8", unknown_speaker_policy=pol)
            sp, _ = S.make_splits(fin(df), cfg)
            pooled = sp[sp.group_key.fillna("").str.contains("UNKNOWN_SPEAKER_POOL")]
            self.assertEqual(len(pooled) > 0, want)
            if want: self.assertEqual(pooled[pooled.role.isin(["train", "val", "test"])].groupby("fold").role.nunique().max(), 1)  # whole pool in one role per fold

    def test_leakage_detects_planted_problems(self):
        cfg = ExperimentConfig(label_regime="canonical8")
        df = fin(synth(20, 20)); sp, _ = S.make_splits(df, cfg)
        a = sp[(sp.fold == 0) & (sp.role == "train")].sample_id.iloc[0]; b = sp[(sp.fold == 0) & (sp.role == "test")].sample_id.iloc[0]
        df.loc[df.sample_id == a, "checksum_sha256"] = "DUP"; df.loc[df.sample_id == b, "checksum_sha256"] = "DUP"
        self.assertTrue(any(c == "audio_duplicate_leakage" for _, c, _ in Q.leakage(sp, df, cfg)))
        bad = sp.copy(); bad.loc[(bad.fold == 0) & (bad.sample_id == a), "group_key"] = bad[(bad.fold == 0) & (bad.sample_id == b)].group_key.iloc[0]
        self.assertTrue(any(c == "speaker_leakage" for _, c, _ in Q.leakage(bad, df, cfg)))
        bad = sp.copy(); i = bad[(bad.fold == 0) & (bad.role == "train")].index[0]; bad.loc[i, "cohort"] = "synthetic"
        self.assertTrue(any(c == "synthetic_in_train" for _, c, _ in Q.leakage(bad, df, cfg)))

    def test_duplicate_detection(self):
        df = fin(synth(3, 3)); df.loc[1, "checksum_sha256"] = df.loc[0, "checksum_sha256"]
        f, g = Q.duplicates(df); self.assertEqual(len(g), 1); self.assertTrue(any(c == "duplicates_checksum" for _, c, _ in f))

    def test_dominance_report(self):
        df = pd.concat([synth(1, 200, labels=("angry",)), synth(5, 5, prefix="z")]); df["speaker_local_id"] = df["speaker_local_id"].where(df.index % 1 == 0)
        d = fin(synth(1, 200, labels=("angry",))); d2 = fin(synth(4, 5, labels=("angry", "happy"), prefix="z")); d2["speaker_key"] = "ysed::x" + d2["speaker_key"]
        _, f = Q.distributions(pd.concat([d, d2]).assign(experiment_label=lambda x: x.original_label))
        self.assertTrue(any(c == "speaker_dominance" for _, c, _ in f))


class T3(unittest.TestCase):
    def test_agreement_and_kappa(self):
        rows = []
        for s in range(20):
            for a in range(3):
                rows.append((f"s{s}", f"a{a}", "x" if (s % 2 == 0) else "y"))
        ann = pd.DataFrame(rows, columns=["sample_id", "annotator_id", "annotator_label_original"]).assign(annotator_label_canonical=np.nan, timestamp=np.nan)
        self.assertAlmostEqual(A.fleiss_kappa(ann)["kappa"], 1.0)
        ann.loc[0, "annotator_label_original"] = "y"
        ps = A.per_sample(ann).set_index("sample_id"); self.assertAlmostEqual(ps.loc["s0", "agreement"], 2 / 3)
        self.assertLess(A.fleiss_kappa(ann)["kappa"], 1.0)
        ann.loc[ann.sample_id == "s1", "annotator_label_original"] = ["x", "y", "z"]
        self.assertTrue(A.per_sample(ann).set_index("sample_id").loc["s1", "tie"])

    def test_duplicate_annotator_rows_rejected(self):
        p = tempfile.mktemp(suffix=".csv"); open(p, "w").write("sample_id,annotator_id,annotator_label_original\ns1,a,x\ns1,a,y\n")
        with self.assertRaises(ValueError): A.load_annotations(p, "d")

    def test_annotator_ids_scoped(self):
        p = tempfile.mktemp(suffix=".csv"); open(p, "w").write("sample_id,annotator_id,annotator_label_original\ns1,1,x\n")
        self.assertEqual(A.load_annotations(p, "dsA").annotator_id.iloc[0], "dsA::1")


class T5(unittest.TestCase):
    def test_backbone_stub_and_perf_validation(self):
        from aml_v3 import backbones as B
        self.assertEqual(set(B.REGISTRY), {"xlsr", "wavlm", "hubert", "whisper"})
        self.assertTrue(all(v["checkpoint"] is None for v in B.REGISTRY.values()))
        tpl = B.perf_template("hubert"); self.assertTrue(all(tpl[k] is None for k in ("inference_ms_per_clip", "peak_gpu_mem_mb")))
        self.assertTrue(B.validate_perf(tpl))                       # template is incomplete -> problems reported
        ok = dict(tpl, checkpoint_sha256="x", device="cuda", precision="fp32", inference_ms_per_clip=12.5)
        self.assertEqual(B.validate_perf(ok), [])
        self.assertTrue(B.validate_perf(dict(ok, peak_gpu_mem_mb=-1)))
        self.assertTrue(B.validate_perf(dict(ok, backbone="nope")))

    def test_comparison_never_ranks_non_human(self):
        from aml_v3 import backbones as B
        rep = {"roles": {"test": {"cohorts": {"pseudo": 10}, "pooled": {"n": 10, "macro_f1": .9, "balanced_accuracy": .9}, "speaker_macro_balanced_accuracy": .9}}, "perf": {}}
        self.assertIsNone(B.comparison_table({"hubert": rep})[0]["macro_f1"])


class T4(unittest.TestCase):
    def test_metrics_and_not_measurable(self):
        m = E.metrics(["a", "a", "b", "b"], ["a", "b", "b", "b"], ["a", "b", "c"])
        self.assertAlmostEqual(m["balanced_accuracy"], 0.75); self.assertEqual(m["classes_not_measurable"], ["c"]); self.assertIsNone(m["per_class"]["c"]["f1"])

    def test_evaluate_roles_and_meaning(self):
        cfg = ExperimentConfig(cohort_mode="human_only", label_regime="model3", n_splits=3)
        df = fin(pd.concat([synth(15, 20), synth(3, 12, "voice-vs-words", "synthetic_tts", ("happy", "anger", "sad"), usage="evaluation_only")]))
        sp, _ = S.make_splits(df, cfg)
        labs = ["calm", "happy", "anger_fear"]; t = sp[sp.role.isin(["test", "external_eval"])].copy(); t["pred_label"] = t.experiment_label
        rep = E.evaluate(sp, t.rename(columns={}).assign(rejected=0)[["sample_id", "fold", "pred_label"]], labs, B=50)
        self.assertAlmostEqual(rep["roles"]["test"]["pooled"]["macro_f1"], 1.0); self.assertIn("SYNTHETIC", rep["roles"]["external_eval"]["metric_meaning"])
        self.assertIn("calm", rep["roles"]["external_eval"]["pooled"]["classes_not_measurable"])

    def test_run_is_write_once(self):
        d = tempfile.mkdtemp(); cfg = ExperimentConfig(run_id="r1"); r = Run.create(d, cfg); r.write("a.json", {"x": 1}); r.seal()
        with self.assertRaises(FileExistsError): r.write("a.json", {"x": 2})
        with self.assertRaises(FileExistsError): Run.create(d, cfg)
        self.assertEqual(r.verify(), [])
        os.chmod(r.path("a.json"), 0o644); open(r.path("a.json"), "a").write("z"); self.assertEqual(r.verify(), ["a.json"])


if __name__ == "__main__":
    unittest.main()
