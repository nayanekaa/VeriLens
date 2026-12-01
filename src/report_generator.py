from datetime import datetime, timezone


def generate_forensic_report(
    prob_manipulated: float,
    modality_weights: dict,
    tampered_area_pct: float,
    meta_info: dict,
    demo_mode: bool = False,
    physics_evidence: list[str] | None = None,
) -> dict:
    """
    Deterministic Forensic Telemetry Engine.
    Translates neural network outputs into an explainable forensic audit report.
    """
    verdict = "MANIPULATED" if prob_manipulated >= 0.5 else "AUTHENTIC"
    confidence = prob_manipulated if verdict == "MANIPULATED" else (1.0 - prob_manipulated)

    if confidence >= 0.85:
        risk_tier = "HIGH CONFIDENCE"
    elif confidence >= 0.65:
        risk_tier = "MODERATE CONFIDENCE"
    else:
        risk_tier = "INCONCLUSIVE / REVIEW RECOMMENDED"

    dominant_modality = max(modality_weights, key=modality_weights.get)
    findings = []

    if verdict == "MANIPULATED":
        if tampered_area_pct > 75.0:
            findings.append(
                f"Full-frame synthetic signature detected ({tampered_area_pct:.1f}% surface area), "
                "consistent with generative AI (Diffusion/GAN) synthesis."
            )
        elif tampered_area_pct > 5.0:
            findings.append(
                f"Localized tampering region isolated covering {tampered_area_pct:.1f}% of the frame, "
                "consistent with splicing, inpainting, or copy-move manipulation."
            )
        else:
            findings.append(
                "Subtle global post-processing or compression anomalies detected without a large contiguous splice."
            )
    else:
        findings.append(
            "Spatial lighting, camera sensor noise continuity, and frequency spectrum align with optical capture."
        )

    if not meta_info.get("has_exif", False):
        findings.append(
            "EXIF camera headers are absent (common in AI-generated media or social-media laundered files)."
        )
    elif meta_info.get("software_tag", "None") != "None":
        findings.append(
            f"Editing software metadata signature detected: '{meta_info['software_tag']}'."
        )

    if meta_info.get("ela_std", 0.0) > 0.04:
        findings.append(
            f"Elevated Error Level Analysis (ELA) variance ({meta_info['ela_std']:.4f}) indicates uneven JPEG re-compression."
        )

    if physics_evidence:
        for ev in physics_evidence:
            if ev not in findings:
                findings.append(ev)

    summary = (
        f"VeriLens classified this image as {verdict} ({confidence * 100:.1f}% confidence). "
        f"Primary forensic signal was driven by the {dominant_modality} branch "
        f"({modality_weights[dominant_modality] * 100:.1f}% attention weight)."
    )

    return {
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "verdict": verdict,
        "confidence_pct": round(confidence * 100.0, 2),
        "manipulation_probability": round(prob_manipulated * 100.0, 2),
        "risk_tier": risk_tier,
        "tampered_area_pct": round(tampered_area_pct, 2),
        "dominant_modality": dominant_modality,
        "summary": summary,
        "findings": findings,
        "metadata": meta_info,
        "model_status": "Demo (Untrained Weights)" if demo_mode else "Trained Checkpoint Loaded",
    }
