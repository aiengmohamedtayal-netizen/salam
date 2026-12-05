"""
model.py — Model wrappers for the Arabic Text CPU Bundle and SalamTriModal PyTorch checkpoint.

Supports CUDA automatically when available with transparent CPU fallback.
"""
from __future__ import annotations

import warnings
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import torch
from torch import nn


def resolve_torch_device(preferred: str = "auto") -> torch.device:
    """Select CUDA when requested/available, otherwise fall back cleanly to CPU."""
    pref = (preferred or "auto").strip().lower()
    if pref == "cpu":
        return torch.device("cpu")
    if pref == "cuda":
        return torch.device("cuda" if torch.cuda.is_available() else "cpu")
    return torch.device("cuda" if torch.cuda.is_available() else "cpu")


class _SequenceEncoder(nn.Module):
    """Conv1d + BiGRU + additive attention encoder used for visual (49-d) and acoustic (1024-d) sequences."""

    def __init__(self, in_dim: int) -> None:
        super().__init__()
        self.proj = nn.Sequential(
            nn.Linear(in_dim, 128),
            nn.LayerNorm(128),
            nn.GELU(),
            nn.Dropout(0.1),
        )
        self.conv = nn.Conv1d(128, 128, kernel_size=3, padding=1)
        self.conv_norm = nn.LayerNorm(128)
        self.gru = nn.GRU(128, 64, batch_first=True, bidirectional=True)
        self.attn = nn.Sequential(
            nn.Linear(128, 64),
            nn.Tanh(),
            nn.Linear(64, 1),
        )
        self.out_norm = nn.LayerNorm(128)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        h = self.proj(x)
        c = self.conv(h.transpose(1, 2)).transpose(1, 2)
        h = self.conv_norm(h + c)
        g, _ = self.gru(h)
        weights = torch.softmax(self.attn(g), dim=1)
        pooled = (g * weights).sum(dim=1)
        return self.out_norm(pooled)


class SalamTriModal(nn.Module):
    """Exact PyTorch module matching `salam_trimodal_colab.pt` state_dict."""

    def __init__(self, text_dim: int = 256) -> None:
        super().__init__()
        self.mod_emb = nn.Parameter(torch.zeros(3, 128))
        self.text_enc = nn.Sequential(
            nn.Linear(text_dim, 256),
            nn.LayerNorm(256),
            nn.GELU(),
            nn.Dropout(0.1),
            nn.Linear(256, 128),
            nn.LayerNorm(128),
        )
        self.vis_enc = _SequenceEncoder(49)
        self.aco_enc = _SequenceEncoder(1024)
        self.gate = nn.Sequential(
            nn.Linear(128, 64),
            nn.Tanh(),
            nn.Linear(64, 1),
        )
        self.fusion = nn.Sequential(
            nn.Linear(256, 128),
            nn.LayerNorm(128),
            nn.GELU(),
            nn.Dropout(0.1),
            nn.Linear(128, 1),
        )
        self.t_head = nn.Linear(128, 1)
        self.v_head = nn.Linear(128, 1)
        self.a_head = nn.Linear(128, 1)

    def encode_text(self, text_vec: torch.Tensor) -> tuple[torch.Tensor, float]:
        """Run text encoder and auxiliary text head on standardized SVD features."""
        h = self.text_enc(text_vec)
        prob = float(torch.sigmoid(self.t_head(h)).squeeze().item())
        return h, prob

    def forward_features(
        self,
        text_vec: torch.Tensor | None = None,
        vis_seq: torch.Tensor | None = None,
        aco_seq: torch.Tensor | None = None,
    ) -> dict[str, float]:
        """Run gated multimodal fusion across available modality feature tensors."""
        embeddings: list[torch.Tensor] = []
        outputs: dict[str, float] = {}

        if text_vec is not None:
            ht = self.text_enc(text_vec)
            outputs["text_head_prob"] = float(torch.sigmoid(self.t_head(ht)).squeeze().item())
            embeddings.append(ht + self.mod_emb[0])

        if vis_seq is not None:
            hv = self.vis_enc(vis_seq)
            outputs["visual_head_prob"] = float(torch.sigmoid(self.v_head(hv)).squeeze().item())
            embeddings.append(hv + self.mod_emb[1])

        if aco_seq is not None:
            ha = self.aco_enc(aco_seq)
            outputs["acoustic_head_prob"] = float(torch.sigmoid(self.a_head(ha)).squeeze().item())
            embeddings.append(ha + self.mod_emb[2])

        if not embeddings:
            raise ValueError("At least one modality feature tensor must be provided.")

        stacked = torch.stack(embeddings, dim=1)  # [B, M, 128]
        gate_weights = torch.softmax(self.gate(stacked), dim=1)
        gated_pooled = (stacked * gate_weights).sum(dim=1)
        mean_pooled = stacked.mean(dim=1)
        fused = torch.cat([gated_pooled, mean_pooled], dim=-1)
        outputs["fusion_prob"] = float(torch.sigmoid(self.fusion(fused)).squeeze().item())
        return outputs


class ArabicTextBundleModel:
    """Loaded scikit-learn TF-IDF + TruncatedSVD + Calibrated LinearSVC bundle."""

    def __init__(self, bundle_path: Path) -> None:
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", category=UserWarning)
            bundle: dict[str, Any] = joblib.load(bundle_path)

        for required_key in ("vectorizer", "svd", "model"):
            if required_key not in bundle:
                raise ValueError(f"Joblib bundle missing required key: {required_key}")

        self.vectorizer = bundle["vectorizer"]
        self.svd = bundle["svd"]
        self.classifier = bundle["model"]
        self.inv_vocab: dict[int, str] = {
            idx: tok for tok, idx in self.vectorizer.vocabulary_.items()
        }
        # Average LinearSVC coefficients across CV folds for direct token-level XAI attribution.
        coefs = [
            cc.estimator.coef_[0]
            for cc in getattr(self.classifier, "calibrated_classifiers_", [])
            if hasattr(getattr(cc, "estimator", None), "coef_")
        ]
        self.mean_coef: np.ndarray | None = np.mean(coefs, axis=0) if coefs else None

    def predict(self, normalized_text: str) -> dict[str, Any]:
        """Transform text, compute calibrated distress probability, SVD features, and token attributions."""
        x_tfidf = self.vectorizer.transform([normalized_text])
        matched_tokens = int(x_tfidf.nnz)
        probs = self.classifier.predict_proba(x_tfidf)[0]
        distress_prob = float(probs[1]) if len(probs) > 1 else float(probs[0])
        x_svd = self.svd.transform(x_tfidf)

        attributions: list[tuple[str, float]] = []
        if self.mean_coef is not None and matched_tokens > 0:
            coo = x_tfidf.tocoo()
            for col_idx, tfidf_val in zip(coo.col, coo.data):
                tok = self.inv_vocab.get(int(col_idx))
                if not tok:
                    continue
                score = float(tfidf_val * self.mean_coef[int(col_idx)])
                attributions.append((tok, score))
            attributions.sort(key=lambda item: abs(item[1]), reverse=True)

        return {
            "distress_prob": distress_prob,
            "stable_prob": float(probs[0]),
            "matched_tokens": matched_tokens,
            "svd_vector": x_svd,
            "attributions": attributions,
        }


class TriModalTorchModel:
    """Loaded `salam_trimodal_colab.pt` model with normalization statistics and device placement."""

    def __init__(self, checkpoint_path: Path, preferred_device: str = "auto") -> None:
        self.device = resolve_torch_device(preferred_device)
        checkpoint: dict[str, Any] = torch.load(
            checkpoint_path, map_location="cpu", weights_only=False
        )
        text_dim = int(checkpoint.get("text_dim", 256))
        self.model = SalamTriModal(text_dim=text_dim)
        self.model.load_state_dict(checkpoint["state_dict"], strict=True)
        self.model.to(self.device)
        self.model.eval()

        self.text_mean = np.asarray(checkpoint["text_mean"], dtype=np.float32)
        self.text_scale = np.where(
            np.abs(np.asarray(checkpoint["text_scale"], dtype=np.float32)) < 1e-8,
            1.0,
            np.asarray(checkpoint["text_scale"], dtype=np.float32),
        )
        self.subset_stats = checkpoint.get("subset_stats", {})

    def predict_from_features(
        self,
        svd_vector: np.ndarray | None = None,
        visual_features: list[list[float]] | None = None,
        acoustic_features: list[list[float]] | None = None,
    ) -> dict[str, float]:
        """Run text, visual (T x 49), and/or acoustic (T x 1024) fusion with checkpoint normalization."""
        text_tensor: torch.Tensor | None = None
        vis_tensor: torch.Tensor | None = None
        aco_tensor: torch.Tensor | None = None

        if svd_vector is not None:
            standardized_t = (svd_vector.astype(np.float32) - self.text_mean) / self.text_scale
            text_tensor = torch.from_numpy(standardized_t).to(self.device)

        hds = self.subset_stats.get("HDS", {})
        if visual_features is not None:
            vis_arr = np.asarray(visual_features, dtype=np.float32)
            if vis_arr.ndim != 2 or vis_arr.shape[0] < 1 or vis_arr.shape[1] != 49:
                raise ValueError("visual_features must have shape [T, 49] with T >= 1.")
            v_mean = np.asarray(hds.get("v_mean", np.zeros(49, dtype=np.float32)), dtype=np.float32)
            v_std = np.asarray(hds.get("v_std", np.ones(49, dtype=np.float32)), dtype=np.float32)
            v_std = np.where(np.abs(v_std) < 1e-8, 1.0, v_std)
            vis_norm = (vis_arr - v_mean) / v_std
            vis_tensor = torch.from_numpy(vis_norm).unsqueeze(0).to(self.device)

        if acoustic_features is not None:
            aco_arr = np.asarray(acoustic_features, dtype=np.float32)
            if aco_arr.ndim != 2 or aco_arr.shape[0] < 1 or aco_arr.shape[1] != 1024:
                raise ValueError("acoustic_features must have shape [T, 1024] with T >= 1.")
            a_mean = np.asarray(hds.get("a_mean", np.zeros(1024, dtype=np.float32)), dtype=np.float32)
            a_std = np.asarray(hds.get("a_std", np.ones(1024, dtype=np.float32)), dtype=np.float32)
            a_std = np.where(np.abs(a_std) < 1e-8, 1.0, a_std)
            aco_norm = (aco_arr - a_mean) / a_std
            aco_tensor = torch.from_numpy(aco_norm).unsqueeze(0).to(self.device)

        with torch.no_grad():
            return self.model.forward_features(
                text_vec=text_tensor,
                vis_seq=vis_tensor,
                aco_seq=aco_tensor,
            )

    def predict_from_svd(self, svd_vector: np.ndarray) -> dict[str, float]:
        """Run text-branch & fusion inference from the 256-d SVD text representation."""
        return self.predict_from_features(svd_vector=svd_vector)
