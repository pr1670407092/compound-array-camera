"""Dataset registry and loaders. Raw data stays outside the repository tree."""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np

from . import color

RAW = Path(__file__).resolve().parents[2] / "datasets" / "raw"


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def registry():
    g_root = RAW / "gehler_shi"
    g_imgs = list(g_root.rglob("*.png")) if g_root.exists() else []
    c_root = RAW / "cube_plus"
    c_imgs = list(c_root.rglob("*.[pP][nN][gG]")) if c_root.exists() else []
    n_root = RAW / "nus8" / "images"
    n_imgs = list(n_root.glob("*.PNG")) if n_root.exists() else []
    return [
        {
            "name": "Gehler-Shi",
            "task": "AWB",
            "domain": "linear camera RGB (half-res, not Bayer)",
            "path": g_root,
            "license": "academic citation; no redistribution",
            "protocol": "3-fold (classic methods evaluated on all 568; no training)",
            "status": f"local {len(g_imgs)}/568",
        },
        {
            "name": "Cube+",
            "task": "AWB",
            "domain": "calibrated linear RGB, SpyderCube GT",
            "path": c_root,
            "license": "research use; FER page",
            "protocol": "3-fold",
            "status": f"local {len(c_imgs)}/1707 (200-image subset)",
        },
        {
            "name": "NUS-8",
            "task": "AWB cross-camera",
            "domain": "8 cameras, GCC-preprocessed 16-bit",
            "path": RAW / "nus8",
            "license": "research use; no redistribution",
            "protocol": "3-fold / LOCO (separate tables)",
            "status": f"local {len(n_imgs)}/1736 (64-image subset)",
        },
        {
            "name": "Real-MFF",
            "task": "AF real pairwise",
            "domain": "710 sets, imageA/imageB/Fusion, 8-bit RGB",
            "path": RAW / "real_mff",
            "license": "MIT repo; research use",
            "protocol": "30-set evenly spaced; Fusion-vs-max(source) FV",
            "status": "local 30/710 sets",
        },
        {
            "name": "HCI 4D",
            "task": "AF refocus",
            "domain": "stripes/backgammon/dots, 81 views each, gt_disp",
            "path": RAW / "hci4d",
            "license": "CC BY-NC-SA 4.0; synthetic, non-commercial",
            "protocol": "3/3 scenes; 4 ROIs each; cubic refocus; sanity only",
            "status": "local 3/3 scenes",
        },
        {
            "name": "Synthetic Bayer",
            "task": "AWB + RTL",
            "domain": "linear RGGB mosaic, known illuminant",
            "path": None,
            "license": "project",
            "protocol": "fixed seeds",
            "status": "generated locally",
        },
        {
            "name": "Synthetic exposure",
            "task": "AE",
            "domain": "linear U16 sequences, digital gain L1",
            "path": None,
            "license": "project",
            "protocol": "fixed seeds",
            "status": "generated locally",
        },
        {
            "name": "Synthetic focus stack",
            "task": "AF",
            "domain": "two-sided Gaussian PSF stack, known focus level",
            "path": None,
            "license": "project",
            "protocol": "fixed seeds",
            "status": "generated locally",
        },
    ]


def _find_gehler_dirs(root: Path):
    imgs = sorted(p for p in root.rglob("*.png") if p.is_file())
    mats = sorted(p for p in root.rglob("*.mat") if p.is_file())
    return imgs, mats


def _gehler_image_groups(root: Path):
    """Classify by basename: 8D5U* = Canon 1D (86), IMG_* = Canon 5D (482)."""
    imgs = sorted((p for p in root.rglob("*.png") if p.is_file()), key=lambda p: p.name)
    one = [p for p in imgs if p.name.upper().startswith("8D5U")]
    five = [p for p in imgs if p.name.upper().startswith("IMG_")]
    unknown = [p for p in imgs if p not in one and p not in five]
    if unknown:
        raise RuntimeError(f"unknown Gehler filename(s), refusing to guess GT rows: {[p.name for p in unknown[:3]]}")
    return one, five


def _gehler_manifest(root: Path):
    """Canonical name -> GT row map (1D rows 0..85, 5D rows 86..567).

    Built from the four ZIP central directories when archives are present, so
    even a partial 5D extraction keeps the correct GT rows. Sorted filename
    order is the GT row order (verified against real_illum_568..mat).
    """
    import json
    import zipfile

    mf = root / "gehler_manifest.json"
    if mf.exists():
        cached = json.loads(mf.read_text(encoding="utf-8"))
        has_5d = any(p.name.upper().startswith("IMG_") for p in root.rglob("*.png")) or any(root.glob("png_canon5d_*.zip"))
        if cached.get("five_d") or not has_5d:
            return cached
    names = []
    zips = sorted(root.glob("png_canon*.zip"))
    for z in zips:
        try:
            with zipfile.ZipFile(z) as zf:
                names.extend(Path(n).name for n in zf.namelist() if n.lower().endswith(".png"))
        except zipfile.BadZipFile:
            continue
    if not names:
        one, five = _gehler_image_groups(root)
        names = [p.name for p in one + five]
    one = sorted({n for n in names if n.upper().startswith("8D5U")})
    five = sorted({n for n in names if n.upper().startswith("IMG_")})
    if len(one) != 86 or len(five) not in (0, 482):
        raise RuntimeError(f"Gehler manifest incomplete: 1D={len(one)} 5D={len(five)}, expected 86/482 (or 86/0 before 5D download)")
    if len(five) == 0:
        manifest = {
            "one_d": one, "five_d": [], "rows": {n: i for i, n in enumerate(one)},
            "black": {"1D": 0}, "white": 4095,
            "note": "1D-only manifest; 5D archives are not extracted yet",
        }
        mf.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return manifest
    rows = {n: i for i, n in enumerate(one)}
    rows.update({n: 86 + i for i, n in enumerate(five)})
    manifest = {
        "one_d": one,
        "five_d": five,
        "rows": rows,
        "black": {"1D": 0, "5D": 129},
        "white": 4095,
        "note": "GT rows follow sorted filename order; 5D already has black 129 subtracted in real_illum_568..mat",
    }
    mf.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def load_gehler(limit: int | None = None, step: int = 1, downsample: int = 2,
                include_5d: bool = True, camera: str | None = None):
    """Return list of {name, rgb, gt, valid, camera, gt_row}; GT is camera-RGB illuminant.

    Canon 1D black=0, Canon 5D black=129; real_illum_568 rows are already
    black-subtracted and gamma=1, so do not re-apply black/gamma to GT.
    """
    root = RAW / "gehler_shi"
    imgs, mats = _find_gehler_dirs(root)
    if not imgs or not mats:
        raise FileNotFoundError(f"Gehler-Shi not extracted under {root}")
    from scipy.io import loadmat

    gt_rgb = None
    ordered = sorted(mats, key=lambda p: (0 if "illum" in p.name.lower() else 1, p.name))
    for m in ordered:
        try:
            d = loadmat(m)
        except Exception:
            continue
        for key in ("real_rgb", "real_illum", "illum"):
            if key in d:
                arr = np.asarray(d[key], dtype=np.float64)
                if arr.ndim == 2 and arr.shape[1] >= 3:
                    gt_rgb = arr[:, :3]
                    break
        if gt_rgb is not None:
            break
    if gt_rgb is None:
        raise RuntimeError("no real_rgb / real_illum matrix found in Gehler-Shi .mat files")
    if gt_rgb.shape[0] != 568:
        raise RuntimeError(f"expected 568 GT rows, got {gt_rgb.shape[0]}")

    manifest = _gehler_manifest(root)
    one, five = _gehler_image_groups(root)
    if not include_5d:
        five = []
    items = [(p, 0.0, "Canon-1D") for p in one] + [(p, 129.0, "Canon-5D") for p in five]
    if camera == "1D":
        items = [x for x in items if x[2] == "Canon-1D"]
    elif camera == "5D":
        items = [x for x in items if x[2] == "Canon-5D"]

    out = []
    for p, black, cam in items[::step]:
        if limit is not None and len(out) >= limit:
            break
        row = manifest["rows"].get(p.name)
        if row is None:
            raise RuntimeError(f"{p.name} is not in the 568-row Gehler manifest")
        cache = root / "cache4" / f"{p.stem}.npy"
        if downsample == 4 and cache.exists():
            raw = np.load(cache)
            rgb = np.clip((raw.astype(np.float64) - black) / max(4095.0 - black, 1.0), 0.0, 1.0)
        else:
            rgb = color.load_png_linear(str(p), black=black, white=4095.0)
            if rgb.ndim == 2:
                rgb = np.repeat(rgb[..., None], 3, axis=2)
            if downsample > 1:
                rgb = rgb[::downsample, ::downsample].copy()
        gt = np.clip(gt_rgb[row], 1e-9, None)
        gt = gt / gt[1]
        valid = np.all(rgb < 0.98, axis=2) & np.all(rgb > 0.002, axis=2)
        out.append({"name": p.stem, "rgb": rgb, "gt": gt, "valid": valid, "camera": cam, "gt_row": row})
    return out


def load_cube_plus(limit: int | None = None, step: int = 1, downsample: int = 4):
    """Cube+ PNG subset: 12-bit counts, black=2048, per-image saturation.

    Image i.PNG pairs with GT line i-1 (zero-based). The SpyderCube region in
    the lower-right is excluded from the valid mask. Do not mix these numbers
    with Gehler/NUS tables.
    """
    root = RAW / "cube_plus"
    imgs = sorted((p for p in root.rglob("*.[pP][nN][gG]") if p.is_file() and p.stem.isdigit()),
                  key=lambda p: int(p.stem))
    gt_file = root / "cube+_gt.txt"
    if not imgs or not gt_file.exists():
        raise FileNotFoundError(f"Cube+ images/GT not found under {root}")
    gt = np.loadtxt(gt_file, dtype=np.float64)
    if gt.ndim != 2 or gt.shape[1] != 3:
        raise RuntimeError(f"unexpected Cube+ GT shape {gt.shape}")
    if len(gt) < len(imgs):
        raise RuntimeError(f"Cube+ GT rows {len(gt)} < images {len(imgs)}")

    out = []
    for p in imgs[::step]:
        if limit is not None and len(out) >= limit:
            break
        idx = int(p.stem) - 1
        if not (0 <= idx < len(gt)):
            raise RuntimeError(f"{p.name} has no Cube+ GT row")
        raw, _bits = color.load_png_u16(str(p))
        sat = float(raw.max()) - 2.0
        rgb = (raw.astype(np.float64) - 2048.0) / max(sat - 2048.0, 1.0)
        rgb = np.clip(rgb, 0.0, 1.0)
        if downsample > 1:
            rgb = rgb[::downsample, ::downsample].copy()
        valid = np.all(rgb < 0.995, axis=2) & np.all(rgb > 0.002, axis=2)
        # SpyderCube white/black faces sit in the lower-right of Cube+ frames.
        h, w = valid.shape
        valid[int(h * 0.60):, int(w * 0.78):] = False
        g = np.clip(gt[idx], 1e-9, None)
        g = g / g[1]
        out.append({"name": p.stem, "rgb": rgb, "gt": g, "valid": valid,
                    "camera": "Cube+", "gt_row": idx})
    return out


def load_nus8(per_camera: int = 8, downsample: int = 4):
    """GCC-preprocessed NUS-8 subset: 8 cameras x per_camera images.

    These images are already dark-subtracted and scaled to 65535 by the GCC
    preprocessing; do not subtract metadata darkness again. Masks mark valid
    pixels. Use per-camera / leave-one-camera-out tables, not Gehler numbers.
    """
    import json

    root = RAW / "nus8"
    meta_file = root / "all_cameras_meta.json"
    if not meta_file.exists():
        raise FileNotFoundError(f"NUS-8 metadata not found: {meta_file}")
    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    groups: dict[str, list] = {}
    for rec in meta:
        groups.setdefault(rec["camera_name"], []).append(rec)
    out = []
    for cam in sorted(groups):
        recs = groups[cam]
        if len(recs) <= per_camera:
            picked = recs
        else:
            idx = np.linspace(0, len(recs) - 1, per_camera).round().astype(int)
            picked = [recs[i] for i in sorted(set(idx.tolist()))]
        for rec in picked:
            name = rec["filename"]
            img = root / "images" / name
            msk = root / "mask" / name
            if not img.exists():
                continue
            rgb = color.load_png_linear(str(img))
            if downsample > 1:
                rgb = rgb[::downsample, ::downsample].copy()
            valid = np.all(rgb < 0.98, axis=2) & np.all(rgb > 0.002, axis=2)
            if msk.exists():
                from PIL import Image
                m = np.asarray(Image.open(msk).convert("L"))
                if m.shape[0] >= rgb.shape[0] * downsample and m.shape[1] >= rgb.shape[1] * downsample:
                    m = m[::downsample, ::downsample][: rgb.shape[0], : rgb.shape[1]]
                    valid &= m > 0
            gt = np.asarray(rec["illuminant"], dtype=np.float64)
            gt = np.clip(gt, 1e-9, None)
            gt = gt / gt[1]
            out.append({"name": name, "rgb": rgb, "gt": gt, "valid": valid,
                        "camera": cam, "gt_row": -1})
    return out
