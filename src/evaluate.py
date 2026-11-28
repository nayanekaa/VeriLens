import argparse
import os
import torch
import matplotlib.pyplot as plt
from torch.utils.data import DataLoader
from sklearn.metrics import roc_auc_score

from src.dataset import SyntheticDemoDataset, ForensicImageDataset, collect_dataset_samples
from src.transforms import apply_jpeg_compression
from src.model import VeriLensNet


def evaluate_jpeg_robustness(checkpoint_path: str, demo: bool = False):
    """
    Evaluates model AUC-ROC across social-media JPEG compression levels (Q=100, 85, 70, 50)
    and exports a publication-ready degradation curve.
    """
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = VeriLensNet(pretrained=False, ablation="full").to(device)

    if checkpoint_path and os.path.exists(checkpoint_path):
        model.load_state_dict(torch.load(checkpoint_path, map_location=device))
        print(f"[Evaluate] Loaded checkpoint: {checkpoint_path}")
    else:
        print("[Evaluate] Checkpoint not found; running with initialized weights for demo.")

    model.eval()
    qualities = [100, 85, 70, 50]
    aucs = []

    for q in qualities:
        launder_fn = lambda img, quality=q: apply_jpeg_compression(img, quality)
        if demo:
            ds = SyntheticDemoDataset(num_samples=24, image_size=256, laundering=launder_fn)
        else:
            samples = collect_dataset_samples("data/authentic", "data/manipulated", "data/masks")
            ds = ForensicImageDataset(samples, image_size=256, laundering=launder_fn)

        loader = DataLoader(ds, batch_size=8, shuffle=False)
        probs_all, labels_all = [], []

        with torch.no_grad():
            for rgb, fft, meta, labels, _ in loader:
                out = model(rgb.to(device), fft.to(device), meta.to(device))
                probs = torch.softmax(out["cls_logits"], dim=1)[:, 1]
                probs_all.extend(probs.cpu().numpy().tolist())
                labels_all.extend(labels.numpy().tolist())

        auc = roc_auc_score(labels_all, probs_all)
        aucs.append(auc)
        print(f"JPEG Quality {q:3d} -> AUC-ROC: {auc:.4f}")

    plt.figure(figsize=(7, 4.5))
    plt.plot(qualities, aucs, marker="o", linewidth=2.5, color="#e11d48", label="VeriLens (Tri-Modal)")
    plt.gca().invert_xaxis()
    plt.ylim(0.0, 1.05)
    plt.xlabel("JPEG Compression Quality (Lower = Heavier Laundering)")
    plt.ylabel("AUC-ROC Score")
    plt.title("Social-Media Compression Robustness Stress-Test")
    plt.grid(True, linestyle="--", alpha=0.4)
    plt.legend()
    plt.tight_layout()
    plt.savefig("robustness_curve.png", dpi=150)
    print("[Evaluate] Saved robustness plot to robustness_curve.png")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--checkpoint", type=str, default="checkpoints/verilens_full_best.pt")
    parser.add_argument("--demo", action="store_true")
    args = parser.parse_args()
    evaluate_jpeg_robustness(args.checkpoint, demo=args.demo)
