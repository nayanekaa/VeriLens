"""
Downloads and organizes real-world forensic datasets from Hugging Face Hub:
  1. KhangTruong/Tampered-Images-Combined-Dataset
     (CocoGlide, OpenSDID_SDXL/Flux.1/SD1.5, SAGI-D, TGIF2_flux1dev with pixel masks)
  2. eddyfox8812/ai-vs-real-2k-images (Real photos vs AI-generated images)

Populates:
  - data/authentic/, data/manipulated/, data/masks/  (training + validation)
  - data_eval_real/authentic/, data_eval_real/manipulated/, data_eval_real/masks/  (strictly held-out test set)
"""

import io
import os
import glob
from PIL import Image
import polars as pl
from huggingface_hub import HfApi, hf_hub_download


def _clear_dir(path: str):
    os.makedirs(path, exist_ok=True)
    for f in glob.glob(os.path.join(path, "*")):
        if os.path.isfile(f) and not f.endswith(".gitkeep"):
            os.remove(f)


def _save_bytes_as_image(raw_bytes: bytes, out_path: str, is_mask: bool = False):
    img = Image.open(io.BytesIO(raw_bytes))
    img = img.convert("L") if is_mask else img.convert("RGB")
    ext = os.path.splitext(out_path)[1].lower()
    if ext in (".jpg", ".jpeg"):
        img.save(out_path, format="JPEG", quality=92)
    else:
        img.save(out_path, format="PNG")


def prepare_datasets():
    for d in (
        "data/authentic",
        "data/manipulated",
        "data/masks",
        "data_eval_real/authentic",
        "data_eval_real/manipulated",
        "data_eval_real/masks",
    ):
        _clear_dir(d)

    repo_tampered = "KhangTruong/Tampered-Images-Combined-Dataset"
    repo_aivsreal = "eddyfox8812/ai-vs-real-2k-images"

    # 1. Held-out real evaluation split (cross_test-00000-of-00001.parquet -> 120 rows)
    eval_pq = hf_hub_download(repo_tampered, "data/cross_test-00000-of-00001.parquet", repo_type="dataset")
    eval_df = pl.read_parquet(eval_pq)
    held_out_ids = set(eval_df["id"].to_list())

    eval_auth_cnt, eval_manip_cnt = 0, 0
    for row in eval_df.iter_rows(named=True):
        stem = f"eval_{row['dataset']}_{row['id']}".replace("/", "_").replace(" ", "_")
        img_bytes = row["image"]["bytes"]
        if row["label"] == 0:
            _save_bytes_as_image(img_bytes, os.path.join("data_eval_real/authentic", f"{stem}.jpg"))
            eval_auth_cnt += 1
        else:
            _save_bytes_as_image(img_bytes, os.path.join("data_eval_real/manipulated", f"{stem}.png"))
            if row["mask"] and row["mask"].get("bytes"):
                _save_bytes_as_image(
                    row["mask"]["bytes"], os.path.join("data_eval_real/masks", f"{stem}.png"), is_mask=True
                )
            eval_manip_cnt += 1

    # 2. Training/Val real localized tampering from shards 00000, 00014, 00015
    shard_0 = pl.read_parquet(
        hf_hub_download(repo_tampered, "data/cross_test-00000-of-00019.parquet", repo_type="dataset")
    )
    shard_14 = pl.read_parquet(
        hf_hub_download(repo_tampered, "data/cross_test-00014-of-00019.parquet", repo_type="dataset")
    )
    shard_15 = pl.read_parquet(
        hf_hub_download(repo_tampered, "data/cross_test-00015-of-00019.parquet", repo_type="dataset")
    )

    train_auth_cnt, train_manip_cnt = 0, 0
    seen_ids = set(held_out_ids)

    def collect_from_df(df, max_auth, max_manip):
        nonlocal train_auth_cnt, train_manip_cnt
        a_added, m_added = 0, 0
        for row in df.iter_rows(named=True):
            rid = row["id"]
            if rid in seen_ids:
                continue
            if row["label"] == 0 and a_added < max_auth:
                seen_ids.add(rid)
                stem = f"real_{row['dataset']}_{train_auth_cnt:03d}".replace("/", "_")
                _save_bytes_as_image(row["image"]["bytes"], os.path.join("data/authentic", f"{stem}.jpg"))
                a_added += 1
                train_auth_cnt += 1
            elif row["label"] == 1 and m_added < max_manip:
                seen_ids.add(rid)
                stem = f"manip_{row['dataset']}_{train_manip_cnt:03d}".replace("/", "_")
                _save_bytes_as_image(row["image"]["bytes"], os.path.join("data/manipulated", f"{stem}.png"))
                if row["mask"] and row["mask"].get("bytes"):
                    _save_bytes_as_image(
                        row["mask"]["bytes"], os.path.join("data/masks", f"{stem}.png"), is_mask=True
                    )
                m_added += 1
                train_manip_cnt += 1
            if a_added >= max_auth and m_added >= max_manip:
                break

    # Balanced mix across CocoGlide/SAGI-D (shard_0) and OpenSDID_SDXL/TGIF2 (shard_14/15)
    collect_from_df(shard_0, max_auth=23, max_manip=65)
    collect_from_df(shard_14, max_auth=60, max_manip=45)
    collect_from_df(shard_15, max_auth=40, max_manip=15)

    # 3. Add Real vs Full-Frame AI-Generated Images from eddyfox8812/ai-vs-real-2k-images
    api = HfApi()
    repo_files = [s.rfilename for s in api.dataset_info(repo_aivsreal, files_metadata=False).siblings]
    train_real_files = sorted([f for f in repo_files if f.startswith("train/real/")])[:60]
    train_ai_files = sorted([f for f in repo_files if f.startswith("train/ai/")])[:60]
    test_real_files = sorted([f for f in repo_files if f.startswith("test/real/")])[:20]
    test_ai_files = sorted([f for f in repo_files if f.startswith("test/ai/")])[:20]

    for idx, rf in enumerate(train_real_files):
        p = hf_hub_download(repo_aivsreal, rf, repo_type="dataset")
        Image.open(p).convert("RGB").save(os.path.join("data/authentic", f"aivr_real_{idx:03d}.jpg"), quality=92)
        train_auth_cnt += 1

    for idx, af in enumerate(train_ai_files):
        p = hf_hub_download(repo_aivsreal, af, repo_type="dataset")
        Image.open(p).convert("RGB").save(os.path.join("data/manipulated", f"aivr_ai_{idx:03d}.jpg"), quality=92)
        train_manip_cnt += 1

    for idx, rf in enumerate(test_real_files):
        p = hf_hub_download(repo_aivsreal, rf, repo_type="dataset")
        Image.open(p).convert("RGB").save(os.path.join("data_eval_real/authentic", f"eval_aivr_real_{idx:03d}.jpg"), quality=92)
        eval_auth_cnt += 1

    for idx, af in enumerate(test_ai_files):
        p = hf_hub_download(repo_aivsreal, af, repo_type="dataset")
        Image.open(p).convert("RGB").save(os.path.join("data_eval_real/manipulated", f"eval_aivr_ai_{idx:03d}.jpg"), quality=92)
        eval_manip_cnt += 1

    print(
        f"[RealDataset] Train/Val ready in 'data/': {train_auth_cnt} authentic, "
        f"{train_manip_cnt} manipulated."
    )
    print(
        f"[RealDataset] Held-out Test ready in 'data_eval_real/': {eval_auth_cnt} authentic, "
        f"{eval_manip_cnt} manipulated."
    )


if __name__ == "__main__":
    prepare_datasets()
