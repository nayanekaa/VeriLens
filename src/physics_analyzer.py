import io
import numpy as np
import torch
from PIL import Image
from src.srm_filters import SRMConv2d

EDITING_SOFTWARE_KEYWORDS = (
    "photoshop",
    "gimp",
    "lightroom",
    "canva",
    "picsart",
    "snapseed",
    "pixlr",
    "corel",
    "affinity",
    "paint.net",
    "mspaint",
    "imagemagick",
    "stable diffusion",
    "automatic1111",
    "comfyui",
    "midjourney",
    "dall-e",
    "dalle",
    "firefly",
    "flux",
    "remini",
    "faceapp",
    "meitu",
    "adobe",
)


def inspect_extended_metadata(pil_image: Image.Image, base_meta_info: dict) -> dict:
    """Inspects EXIF and non-EXIF container chunks (XMP, PNG tEXt/iTXt) for editing/AI tools."""
    info = dict(base_meta_info)
    detected_tools = []

    sw_tag = str(info.get("software_tag", "None")).lower()
    if sw_tag and sw_tag != "none":
        for kw in EDITING_SOFTWARE_KEYWORDS:
            if kw in sw_tag:
                detected_tools.append(info["software_tag"])
                break

    # Inspect PIL info dict (PNG chunks, JPEG APP/XMP/comment segments)
    raw_info = getattr(pil_image, "info", {}) or {}
    for k, v in raw_info.items():
        if isinstance(v, (str, bytes)):
            text = v.decode("utf-8", errors="ignore") if isinstance(v, bytes) else v
            lower = f"{k} {text}".lower()
            if k.lower() in ("parameters", "prompt", "workflow", "dream"):
                detected_tools.append(f"AI Generation Metadata ({k})")
            for kw in EDITING_SOFTWARE_KEYWORDS:
                if kw in lower:
                    detected_tools.append(kw.title())

    # Deduplicate while preserving order
    seen = set()
    unique_tools = []
    for t in detected_tools:
        tl = t.lower()
        if tl not in seen:
            seen.add(tl)
            unique_tools.append(t)

    info["detected_editing_tools"] = unique_tools
    if unique_tools and info.get("software_tag", "None") == "None":
        info["software_tag"] = unique_tools[0]
    return info


def _compute_copy_move_evidence(rgb_256: np.ndarray, gray_256: np.ndarray) -> tuple[float, np.ndarray]:
    """
    Detects cloned textured regions via normalized 16x16 block correlation
    filtered by pixel-level RGB RMSE and coherent spatial displacement vectors.
    """
    grid = 16
    stride = 4
    blocks_norm = []
    blocks_rgb = []
    coords = []
    for y in range(0, 256 - grid + 1, stride):
        for x in range(0, 256 - grid + 1, stride):
            patch = gray_256[y : y + grid, x : x + grid]
            std = float(np.std(patch))
            # Require genuine 2D structure (both x and y gradients) to reject 1D straight edges/walls
            gx = np.abs(np.diff(patch, axis=1)).mean()
            gy = np.abs(np.diff(patch, axis=0)).mean()
            if std > 18.0 and gx > 2.5 and gy > 2.5:
                norm_patch = (patch - np.mean(patch)) / (std * grid + 1e-6)
                blocks_norm.append(norm_patch.reshape(-1))
                blocks_rgb.append(rgb_256[y : y + grid, x : x + grid].reshape(-1))
                coords.append((y, x))

    mask = np.zeros((256, 256), dtype=np.float32)
    if len(blocks_norm) < 8:
        return 0.0, mask

    if len(blocks_norm) > 1800:
        # Subsample on an even spatial grid (stride 8) so shift alignment is preserved
        even_idx = [k for k, (yy, xx) in enumerate(coords) if yy % 8 == 0 and xx % 8 == 0]
        blocks_norm = [blocks_norm[k] for k in even_idx]
        blocks_rgb = [blocks_rgb[k] for k in even_idx]
        coords = [coords[k] for k in even_idx]

    B = np.stack(blocks_norm, axis=0)  # (N, 256)
    sim = B @ B.T
    coords_arr = np.array(coords)

    dy = coords_arr[:, 0:1] - coords_arr[:, 0:1].T
    dx = coords_arr[:, 1:2] - coords_arr[:, 1:2].T
    dist2 = dy * dy + dx * dx

    # Require spatial separation >= 36 px and high correlation > 0.986
    matches = np.argwhere((sim > 0.986) & (dist2 >= 36 * 36))
    if len(matches) == 0:
        return 0.0, mask

    # Verify raw RGB similarity and group by displacement + disjoint 16x16 grid cells
    R = np.stack(blocks_rgb, axis=0).astype(np.float32)
    shifts = {}
    for i, j in matches:
        if i >= j:
            continue
        mae = float(np.mean(np.abs(R[i] - R[j])))
        if mae > 9.5:
            continue
        sy = int(coords_arr[j, 0] - coords_arr[i, 0])
        sx = int(coords_arr[j, 1] - coords_arr[i, 1])
        key = (sy // 8, sx // 8)
        shifts.setdefault(key, []).append((i, j))

    # Count distinct non-overlapping 16x16 source cells per displacement to reject small symmetries
    best_pairs = []
    best_disjoint = 0
    for pairs in shifts.values():
        disjoint_cells = {(int(coords_arr[i, 0]) // 16, int(coords_arr[i, 1]) // 16) for i, _ in pairs}
        if len(disjoint_cells) > best_disjoint:
            best_disjoint = len(disjoint_cells)
            best_pairs = pairs

    if best_disjoint < 3:
        return 0.0, mask

    for i, j in best_pairs:
        y1, x1 = coords_arr[i]
        y2, x2 = coords_arr[j]
        mask[y1 : y1 + grid, x1 : x1 + grid] = 1.0
        mask[y2 : y2 + grid, x2 : x2 + grid] = 1.0

    score = min(1.0, 0.55 + 0.12 * (best_disjoint - 3))
    return float(score), mask


class PhysicsForensicAnalyzer:
    """
    Domain-agnostic physical forensic invariant analyzer.
    Measures localized ELA compression mismatches, SRM sensor noise discontinuities,
    2D FFT periodic upsampling spikes, copy-move cloning, and metadata integrity.
    """

    def __init__(self):
        self.srm = SRMConv2d(in_channels=3)
        self.srm.eval()

    def analyze(self, pil_image: Image.Image, meta_info: dict) -> dict:
        rgb = pil_image.convert("RGB")
        w, h = rgb.size

        # 1. Native-resolution (capped at 512px) ELA for compression-history mismatch
        if max(w, h) > 512:
            scale = 512.0 / max(w, h)
            proc_size = (max(32, int(w * scale)), max(32, int(h * scale)))
            rgb_proc = rgb.resize(proc_size, Image.BILINEAR)
        else:
            rgb_proc = rgb

        buf = io.BytesIO()
        rgb_proc.save(buf, format="JPEG", quality=90)
        buf.seek(0)
        resaved = Image.open(buf).convert("RGB")

        ela_raw = np.abs(
            np.array(rgb_proc, dtype=np.float32) - np.array(resaved, dtype=np.float32)
        ).mean(axis=2)
        ela_256 = np.array(
            Image.fromarray(ela_raw.astype(np.float32)).resize((256, 256), Image.BILINEAR)
        )

        rgb_256 = rgb.resize((256, 256), Image.BILINEAR)
        gray_256 = np.array(rgb_256.convert("L"), dtype=np.float32)
        gx = np.abs(np.diff(gray_256, axis=1, prepend=gray_256[:, :1]))
        gy = np.abs(np.diff(gray_256, axis=0, prepend=gray_256[:1, :]))
        grad_256 = gx + gy

        # Block-wise (16x16 grid of 16x16 blocks) edge- and variance-normalized ELA
        ela_blk = ela_256.reshape(16, 16, 16, 16).mean(axis=(1, 3))
        grd_blk = grad_256.reshape(16, 16, 16, 16).mean(axis=(1, 3))
        std_blk = gray_256.reshape(16, 16, 16, 16).std(axis=(1, 3))
        ela_norm = ela_blk / (1.0 + 0.08 * grd_blk + 0.04 * std_blk)
        ela_med = float(np.median(ela_norm))
        ela_mad = float(np.median(np.abs(ela_norm - ela_med)))
        ela_p75 = float(np.percentile(ela_norm, 75))
        ela_scale = max(1.4826 * ela_mad, 0.35 * ela_p75, 0.30)
        ela_z = np.maximum(0.0, (ela_norm - ela_med) / ela_scale)
        ela_z_score = float(np.percentile(ela_z, 96))

        # Smooth spatial ELA anomaly mask (256x256)
        ela_blk_prob = np.clip((ela_z - 1.6) / 3.5, 0.0, 1.0).astype(np.float32)
        ela_mask_256 = np.array(
            Image.fromarray(ela_blk_prob).resize((256, 256), Image.BILINEAR),
            dtype=np.float32,
        )

        # 2. SRM Sensor Noise Variance Discontinuity (native crop/512px if large, else 256px)
        arr_256 = np.array(rgb_256, dtype=np.float32) / 255.0
        t_256 = torch.from_numpy(arr_256).permute(2, 0, 1).unsqueeze(0)
        with torch.no_grad():
            srm_256 = self.srm(t_256)[0].abs().mean(dim=0).numpy()

        # Block median is robust to isolated sharp object edges while sensitive to noise floor changes
        srm_blk_med = np.median(srm_256.reshape(16, 16, 16, 16), axis=(1, 3))
        srm_global_med = float(np.median(srm_blk_med))
        srm_mad = float(np.median(np.abs(srm_blk_med - srm_global_med)))
        srm_scale = max(1.4826 * srm_mad, 0.14 * (srm_global_med + 0.002), 0.0018)
        srm_z = np.abs(srm_blk_med - srm_global_med) / srm_scale
        srm_z_score = float(np.percentile(srm_z, 95))

        srm_blk_prob = np.clip((srm_z - 0.85) / 1.5, 0.0, 1.0).astype(np.float32)
        srm_mask_256 = np.array(
            Image.fromarray(srm_blk_prob).resize((256, 256), Image.BILINEAR),
            dtype=np.float32,
        )

        # 3. Native-scale 2D FFT Periodic Peak Anomaly (no bilinear downsampling!)
        if w >= 256 and h >= 256:
            left = (w - 256) // 2
            top = (h - 256) // 2
            fft_crop = rgb.crop((left, top, left + 256, top + 256)).convert("L")
        else:
            fft_crop = rgb_256.convert("L")
        fft_gray = np.array(fft_crop, dtype=np.float32)
        f_mag = np.log1p(np.abs(np.fft.fftshift(np.fft.fft2(fft_gray))))
        yy, xx = np.ogrid[:256, :256]
        dist = np.sqrt((yy - 128) ** 2 + (xx - 128) ** 2)
        # Exclude DC + cross axes (+-4px) to avoid horizontal/vertical image border leakage
        valid_mask = (dist > 14) & (np.abs(yy - 128) > 3) & (np.abs(xx - 128) > 3)
        hf = f_mag[valid_mask]
        hf_med = float(np.median(hf))
        hf_mad = 1.4826 * float(np.median(np.abs(hf - hf_med))) + 1e-4
        fft_peak_z = float((np.max(hf) - hf_med) / hf_mad) if hf_mad > 1e-3 else 0.0

        # 4. Copy-Move Self-Similarity Cloning
        cm_score, cm_mask_256 = _compute_copy_move_evidence(np.array(rgb_256, dtype=np.float32), gray_256)

        # 5. Extended Metadata & Software Signature Inspection
        ext_meta = inspect_extended_metadata(pil_image, meta_info)
        has_editing_tool = len(ext_meta.get("detected_editing_tools", [])) > 0

        # Combine physics scores into calibrated [0, 1] tampering probability
        p_ela = float(np.clip((ela_z_score - 2.1) / 2.2, 0.0, 1.0))
        p_srm = float(np.clip((srm_z_score - 1.35) / 1.2, 0.0, 1.0))
        p_fft = float(np.clip((fft_peak_z - 5.5) / 2.0, 0.0, 1.0))
        p_cm = cm_score
        p_meta = 0.90 if has_editing_tool else 0.0

        # Multi-signal corroboration boost when two independent physics cues agree
        active_cues = sum(1 for p in (p_ela, p_srm, p_fft, p_cm, p_meta) if p >= 0.35)
        max_cue = max(p_ela, p_srm, p_fft, p_cm, p_meta)
        if active_cues >= 2:
            physics_prob = min(0.99, max_cue + 0.12 * (active_cues - 1))
        else:
            physics_prob = max_cue

        # Combined spatial mask
        physics_mask = np.clip(
            np.maximum.reduce([ela_mask_256, srm_mask_256, cm_mask_256]),
            0.0,
            1.0,
        )

        # Evidence flags for explainable reporting
        evidence = []
        if p_ela >= 0.45:
            evidence.append(
                f"Localized JPEG Error Level Analysis (ELA) mismatch detected (Z={ela_z_score:.2f}), indicating inconsistent compression history."
            )
        if p_srm >= 0.45:
            evidence.append(
                f"Camera sensor noise (SRM PRNU) discontinuity isolated across regions (Z={srm_z_score:.2f}), consistent with splicing or local inpainting."
            )
        if p_cm >= 0.45:
            evidence.append(
                "Coherent duplicated texture blocks detected across non-adjacent regions, consistent with copy-move cloning."
            )
        if p_fft >= 0.45:
            evidence.append(
                f"Periodic 2D FFT spectral peaks detected (Z={fft_peak_z:.2f}), consistent with generative upsampling or resampling."
            )
        if has_editing_tool:
            tools_str = ", ".join(ext_meta["detected_editing_tools"])
            evidence.append(
                f"Container/EXIF metadata carries editing or generative tool signature: {tools_str}."
            )

        return {
            "physics_prob": float(physics_prob),
            "physics_mask": physics_mask,
            "ela_z_score": round(ela_z_score, 3),
            "srm_z_score": round(srm_z_score, 3),
            "fft_peak_z": round(fft_peak_z, 3),
            "copy_move_score": round(cm_score, 3),
            "channel_probs": {
                "Spatial RGB": round(max(p_cm, p_ela * 0.5), 4),
                "Sensor Noise (SRM)": round(p_srm, 4),
                "Frequency (FFT)": round(p_fft, 4),
                "Metadata (EXIF/ELA)": round(max(p_ela, p_meta), 4),
            },
            "evidence": evidence,
            "extended_meta": ext_meta,
        }
