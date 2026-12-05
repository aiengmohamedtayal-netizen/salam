"""Local Gradio demo for the Aml voice-emotion model. Research prototype, not for production or diagnosis.

Run:
  pip install -r requirements.txt -r requirements-demo.txt
  python app.py --model-dir /path/to/model_voice_export

Model folder resolution is the same as inference.py: --model-dir, then env VOICE_MODEL_DIR,
then ./model_voice_export next to this file. Serves on http://127.0.0.1:7860 only (no public share link).
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gradio as gr
import inference

NOTE = ("Research prototype. Labels show agreement with HuBERT pseudo-labels, not verified human emotion. "
        "Three classes only (calm, happy, anger_fear). Not a psychological, medical or diagnostic result.")
MODEL_DIR = None


def run(audio_path):
    if not audio_path:
        return None, "No audio. Record with the microphone or upload a file.", None
    try:
        res = inference.predict_emotion(audio_path, model_dir=MODEL_DIR)
    except FileNotFoundError as e:
        return None, f"Model not found: {e}", None
    probs = res.get("probabilities")
    if res["status"] in ("ok", "uncertain") and probs:
        text = f"{res['label']} ({res['confidence']:.1%})"
        if res["status"] == "uncertain":
            text += " - uncertain, do not rely on this label"
    else:
        text = f"{res['status']}: {res.get('message', '')}"
    if res.get("message") and res["status"] in ("ok", "uncertain"):
        text += f"\n{res['message']}"
    return probs, text, json.dumps(res, indent=2, ensure_ascii=False)


def build():
    with gr.Blocks(title="Aml voice emotion (research prototype)") as demo:
        gr.Markdown("## Aml voice emotion\n" + NOTE)
        audio = gr.Audio(sources=["microphone", "upload"], type="filepath", label="Record or upload audio")
        btn = gr.Button("Analyze", variant="primary")
        label = gr.Label(label="Probabilities", num_top_classes=3)
        summary = gr.Textbox(label="Result", lines=2)
        with gr.Accordion("Full JSON result (features and stress score are experimental)", open=False):
            raw = gr.Code(language="json", label="JSON")
        btn.click(run, audio, [label, summary, raw], api_name="run")
    return demo


def main():
    global MODEL_DIR
    ap = argparse.ArgumentParser(description="Local demo for the voice emotion model")
    ap.add_argument("--model-dir", default=None, help="folder with config.json and model.pt (default: $VOICE_MODEL_DIR or ./model_voice_export)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=7860)
    a = ap.parse_args()
    MODEL_DIR = a.model_dir
    try:
        inference.load_predictor(MODEL_DIR)  # fail fast with a clear message
    except FileNotFoundError as e:
        sys.exit(f"ERROR: {e}")
    build().launch(server_name=a.host, server_port=a.port)


if __name__ == "__main__":
    main()
