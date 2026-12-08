"""Real AF data: HCI 4D refocus stacks and Real-MFF pairwise sharpness."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import map_coordinates

from . import af, color

RAW = Path(__file__).resolve().parents[2] / "datasets" / "raw"
HCI = RAW / "hci4d"
REAL_MFF = RAW / "real_mff" / "extract" / "RealMFF"


def read_pfm(path: str | Path):
    with open(path, "rb") as f:
        magic = f.readline().strip()
        if magic not in (b"PF", b"Pf"):
            raise ValueError(f"{path} is not a PFM file")
        w, h = map(int, f.readline().split())
        scale = float(f.readline())
        data = f.read()
    dtype = np.dtype("<f4" if scale < 0 else ">f4")
    arr = np.frombuffer(data, dtype=dtype)
    if arr.size != w * h:
        raise ValueError(f"PFM size mismatch: {arr.size} != {w*h}")
    return arr.reshape(h, w)[::-1].copy()


def hci_scene_dir(name: str = "stripes") -> Path:
    for p in (HCI / name / name, HCI / name):
        if (p / "input_Cam000.png").exists():
            return p
    raise FileNotFoundError(f"HCI scene {name} not found under {HCI}")


def load_hci_views(name: str = "stripes", downsample: int = 2):
    """Return (9x9 row-major luma views, low-res disparity map) at /downsample."""
    root = hci_scene_dir(name)
    files = sorted(root.glob("input_Cam*.png"))
    if len(files) != 81:
        raise RuntimeError(f"expected 81 HCI views, got {len(files)}")
    views = []
    for p in files:
        arr = np.asarray(Image.open(p).convert("RGB"))
        arr = arr[::downsample, ::downsample].astype(np.float64)
        views.append(0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2])
    disp = read_pfm(root / "gt_disp_lowres.pfm")[::downsample, ::downsample]
    return views, disp


def hci_refocus(views, disparity: float, downsample: int = 2, order: int = 3):
    """Shift-and-sum refocus at disparity (HCI Cam000..080 row-major).

    Cubic interpolation is needed: HCI disparities are sub-pixel, and linear
    interpolation smooths enough to pull the Tenengrad peak toward zero.
    """
    h, w = views[0].shape
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    acc = np.zeros((h, w), dtype=np.float64)
    for i, v in enumerate(views):
        u, vv = i % 9, i // 9
        sy = yy - (vv - 4) * (disparity / downsample)
        sx = xx - (u - 4) * (disparity / downsample)
        acc += map_coordinates(v, [sy, sx], order=order, mode="nearest")
    return acc / len(views)


def hci_rois(disp, size: int = 64, max_std: float = 0.4, n: int = 6, min_med: float | None = None):
    """Pick low-dispersion, textured 64x64 windows.

    ``stripes`` alternates two disparities at 1-2 px, so no window is
    constant; for that scene min_med=0.3 selects a foreground-dominated
    window. Other HCI scenes use min_med=None and rely on low dispersion.
    """
    h, w = disp.shape
    gx, gy = np.gradient(disp)
    grad = np.hypot(gx, gy)
    cand = []
    for y in range(0, h - size + 1, size // 2):
        for x in range(0, w - size + 1, size // 2):
            b = disp[y : y + size, x : x + size]
            sd = float(b.std())
            med = float(np.median(b))
            if sd <= max_std and (min_med is None or med > min_med):
                cand.append((sd, -float(grad[y : y + size, x : x + size].mean()), x, y, med))
    # Prefer textured low-dispersion windows, not the flattest window.
    cand.sort(key=lambda c: c[0] - (-c[1]))
    return cand[:n]


def eval_hci(name: str = "stripes", downsample: int = 2, planes: int = 9, span: float = 0.2):
    views, disp = load_hci_views(name, downsample)
    min_med = 0.3 if name == "stripes" else None
    rois = hci_rois(disp, size=64, max_std=0.4, n=4, min_med=min_med)
    lo, hi = float(np.nanmin(disp)), float(np.nanmax(disp))
    rows = []
    for sd, negtex, x, y, gt in rois:
        disps = np.linspace(max(lo, gt - span), min(hi, gt + span), planes)
        stack = np.stack([hci_refocus(views, d, downsample) for d in disps])
        gt_idx = int(np.argmin(np.abs(disps - gt)))
        for op in af.OPERATORS:
            vals = af.curve(stack, op, roi=(x, y, 64, 64))
            cm = af.curve_metrics(vals, gt_idx)
            cm.update({"scene": name, "roi_x": x, "roi_y": y, "roi_std": sd,
                       "gt_disp": gt, "gt_idx": gt_idx, "operator": op,
                       "planes": planes, "span": span})
            rows.append(cm)
    return rows


def real_mff_sets(n_sets: int = 30):
    a = sorted((REAL_MFF / "imageA").glob("*_A.png"), key=lambda p: int(p.stem.split("_")[0]))
    b = sorted((REAL_MFF / "imageB").glob("*_B.png"), key=lambda p: int(p.stem.split("_")[0]))
    f = sorted((REAL_MFF / "Fusion").glob("*_F.png"), key=lambda p: int(p.stem.split("_")[0]))
    if not (len(a) == len(b) == len(f) == 710):
        raise RuntimeError(f"Real-MFF counts A/B/F = {len(a)}/{len(b)}/{len(f)}, expected 710")
    idx = np.linspace(0, 709, min(n_sets, 710)).round().astype(int)
    return [(a[i], b[i], f[i]) for i in sorted(set(idx.tolist()))]


def _fv(img, op):
    return af.OPERATORS[op](img)


def eval_real_mff(n_sets: int = 30, block: int = 32):
    rows = []
    for pa, pb, pf in real_mff_sets(n_sets):
        ia = np.asarray(Image.open(pa).convert("RGB"))
        ib = np.asarray(Image.open(pb).convert("RGB"))
        iff = np.asarray(Image.open(pf).convert("RGB"))
        n = int(pa.stem.split("_")[0])
        for op in af.OPERATORS:
            fa, fb, ff = _fv(ia, op), _fv(ib, op), _fv(iff, op)
            h, w = ia.shape[:2]
            good = 0
            total = 0
            margins = []
            for y in range(0, h - block + 1, block):
                for x in range(0, w - block + 1, block):
                    va = _fv(ia[y : y + block, x : x + block], op)
                    vb = _fv(ib[y : y + block, x : x + block], op)
                    vf = _fv(iff[y : y + block, x : x + block], op)
                    m = max(va, vb)
                    if m <= 0:
                        continue
                    total += 1
                    margins.append((vf - m) / m)
                    good += int(vf >= m)
            rows.append({
                "set": n, "operator": op,
                "fv_a": fa, "fv_b": fb, "fv_fusion": ff,
                "fusion_beats_both": int(ff >= max(fa, fb)),
                "global_margin": float((ff - max(fa, fb)) / max(max(fa, fb), 1e-9)),
                "block_win_rate": float(good / total) if total else float("nan"),
                "block_margin_mean": float(np.mean(margins)) if margins else float("nan"),
                "blocks": total,
            })
    return rows
