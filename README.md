# VeriLens: Physics-Guided Multimodal Image Forensics

A research-grade, end-to-end deep learning system for detecting and localizing manipulated and AI-generated images using **Tri-Modal Physics-Guided Learning** (Spatial RGB + Camera Sensor Noise Residuals + 2D Frequency Spectrum + Forensic Metadata).

## Key Innovations
1. **Tri-Modal Physics-Guided Architecture (`VeriLensNet`)**:
   - **Spatial RGB Branch**: Pretrained EfficientNet-B0 capturing semantic, lighting, and blending inconsistencies.
   - **Sensor Physics Branch**: Fixed 3-kernel Spatial Rich Model (SRM) high-pass filters isolating microscopic camera sensor noise (PRNU) continuity.
   - **Frequency Spectrum Branch**: 2D Fast Fourier Transform (FFT) log-magnitude spectrum catching GAN/Diffusion upsampling artifacts.
   - **Forensic Metadata Branch**: Error Level Analysis (ELA) statistics + EXIF header integrity flags.
2. **Gated Multimodal Attention Fusion**: Dynamically weights each modality per image and exposes interpretable modality contribution scores.
3. **Dual-Task Learning**: Jointly outputs a binary authenticity verdict (`Authentic` vs `Manipulated`) and a `256x256` pixel-level **Forgery Localization Mask**.
4. **Social-Media Laundering Robustness**: In-training JPEG compression (Q=40–90), Gaussian blur, and downscaling so the model survives WhatsApp/Instagram re-compression.
5. **Full-Stack Forensic Workstation**: FastAPI backend + modern dark-mode frontend displaying Original, SRM Noise Map, 2D FFT Spectrum, Forgery Heatmap Overlay, Modality Contribution Bars, and an Automated Forensic Audit Report.

---

## Project Structure
```text
verilens-forensics/
├── configs/
│   └── config.yaml             # Training & architecture hyperparameters
├── src/
│   ├── srm_filters.py          # Non-trainable SRM high-pass sensor noise layer
│   ├── transforms.py           # 2D FFT, ELA, EXIF, and Social-Media Laundering
│   ├── dataset.py              # Unified dataset loader + instant synthetic demo mode
│   ├── model.py                # VeriLensNet (Tri-Modal Gated Fusion + Dual Heads)
│   ├── losses.py               # Joint Focal/CE + Dice-BCE localization loss
│   ├── report_generator.py     # Deterministic Forensic Audit Report engine
│   ├── train.py                # Training & ablation script (rgb_only, rgb_fft, full)
│   └── evaluate.py             # JPEG Compression Robustness Stress-Test & plots
├── backend/
│   └── api.py                  # FastAPI inference server (also serves frontend)
├── frontend/
│   ├── index.html              # VeriLens Forensic Workstation UI
│   ├── styles.css              # Modern dark-mode forensic styling
│   └── app.js                  # Drag-and-drop upload, telemetry & report export
├── requirements.txt
└── README.md
```

---

## Quick Start

### 1. Install Dependencies
```bash
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Run an Instant Sanity-Check Training (Synthetic Demo Mode)
Verify the entire pipeline (SRM + FFT + EfficientNet + Mask Decoder + Checkpoint saving) in under 60 seconds without downloading external datasets:
```bash
python -m src.train --demo --epochs 2 --batch-size 4
```

### 3. Train on Real Datasets (CASIA v2.0 + CIFAKE/GenImage)
Organize your dataset under `data/`:
```text
data/
├── authentic/       # Real unedited images
├── manipulated/     # Spliced or AI-generated images
└── masks/           # Optional binary masks matching manipulated filenames
```
Run full training or ablation studies:
```bash
# Full Tri-Modal VeriLens
python -m src.train --ablation full --epochs 25

# Ablation Baselines
python -m src.train --ablation rgb_only --epochs 25
python -m src.train --ablation rgb_fft --epochs 25
```

### 4. Run the "WhatsApp Compression" Robustness Stress-Test
```bash
python -m src.evaluate --checkpoint checkpoints/verilens_full_best.pt --demo
```
This evaluates AUC-ROC across JPEG Quality `100, 85, 70, 50` and saves `robustness_curve.png`.

### 5. Launch the Full-Stack Forensic Workstation
```bash
uvicorn backend.api:app --host 0.0.0.0 --port 8000 --reload
```
Open **http://localhost:8000** in your browser to upload images, inspect SRM/FFT/Forgery overlays, and export forensic audit reports.
