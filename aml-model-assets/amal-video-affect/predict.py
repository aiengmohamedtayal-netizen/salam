"""Facial-affect inference for the AMAL v0.1 model.

Loads best.pt and returns the six emotion probabilities for a face video.

    from predict import AffectModel
    m = AffectModel("best.pt")
    m.predict("clip.mp4")
    # {'angry': 0.01, 'disgust': 0.00, 'fear': 0.02, 'happy': 0.94,
    #  'neutral': 0.02, 'sad': 0.01, 'top': 'happy', 'top_probability': 0.94}

Research prototype. It estimates facial affect from video and is NOT a
depression detector and not a diagnostic tool.
"""
import json
import os

import numpy as np
import torch
import torch.nn as nn

MEAN = (0.485, 0.456, 0.406)
STD = (0.229, 0.224, 0.225)
NUM_FRAMES = 16
SIZE = 224
MARGIN = 0.15


class FrameCNN(nn.Module):
    """EfficientNet-B0 over sampled frames, mean-pooled over time, linear head."""

    def __init__(self, arch="efficientnet_b0", num_classes=6, dropout=0.2,
                 pool="mean", frame_chunk=8):
        super().__init__()
        import timm
        self.backbone = timm.create_model(arch, pretrained=False, num_classes=0)
        dim = self.backbone.num_features
        self.pool = pool
        self.frame_chunk = frame_chunk
        self.drop = nn.Dropout(dropout)
        self.head = nn.Linear(dim, num_classes)

    def forward(self, x):
        b, t = x.shape[0], x.shape[1]
        chunk = self.frame_chunk if self.frame_chunk and self.frame_chunk > 0 else t
        parts = [self.backbone(x[:, i:i + chunk].reshape(-1, *x.shape[2:]))
                 for i in range(0, t, chunk)]
        feats = torch.cat(parts, dim=0).reshape(b, t, -1)
        if self.pool == "max":
            pooled = feats.max(dim=1).values
        elif self.pool == "mean_std":
            pooled = torch.cat([feats.mean(dim=1), feats.std(dim=1)], dim=1)
        else:
            pooled = feats.mean(dim=1)
        return self.head(self.drop(pooled))


class _HaarDetector:
    def __init__(self):
        import cv2
        self.cascade = cv2.CascadeClassifier(
            cv2.data.haarcascades + "haarcascade_frontalface_default.xml")

    def detect(self, frame):
        import cv2
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        faces = self.cascade.detectMultiScale(gray, scaleFactor=1.1,
                                              minNeighbors=5, minSize=(48, 48))
        if len(faces) == 0:
            return None
        x, y, w, h = max(faces, key=lambda f: f[2] * f[3])
        return int(x), int(y), int(w), int(h)


class _YuNetDetector:
    def __init__(self, model_path):
        import cv2
        self.det = cv2.FaceDetectorYN.create(model_path, "", (320, 320), 0.7, 0.3, 5000)

    def detect(self, frame):
        h, w = frame.shape[:2]
        self.det.setInputSize((w, h))
        _, faces = self.det.detect(frame)
        if faces is None or len(faces) == 0:
            return None
        x, y, fw, fh = max(faces, key=lambda f: f[2] * f[3])[:4]
        return int(x), int(y), int(fw), int(fh)


def _face_crop(frame, detector):
    box = detector.detect(frame)
    if box is None:
        return None
    x, y, w, h = box
    m = int(round(MARGIN * max(w, h)))
    x0, y0 = max(0, x - m), max(0, y - m)
    x1, y1 = min(frame.shape[1], x + w + m), min(frame.shape[0], y + h + m)
    return frame[y0:y1, x0:x1]


def sample_frames(path, num_frames=NUM_FRAMES):
    """Same sampling as training: frames nearest num_frames uniform targets."""
    import cv2
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise RuntimeError("cannot open %s" % path)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    if total <= 0:
        cap.release()
        raise RuntimeError("no frames reported for %s" % path)
    targets = set(np.linspace(0, total - 1, num_frames).round().astype(int).tolist())
    frames, i = [], 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if i in targets:
            frames.append(frame)
            if len(frames) >= num_frames:
                break
        i += 1
    cap.release()
    if not frames:
        raise RuntimeError("no decodable frames in %s" % path)
    while len(frames) < num_frames:
        frames.append(frames[-1])
    return frames


class AffectModel:
    def __init__(self, checkpoint_path, device="cpu"):
        self.device = torch.device(device)
        ck = torch.load(checkpoint_path, map_location=self.device, weights_only=False)
        cfg = ck.get("cfg", {}) or {}
        self.labels = ck.get("labels") or ["angry", "disgust", "fear", "happy",
                                           "neutral", "sad"]
        self.model = FrameCNN(cfg.get("arch", "efficientnet_b0"), len(self.labels),
                              cfg.get("dropout", 0.2), cfg.get("pool", "mean"),
                              cfg.get("frame_chunk", 8))
        self.model.load_state_dict(ck["state_dict"])
        self.model.to(self.device).eval()
        self.epoch = ck.get("epoch")
        here = os.path.dirname(os.path.abspath(__file__))
        onnx = os.path.join(here, "face_detection_yunet_2023mar.onnx")
        self.detector = _YuNetDetector(onnx) if os.path.exists(onnx) else _HaarDetector()

    def _tensor(self, frames):
        import cv2
        crops, last = [], None
        for frame in frames:
            crop = _face_crop(frame, self.detector)
            if crop is None:
                crop = last if last is not None else frame
            crop = cv2.resize(crop, (SIZE, SIZE), interpolation=cv2.INTER_AREA)
            last = crop
            crops.append(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB))
        x = torch.from_numpy(np.stack(crops)).float().div_(255.0).permute(0, 3, 1, 2)
        mean = torch.tensor(MEAN).view(1, 3, 1, 1)
        std = torch.tensor(STD).view(1, 3, 1, 1)
        return ((x - mean) / std).unsqueeze(0).to(self.device)

    @torch.no_grad()
    def probabilities(self, video_path):
        x = self._tensor(sample_frames(video_path))
        logits = self.model(x)
        probs = torch.softmax(logits, dim=1)[0].cpu().tolist()
        return {name: float(p) for name, p in zip(self.labels, probs)}

    def predict(self, video_path):
        probs = self.probabilities(video_path)
        top = max(probs, key=probs.get)
        out = dict(probs)
        out["top"] = top
        out["top_probability"] = probs[top]
        return out


def main():
    import argparse
    ap = argparse.ArgumentParser(description="Six-emotion facial-affect inference")
    ap.add_argument("video")
    ap.add_argument("--checkpoint", default="best.pt")
    ap.add_argument("--device", default="cpu")
    a = ap.parse_args()
    model = AffectModel(a.checkpoint, a.device)
    out = model.predict(a.video)
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
