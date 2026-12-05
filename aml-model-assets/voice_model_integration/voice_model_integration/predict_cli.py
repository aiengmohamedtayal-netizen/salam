#!/usr/bin/env python3
"""Run the emotion model on one audio file from a terminal.

  python predict_cli.py clip.wav --model-dir /path/to/model_voice_export
  python predict_cli.py --selftest --model-dir /path/to/model_voice_export

Model dir can also come from the VOICE_MODEL_DIR env var. Prints the full result as JSON on stdout
and a one-line summary on stderr. Exit code 0 for status ok/uncertain, 2 for silent/too_short/invalid, 1 for errors.
"""
import argparse, json, os, sys, tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import inference


def _selftest_wav(path):
    import numpy as np, soundfile as sf
    sr = 16000; t = np.arange(int(3.0 * sr)) / sr
    rng = np.random.default_rng(0)
    y = 0.2 * np.sin(2 * np.pi * (140 + 30 * np.sin(2 * np.pi * 0.7 * t)) * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 3 * t)) + 0.01 * rng.standard_normal(len(t))
    sf.write(path, y.astype("float32"), sr)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("audio", nargs="?", help="path to an audio file")
    ap.add_argument("--model-dir", default=None, help="folder with config.json and model.pt (default: $VOICE_MODEL_DIR or ./model_voice_export)")
    ap.add_argument("--device", default=None, help="cpu or cuda (default: $VOICE_DEVICE, else cuda if available)")
    ap.add_argument("--selftest", action="store_true", help="generate a synthetic 3 s clip and check the output shape (not an accuracy test)")
    a = ap.parse_args()
    if not a.audio and not a.selftest:
        ap.error("give an audio file or --selftest")
    try:
        if a.selftest:
            path = os.path.join(tempfile.mkdtemp(), "selftest.wav"); _selftest_wav(path)
        else:
            path = a.audio
            if not os.path.isfile(path):
                print(f"error: file not found: {path}", file=sys.stderr); return 1
        res = inference.predict_emotion(path, model_dir=a.model_dir, device=a.device)
    except FileNotFoundError as e:
        print(f"error: {e}", file=sys.stderr); return 1
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if a.selftest:
        ok = res["status"] in ("ok", "uncertain") and set(res["probabilities"]) == {"calm", "happy", "anger_fear"} and abs(sum(res["probabilities"].values()) - 1) < 0.01
        print("SELFTEST", "PASS" if ok else "FAIL", file=sys.stderr); return 0 if ok else 1
    if res["probabilities"]:
        print(f"{res['status']}: {res['label']} ({res['confidence']:.2f}) " + " ".join(f"{k}={v:.3f}" for k, v in res["probabilities"].items()), file=sys.stderr)
    else:
        print(f"{res['status']}: {res['message']}", file=sys.stderr)
    return 0 if res["status"] in ("ok", "uncertain") else 2


if __name__ == "__main__":
    sys.exit(main())
