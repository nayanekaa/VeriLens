# VeriLens: Physics-Guided Multimodal Image Forensics — Project Document

**Repository:** https://github.com/nayanekaa/VeriLens.git  
**Project Name:** `VeriLens-Forensics` (`verilens-forensics` v1.0.0)  
**Date:** December 2026  

---

## 1. Executive Summary & Problem Statement

Digital photographs are routinely altered using localized splicing, copy-move cloning, diffusion-based inpainting, or full-frame generative synthesis, and then re-compressed through messaging and social-media channels (e.g., WhatsApp, Instagram). Conventional RGB-only image classifiers rely heavily on fragile spatial textures that degrade under lossy JPEG compression and provide no pixel-level localization or forensic explainability.

**VeriLens** is an end-to-end, full-stack image forensics system combining:
1. **`VeriLensNet` (`src/model.py`)**: A quad-branch multimodal deep neural network integrating **Spatial RGB** (EfficientNet-B0), **Sensor Physics** (frozen Spatial Rich Model high-pass filters + CNN), **2D Frequency Spectrum** (log-magnitude FFT + CNN), and **Forensic Metadata** (Error Level Analysis statistics + EXIF integrity flags) with **Gated Multimodal Attention Fusion** and dual **Classification + Pixel-Level Forgery Mask Localization** heads.
2. **`PhysicsForensicAnalyzer` (`src/physics_analyzer.py`)**: A domain-agnostic invariant analyzer evaluating proportional edge-normalized ELA, proportional texture-normalized SRM noise residuals, disjoint copy-move block matching, center-crop 2D FFT spectral spikes, and extended container/XMP/PNG editing software metadata.
3. **Deterministic Forensic Audit Engine (`src/report_generator.py`)**: Translates neural and physical telemetry into structured forensic verdicts (`AUTHENTIC` / `MANIPULATED`), confidence tiers, dominant modality attribution, and human-readable audit findings.
4. **Full-Stack Workstation (`backend/api.py`, `frontend/`)**: FastAPI inference service paired with a dark-mode browser workstation displaying Original Input, SRM Sensor Noise Residual, 2D FFT Frequency Spectrum, Forgery Mask Heatmap Overlay, Modality Attention Bars, and JSON Report Export.

---

## 2. System Architecture & Repository Structure

```text
verilens-forensics/
├── backend/
│   ├── __init__.py
│   └── api.py                     # FastAPI REST API (/api/analyze, /) & static UI
├── configs/
│   └── config.yaml                # Hyperparameters for data, laundering, model & training
├── docs/
│   └── robustness_curve.png       # Real-dataset JPEG compression robustness curve
├── frontend/
│   ├── index.html                 # VeriLens Forensic Workstation UI
│   ├── styles.css                 # Dark-mode responsive layout
│   └── app.js                     # Drag-and-drop upload, map rendering & JSON export
├── scripts/
│   ├── prepare_real_dataset.py    # Downloads & splits real Hugging Face forensic datasets
│   ├── generate_dataset.py        # Synthetic multi-attack dataset & mask generator
│   ├── build_full_report.py       # Technical monograph generator
│   └── build_project_document.py  # Project document (.docx) generator
├── src/
│   ├── __init__.py
│   ├── srm_filters.py             # Non-trainable 3-kernel SRMConv2d layer
│   ├── transforms.py              # SocialMediaLaundering, 2D FFT, ELA & EXIF extraction
│   ├── physics_analyzer.py        # PhysicsForensicAnalyzer & extended metadata check
│   ├── dataset.py                 # ForensicImageDataset, collect_dataset_samples, SyntheticDemoDataset
│   ├── model.py                   # VeriLensNet, LightweightBranchCNN, ForgeryMaskDecoder
│   ├── losses.py                  # VeriLensJointLoss (CrossEntropy + DiceBCELoss)
│   ├── report_generator.py        # Deterministic Forensic Audit Report engine
│   ├── train.py                   # Training & ablation script (rgb_only, rgb_fft, full)
│   └── evaluate.py                # JPEG robustness evaluation (Q=100, 85, 70, 50)
├── tests/
│   ├── test_api.py                # FastAPI endpoint tests
│   ├── test_model.py              # VeriLensNet forward, ablation & loss tests
│   ├── test_physics.py            # PhysicsForensicAnalyzer authentic/tampered tests
│   ├── test_report.py             # Audit report generation tests
│   ├── test_srm.py                # SRMConv2d shape, freezing & clamping tests
│   └── test_transforms.py         # FFT, ELA, EXIF, JPEG & laundering tests
├── PROJECT_DOCUMENT.md            # This project document
├── pyproject.toml                 # PEP 621 package specification
├── requirements.txt               # Dependencies
└── README.md                      # Quick start & CLI usage
```

---

## 3. Core Technical Design

### 3.1 `VeriLensNet` Tri-Modal Neural Architecture (`src/model.py`)
| Component | Input | Architecture | Output |
|---|---|---|---|
| **Spatial RGB Branch** | `(B, 3, 256, 256)` | Pretrained `efficientnet_b0` features + `AdaptiveAvgPool2d` + `Linear(1280, 256)` | `256`-d embedding + `(B, 1280, 8, 8)` feature map |
| **Sensor Physics Branch** | `(B, 3, 256, 256)` | Frozen `SRMConv2d` (`5×5`, 3 kernels, clamped `[-3, 3]`) + `LightweightBranchCNN` (`32→64→128`) | `128`-d embedding + `(B, 128, 32, 32)` map |
| **Frequency Branch** | `(B, 1, 256, 256)` | 2D FFT `20*log(\|F_shift\| + 1e-8)` normalized to `[0, 1]` + `LightweightBranchCNN` (`32→64→128`) | `128`-d embedding |
| **Forensic Metadata Branch** | `(B, 6)` | `[ela_mean, ela_std, ela_max, has_exif, has_camera_make, has_software_tag]` → `Linear(6,32)→LayerNorm→ReLU→Linear(32,64)→ReLU` | `64`-d embedding |
| **Gated Attention Fusion** | `(B, 576)` | `Linear(576, 4) → Softmax(dim=1)` weighting each branch embedding | `4` interpretable modality weights |
| **Classification Head** | `(B, 576)` | `Dropout(0.35) → Linear(576, 128) → ReLU → Dropout(0.175) → Linear(128, 2)` | `[Authentic, Manipulated]` logits |
| **Localization Decoder** | `(B, 1408, 32, 32)` | Upsampled `s_fmap` concatenated with `srm_fmap` → 3 `Conv+BN+ReLU+2x Bilinear` blocks | `(B, 1, 256, 256)` forgery mask logits |

### 3.2 Joint Multi-Task Loss (`src/losses.py`)
```text
L_total = CrossEntropyLoss(cls_logits, labels) + 0.5 * DiceBCELoss(mask_logits, masks)
DiceBCELoss = 0.5 * BCEWithLogitsLoss + 0.5 * (1 - SoftDice(smooth=1.0))
```

### 3.3 Domain-Agnostic Physical Invariant Analysis (`src/physics_analyzer.py`)
To complement neural features and provide strong physical evidence across out-of-distribution photography, `PhysicsForensicAnalyzer` evaluates:
1. **Proportional Error Level Analysis (`p_ela`):** Re-compresses the image (capped at 512px) at JPEG `Q=90`, computes `16×16` block ELA normalized by `(4.0 + grd_blk)`, and measures robust MAD Z-scores (`96th` percentile).
2. **Proportional SRM Noise Continuity (`p_srm`):** Computes `16×16` block medians of `SRMConv2d` residuals normalized by `(3.0 + grd_blk_med)`.
3. **Copy-Move Block Matching (`p_cm`):** Extracts `16×16` structured blocks (`stride=4`, `std > 18.0`, `gx > 2.5`, `gy > 2.5`), matches normalized cross-correlation (`sim > 0.986`, spatial distance `>= 36 px`, RGB `MAE <= 9.5`), and verifies `>= 3` disjoint `16×16` source grid cells sharing a coherent displacement vector.
4. **Native-Crop 2D FFT Spectral Peak Z-Score (`p_fft`):** Computes log-magnitude FFT on a `256×256` center crop (avoiding bilinear downsampling erasure) and flags off-axis periodic peaks.
5. **Extended Container & Software Metadata (`inspect_extended_metadata`):** Scans both EXIF tags and PIL container chunks (`PNG tEXt`, XMP, comments) for editing or generative tool signatures (`Photoshop`, `GIMP`, `Lightroom`, `Canva`, `Stable Diffusion`, `ComfyUI`, `Midjourney`, `DALL-E`, `Firefly`, `Flux`, etc.).

### 3.4 Social-Media Laundering Simulation (`src/transforms.py`, `configs/config.yaml`)
During training (`laundering.enabled: true`), images undergo stochastic degradation simulating messaging/social platforms:
- Bilinear downscale-upscale resampling (`resize_prob: 0.25`, scale `0.6–0.9`)
- Gaussian blur (`blur_prob: 0.25`, radius `0.4–1.2`)
- Lossy JPEG re-compression (`jpeg_prob: 0.5`, quality `40–90`)

---

## 4. Datasets & Training Configuration

### 4.1 Real-World Forensic Datasets (`scripts/prepare_real_dataset.py`)
Populated from Hugging Face Hub using two non-overlapping splits:
- **Localized Tampering & Masks:** `KhangTruong/Tampered-Images-Combined-Dataset` (`CocoGlide`, `OpenSDID_SDXL`, `OpenSDID_Flux.1`, `OpenSDID_SD1.5`, `SAGI-D`, `TGIF2_flux1dev`).
- **Full-Frame AI vs. Real:** `eddyfox8812/ai-vs-real-2k-images`.

| Split | Directory | Authentic | Manipulated | Total | Notes |
|---|---|---|---|---|---|
| **Train / Validation** | `data/` | 149 | 185 | 334 | 80/20 random split (`268` train / `66` val); includes pixel masks for localized edits |
| **Held-Out Test** | `data_eval_real/` | 80 | 80 | 148* | Strictly excluded from training (`cross_test-00000-of-00001.parquet` + `test/real`, `test/ai`) |

*\*148 unique files collected by `collect_dataset_samples` after deduplication across formats.*

### 4.2 Training Run (`src/train.py`)
Executed on CPU with `EfficientNet-B0` early backbone stages (`[:6]`) frozen for fast, stable transfer learning:
```bash
python -m src.train --ablation full --epochs 5 --batch-size 16 --lr 0.0008
```

| Epoch | Train Loss | Val AUC | Val F1 | Mask IoU | Checkpoint Action |
|---|---|---|---|---|---|
| **01** | `0.9807` | **`0.8406`** | `0.6786` | **`0.5684`** | Saved `checkpoints/verilens_full_best.pt` |
| **02** | `0.7227` | `0.7558` | `0.6849` | `0.3747` | — |
| **03** | `0.5885` | `0.7982` | `0.7164` | `0.4166` | — |
| **04** | `0.4801` | `0.7760` | `0.7500` | `0.3763` | — |
| **05** | `0.4192` | `0.7834` | **`0.7536`** | `0.3710` | — |

---

## 5. Experimental Verification & Test Results

### 5.1 Held-Out Real-World Evaluation (`data_eval_real/`, 148 Unseen Images)
| Metric | Score |
|---|---|
| **AUC-ROC** | `0.7069` |
| **Accuracy** | `64.86%` |
| **F1-Score** | `0.6438` |
| **Precision** | `67.14%` |
| **Recall** | `61.84%` |
| **Mean Mask IoU** | `0.4805` |

### 5.2 Social-Media / JPEG Compression Robustness (`src/evaluate.py`, `data/`)
Evaluated `checkpoints/verilens_full_best.pt` across JPEG qualities `100, 85, 70, 50`:

| JPEG Quality | Simulated Channel | AUC-ROC |
|---|---|---|
| **Q = 100** | Uncompressed / Lossless | `0.9112` |
| **Q = 85** | Standard Web / Telegram | `0.9081` |
| **Q = 70** | Social Feed (Instagram / FB) | `0.9008` |
| **Q = 50** | Heavy Messaging (WhatsApp) | `0.8960` |

![VeriLens JPEG Compression Robustness Curve](docs/robustness_curve.png)

### 5.3 Live Server Inference Spot-Checks (`POST /api/analyze`)
- **Held-out `CocoGlide` real photos:** 4/4 `AUTHENTIC` (`46.86% – 48.59%` manipulation probability).
- **Held-out `CocoGlide` tampered photos:** 4/4 `MANIPULATED` (`50.64% – 99.10%` manipulation probability; `2.81% – 73.35%` localized mask area).
- **`skimage.data` real-life spot checks:** `chelsea_cat_j88` (`49.3%` `AUTHENTIC`), `astronaut_j88` (`49.36%` `AUTHENTIC`), `real_copymove` (`83.23%` `MANIPULATED`), `real_photoshop` (`94.98%` `MANIPULATED`).

### 5.4 Automated Unit Test Suite
```bash
python -m unittest discover -s tests -p "test_*.py" -v
```
- **Result:** **20 / 20 tests passed** across `test_api.py`, `test_model.py`, `test_physics.py`, `test_report.py`, `test_srm.py`, and `test_transforms.py`.

---

## 6. Deployment & API Reference

### 6.1 Running Locally
```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. (Optional) Download & prepare real datasets
python scripts/prepare_real_dataset.py

# 3. (Optional) Train full tri-modal checkpoint
python -m src.train --ablation full --epochs 25

# 4. Launch Forensic Workstation
uvicorn backend.api:app --host 127.0.0.1 --port 8000
```

### 6.2 REST API Contract
- **`GET /`**: Serves the VeriLens Forensic Workstation (`frontend/index.html`).
- **`POST /api/analyze`**: Accepts `multipart/form-data` image upload (`file`) and returns JSON:
  - `report`: `timestamp_utc`, `verdict`, `confidence_pct`, `manipulation_probability`, `risk_tier`, `tampered_area_pct`, `dominant_modality`, `summary`, `findings`, `metadata`, `model_status`.
  - `modality_weights`: Normalized attention weights for `Spatial RGB`, `Sensor Noise (SRM)`, `Frequency (FFT)`, and `Metadata (EXIF/ELA)`.
  - `visuals`: Base64 PNG maps for `original`, `srm_noise`, `fft_spectrum`, and `forgery_overlay`.

---

## 7. Known Limitations & Future Work
1. **CPU Training Budget & Checkpoint Selection:** Training was executed on CPU for 5 epochs on 334 samples (`Epoch 1` selected by composite score). Training for 25 epochs on GPU across the full `KhangTruong` + `CASIA v2.0` + `GenImage` corpora is expected to substantially improve held-out accuracy and generalization on EXIF-free photographs.
2. **Extreme Downscaling:** Images below `128×128` pixels lose high-frequency PRNU and DCT block support required for SRM and ELA analysis.
3. **Future Extensions:** Optical-flow / inter-frame PRNU consistency for video deepfakes, Swin/EVA-02 spatial backbones, and cryptographic SHA-256 chain-of-custody hashing in exported JSON audit reports.
