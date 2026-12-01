import argparse
import json
import os
import random
import yaml
import numpy as np
import torch
from torch.utils.data import DataLoader, random_split
from sklearn.metrics import roc_auc_score, f1_score
from tqdm import tqdm

from src.dataset import ForensicImageDataset, SyntheticDemoDataset, collect_dataset_samples
from src.transforms import SocialMediaLaundering
from src.model import VeriLensNet
from src.losses import VeriLensJointLoss


def seed_everything(seed: int = 42):
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)


def compute_iou(mask_logits: torch.Tensor, masks: torch.Tensor) -> float:
    preds = (torch.sigmoid(mask_logits) > 0.5).float()
    intersection = (preds * masks).sum().item()
    union = ((preds + masks) > 0).float().sum().item()
    return (intersection + 1e-6) / (union + 1e-6)


def train_and_validate(args):
    with open(args.config, "r") as f:
        cfg = yaml.safe_load(f)

    seed_everything(cfg["project"]["seed"])
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"[VeriLens] Running on device: {device} | Ablation: {args.ablation}")

    laundering = None
    if cfg["laundering"]["enabled"]:
        laundering = SocialMediaLaundering(
            jpeg_prob=cfg["laundering"]["jpeg_prob"],
            jpeg_quality_range=(
                cfg["laundering"]["jpeg_quality_min"],
                cfg["laundering"]["jpeg_quality_max"],
            ),
            blur_prob=cfg["laundering"]["blur_prob"],
            resize_prob=cfg["laundering"]["resize_prob"],
        )

    image_size = cfg["data"]["image_size"]
    if args.demo:
        print(f"[VeriLens] Using SyntheticDemoDataset ({args.samples} samples)...")
        full_dataset = SyntheticDemoDataset(num_samples=args.samples, image_size=image_size, laundering=laundering)
    else:
        samples = collect_dataset_samples(
            cfg["data"]["authentic_dir"],
            cfg["data"]["manipulated_dir"],
            cfg["data"].get("masks_dir"),
        )
        if len(samples) == 0:
            raise RuntimeError(
                "No images found in data/authentic or data/manipulated. "
                "Add datasets or run with --demo."
            )
        full_dataset = ForensicImageDataset(samples, image_size=image_size, laundering=laundering)

    val_size = max(2, int(len(full_dataset) * cfg["data"]["val_split"]))
    train_size = len(full_dataset) - val_size
    train_ds, val_ds = random_split(full_dataset, [train_size, val_size])

    batch_size = args.batch_size or cfg["training"]["batch_size"]
    epochs = args.epochs or cfg["training"]["epochs"]

    train_loader = DataLoader(train_ds, batch_size=batch_size, shuffle=True, num_workers=0)
    val_loader = DataLoader(val_ds, batch_size=batch_size, shuffle=False, num_workers=0)

    use_pretrained = (not args.no_pretrained) and cfg["model"]["pretrained_backbone"]
    try:
        model = VeriLensNet(
            meta_dim=cfg["model"]["meta_dim"],
            pretrained=use_pretrained,
            dropout=cfg["model"]["dropout"],
            ablation=args.ablation,
        ).to(device)
    except Exception:
        model = VeriLensNet(
            meta_dim=cfg["model"]["meta_dim"],
            pretrained=False,
            dropout=cfg["model"]["dropout"],
            ablation=args.ablation,
        ).to(device)

    if use_pretrained and device.type == "cpu":
        # Freeze early pretrained EfficientNet stages on CPU for fast, stable transfer learning
        for idx_layer, child in enumerate(model.spatial_features.children()):
            if idx_layer < 6:
                for p in child.parameters():
                    p.requires_grad = False

    criterion = VeriLensJointLoss(mask_weight=cfg["training"]["mask_loss_weight"])
    lr = args.lr or cfg["training"]["learning_rate"]
    optimizer = torch.optim.AdamW(
        filter(lambda p: p.requires_grad, model.parameters()),
        lr=lr,
        weight_decay=cfg["training"]["weight_decay"],
    )
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs)

    os.makedirs(cfg["training"]["checkpoint_dir"], exist_ok=True)
    best_score = -1.0

    for epoch in range(1, epochs + 1):
        model.train()
        train_loss = 0.0
        for rgb, fft, meta, labels, masks in tqdm(train_loader, desc=f"Epoch {epoch}/{epochs} [Train]"):
            rgb, fft, meta = rgb.to(device), fft.to(device), meta.to(device)
            labels, masks = labels.to(device), masks.to(device)

            optimizer.zero_grad()
            out = model(rgb, fft, meta)
            loss, _, _ = criterion(out["cls_logits"], out["mask_logits"], labels, masks)
            loss.backward()
            optimizer.step()
            train_loss += loss.item() * labels.size(0)

        scheduler.step()
        train_loss /= len(train_ds)

        # Validation
        model.eval()
        all_probs, all_preds, all_labels = [], [], []
        val_iou = 0.0
        with torch.no_grad():
            for rgb, fft, meta, labels, masks in val_loader:
                rgb, fft, meta = rgb.to(device), fft.to(device), meta.to(device)
                labels, masks = labels.to(device), masks.to(device)

                out = model(rgb, fft, meta)
                probs = torch.softmax(out["cls_logits"], dim=1)[:, 1]
                preds = out["cls_logits"].argmax(dim=1)

                all_probs.extend(probs.cpu().numpy().tolist())
                all_preds.extend(preds.cpu().numpy().tolist())
                all_labels.extend(labels.cpu().numpy().tolist())
                val_iou += compute_iou(out["mask_logits"], masks)

        val_iou /= max(1, len(val_loader))
        try:
            auc = roc_auc_score(all_labels, all_probs)
        except ValueError:
            auc = 0.5
        f1 = f1_score(all_labels, all_preds, zero_division=0)

        print(
            f"Epoch {epoch:02d} | Train Loss: {train_loss:.4f} | "
            f"Val AUC: {auc:.4f} | Val F1: {f1:.4f} | Mask IoU: {val_iou:.4f}"
        )

        score = auc + 0.5 * f1 + 0.25 * val_iou
        if score >= best_score:
            best_score = score
            ckpt_path = os.path.join(
                cfg["training"]["checkpoint_dir"], f"verilens_{args.ablation}_best.pt"
            )
            torch.save(model.state_dict(), ckpt_path)
            meta_path = os.path.join(cfg["training"]["checkpoint_dir"], "checkpoint_meta.json")
            with open(meta_path, "w") as mf:
                json.dump({"demo_trained": bool(args.demo), "ablation": args.ablation}, mf)
            print(f"  -> Saved best checkpoint to {ckpt_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Train VeriLens Multimodal Forensics Network")
    parser.add_argument("--config", type=str, default="configs/config.yaml")
    parser.add_argument("--ablation", type=str, default="full", choices=["rgb_only", "rgb_fft", "full"])
    parser.add_argument("--epochs", type=int, default=None)
    parser.add_argument("--batch-size", type=int, default=None)
    parser.add_argument("--lr", type=float, default=None)
    parser.add_argument("--samples", type=int, default=128, help="Synthetic demo sample count")
    parser.add_argument("--no-pretrained", action="store_true", help="Disable pretrained EfficientNet backbone")
    parser.add_argument("--demo", action="store_true", help="Run instant synthetic sanity check")
    args = parser.parse_args()
    train_and_validate(args)
