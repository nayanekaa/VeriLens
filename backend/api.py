import base64
import io
import json
import os
import numpy as np
import torch
from PIL import Image
from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from src.model import VeriLensNet
from src.dataset import get_rgb_transform
from src.transforms import compute_fft_spectrum, extract_forensic_metadata
from src.physics_analyzer import PhysicsForensicAnalyzer
from src.report_generator import generate_forensic_report

app = FastAPI(title="VeriLens Forensic API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")
CHECKPOINT_PATH = os.environ.get("VERILENS_CHECKPOINT", "checkpoints/verilens_full_best.pt")

model = VeriLensNet(pretrained=False, ablation="full").to(DEVICE)
DEMO_MODE = True
IS_SYNTHETIC_CHECKPOINT = True
if os.path.exists(CHECKPOINT_PATH):
    model.load_state_dict(torch.load(CHECKPOINT_PATH, map_location=DEVICE))
    meta_file = os.path.join(os.path.dirname(CHECKPOINT_PATH), "checkpoint_meta.json")
    if os.path.exists(meta_file):
        with open(meta_file, "r") as mf:
            IS_SYNTHETIC_CHECKPOINT = bool(json.load(mf).get("demo_trained", True))
    else:
        IS_SYNTHETIC_CHECKPOINT = True
    DEMO_MODE = IS_SYNTHETIC_CHECKPOINT
model.eval()

rgb_transform = get_rgb_transform(256)
physics_analyzer = PhysicsForensicAnalyzer()


def pil_to_base64(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("utf-8")


def tensor_to_heatmap_overlay(orig_pil: Image.Image, mask_prob: np.ndarray) -> Image.Image:
    orig_resized = orig_pil.convert("RGB").resize((256, 256), Image.BILINEAR)
    orig_np = np.array(orig_resized, dtype=np.float32)

    # Red-Yellow forensic heatmap overlay
    heat = np.zeros_like(orig_np)
    heat[:, :, 0] = np.clip(mask_prob * 255.0 * 1.4, 0, 255)
    heat[:, :, 1] = np.clip((mask_prob ** 2) * 200.0, 0, 255)
    heat[:, :, 2] = 20.0

    alpha = np.clip(mask_prob[:, :, np.newaxis] * 0.65, 0.0, 0.65)
    blended = (1.0 - alpha) * orig_np + alpha * heat
    return Image.fromarray(np.clip(blended, 0, 255).astype(np.uint8))


@app.post("/api/analyze")
async def analyze_image(file: UploadFile = File(...)):
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="Please upload a valid image file.")

    raw_bytes = await file.read()
    try:
        pil_raw = Image.open(io.BytesIO(raw_bytes))
        pil_raw.load()
        pil_img = pil_raw.convert("RGB")
    except Exception:
        raise HTTPException(status_code=400, detail="Could not decode image.")

    rgb_t = rgb_transform(pil_img).unsqueeze(0).to(DEVICE)
    fft_t = compute_fft_spectrum(pil_img, size=(256, 256)).unsqueeze(0).to(DEVICE)
    meta_t, meta_info = extract_forensic_metadata(pil_raw)
    meta_t = meta_t.unsqueeze(0).to(DEVICE)

    with torch.no_grad():
        out = model(rgb_t, fft_t, meta_t)
        probs = torch.softmax(out["cls_logits"], dim=1)[0]
        neural_prob = float(probs[1].item())

        mw = out["modality_weights"][0].cpu().numpy()
        modality_weights = {
            "Spatial RGB": round(float(mw[0]), 4),
            "Sensor Noise (SRM)": round(float(mw[1]), 4),
            "Frequency (FFT)": round(float(mw[2]), 4),
            "Metadata (EXIF/ELA)": round(float(mw[3]), 4),
        }

        neural_mask = torch.sigmoid(out["mask_logits"][0, 0]).cpu().numpy()

        # Domain-agnostic physical forensic verification (ELA, SRM, FFT, Copy-Move, Metadata)
        phys = physics_analyzer.analyze(pil_raw, meta_info)
        phys_prob = phys["physics_prob"]

        if phys_prob >= 0.40:
            prob_manipulated = (
                max(phys_prob, 0.25 * neural_prob + 0.75 * phys_prob)
                if IS_SYNTHETIC_CHECKPOINT
                else float(1.0 - (1.0 - neural_prob) * (1.0 - phys_prob))
            )
            ch = phys["channel_probs"]
            ch_sum = sum(ch.values())
            if ch_sum > 1e-6:
                blended = {
                    k: 0.35 * modality_weights[k] + 0.65 * (ch[k] / ch_sum)
                    for k in modality_weights
                }
                b_sum = sum(blended.values())
                modality_weights = {k: round(v / b_sum, 4) for k, v in blended.items()}
        elif IS_SYNTHETIC_CHECKPOINT:
            # Synthetic-trained checkpoint is not calibrated on real photos; prevent OOD false positives
            prob_manipulated = float(0.45 * neural_prob + 0.55 * phys_prob)
        else:
            prob_manipulated = neural_prob

        effective_neural_mask = (
            neural_mask * 0.35 if (IS_SYNTHETIC_CHECKPOINT and phys_prob < 0.40) else neural_mask
        )
        mask_prob = np.clip(np.maximum(effective_neural_mask, phys["physics_mask"]), 0.0, 1.0)
        tampered_area_pct = float((mask_prob > 0.5).mean() * 100.0)

        # Build visual maps
        srm_np = out["srm_residual"][0].abs().mean(dim=0).cpu().numpy()
        srm_norm = (srm_np - srm_np.min()) / (srm_np.max() - srm_np.min() + 1e-8)
        srm_pil = Image.fromarray((srm_norm * 255).astype(np.uint8)).resize((256, 256))

        fft_np = fft_t[0, 0].cpu().numpy()
        fft_pil = Image.fromarray((fft_np * 255).astype(np.uint8))

        overlay_pil = tensor_to_heatmap_overlay(pil_img, mask_prob)

    report = generate_forensic_report(
        prob_manipulated=prob_manipulated,
        modality_weights=modality_weights,
        tampered_area_pct=tampered_area_pct,
        meta_info=phys["extended_meta"],
        demo_mode=DEMO_MODE,
        physics_evidence=phys["evidence"],
    )

    return {
        "report": report,
        "modality_weights": modality_weights,
        "visuals": {
            "original": pil_to_base64(pil_img.resize((256, 256))),
            "srm_noise": pil_to_base64(srm_pil),
            "fft_spectrum": pil_to_base64(fft_pil),
            "forgery_overlay": pil_to_base64(overlay_pil),
        },
    }


# Serve Frontend
if os.path.isdir("frontend"):
    app.mount("/static", StaticFiles(directory="frontend"), name="static")

    @app.get("/")
    async def serve_index():
        return FileResponse("frontend/index.html")
