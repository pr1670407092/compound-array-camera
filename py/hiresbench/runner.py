"""Experiment runner for the array-camera correction/stitching bake-off."""

from __future__ import annotations

import argparse
import csv
import json
import time
from pathlib import Path

import cv2
import numpy as np

from .arraygen import ArrayConfig, add_point_targets, load_canvas, make_array
from .blend import stitch_cosine, stitch_multiband
from .calibrate import calibrate_lane
from .metrics import peak_preservation, psnr, seam_error_step, ssim
from .photometric import apply_gain_offset, apply_poly, apply_tile_strip, estimate_gain_offset, estimate_poly, estimate_tiles
from .register import estimate_affine_pair, estimate_orb_pair, estimate_translation_pair
from .stitch import correct_lane, rectify_lane, stitch_hard, stitch_mesh_hard, stitch_mesh_poly_hard, stitch_voronoi, stitch_weighted

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "py" / "data" / "hiresbench"
GEHLER = ROOT / "datasets" / "raw" / "gehler_shi" / "png"


def _scene_paths(n: int = 4):
    files = sorted(GEHLER.rglob("*.png"))
    if not files:
        raise FileNotFoundError(f"no Gehler PNGs under {GEHLER}")
    step = max(len(files) // n, 1)
    return files[::step][:n]


def _metrics(out, gt, valid, positions, cfg):
    m = valid.copy()
    m[:4, :] = False
    m[-4:, :] = False
    m[:, :4] = False
    m[:, -4:] = False
    seam = float(seam_error_step(out, gt, cfg.seam_x(), cfg.seam_y()))
    return {
        "psnr": float(psnr(out, gt, m)),
        "ssim": float(ssim(out, gt, m)),
        "seam_step": seam,
        "seam_pct": 100.0 * seam / max(float(np.mean(gt[m])), 1.0),
        "peak": float(peak_preservation(out, gt, positions)),
    }


def run_basic(n_scenes: int = 4, lane: int = 192, overlap: int = 32, seeds: int = 2, outdir: Path = OUT, distort: bool = False):
    outdir.mkdir(parents=True, exist_ok=True)
    rows = []
    for path in _scene_paths(n_scenes):
        for seed in range(seeds):
            cfg = ArrayConfig(grid_x=2, grid_y=2, lane_w=lane, lane_h=lane, overlap=overlap, seed=seed + 1)
            canvas = load_canvas(path, cfg, black=0.0, white=4095.0)
            rng = np.random.default_rng(1000 + seed)
            canvas, positions = add_point_targets(canvas, rng, cfg, n=10, peak=700.0)
            arr = make_array(canvas, cfg, rng, distort=distort, sensor=True, photometric=True)
            lanes = [x["img"] for x in arr["lanes"]]
            Ms = [x["M"] for x in arr["lanes"]]
            corrected = [correct_lane(x["img"], x) for x in arr["lanes"]]

            variants = {
                "raw+feather": (lanes, cv2.INTER_LINEAR, stitch_weighted, dict(feather=overlap // 2)),
                "corr+feather": (corrected, cv2.INTER_LINEAR, stitch_weighted, dict(feather=overlap // 2)),
                "corr+cosine": (corrected, cv2.INTER_LINEAR, stitch_cosine, dict(feather=overlap // 2)),
                "corr+hard": (corrected, cv2.INTER_LINEAR, stitch_hard, dict()),
                "corr+voronoi": (corrected, cv2.INTER_LINEAR, stitch_voronoi, dict()),
                "corr+voronoi+bicubic": (corrected, cv2.INTER_CUBIC, stitch_voronoi, dict()),
                "corr+hard+bicubic": (corrected, cv2.INTER_CUBIC, stitch_hard, dict()),
                "corr+hard+lanczos": (corrected, cv2.INTER_LANCZOS4, stitch_hard, dict()),
                "corr+multiband": (corrected, cv2.INTER_LINEAR, stitch_multiband, dict(feather=overlap // 2, levels=3)),
                "corr+bilinear": (corrected, cv2.INTER_LINEAR, stitch_weighted, dict(feather=overlap // 2)),
                "corr+bicubic": (corrected, cv2.INTER_CUBIC, stitch_weighted, dict(feather=overlap // 2)),
                "corr+lanczos": (corrected, cv2.INTER_LANCZOS4, stitch_weighted, dict(feather=overlap // 2)),
            }
            for name, (imgs, interp, fn, kw) in variants.items():
                if fn in (stitch_weighted, stitch_hard, stitch_voronoi):
                    out, valid = fn(imgs, Ms, cfg, interp=interp, **kw)
                else:
                    out, valid = fn(imgs, Ms, cfg, **kw)
                row = {"scene": path.stem, "seed": seed, "method": name}
                row.update(_metrics(out, canvas, valid, positions, cfg))
                rows.append(row)
    csv_path = outdir / "basic_rows.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        wr = csv.DictWriter(f, fieldnames=list(rows[0]))
        wr.writeheader()
        wr.writerows(rows)
    summary = {}
    for name in sorted({r["method"] for r in rows}):
        sub = [r for r in rows if r["method"] == name]
        summary[name] = {
            "n": len(sub),
            "psnr_median": float(np.median([r["psnr"] for r in sub])),
            "ssim_median": float(np.median([r["ssim"] for r in sub])),
            "seam_median": float(np.median([r["seam_step"] for r in sub])),
            "peak_median": float(np.median([r["peak"] for r in sub])),
            "peak_worst": float(np.min([r["peak"] for r in sub])),
        }
    (outdir / "basic_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return rows, summary


def _H(M):
    return np.vstack([np.asarray(M, dtype=np.float64), [0.0, 0.0, 1.0]])


def _pair_gt(Ma, Mb, cfg, axis):
    H = np.linalg.inv(_H(Ma)) @ _H(Mb)
    T = np.eye(3)
    if axis == "x":
        T[0, 2] = -(cfg.lane_w - cfg.overlap)
    else:
        T[1, 2] = -(cfg.lane_h - cfg.overlap)
    return (T @ H)[:2, :]


def _map_error(M_est, M_gt, shape):
    h, w = shape
    yy, xx = np.mgrid[0:h:8, 0:w:8].astype(np.float64)
    pts = np.stack([xx.ravel(), yy.ravel(), np.ones(xx.size)], axis=1)
    pe = pts @ np.asarray(M_est, dtype=np.float64).T
    pg = pts @ np.asarray(M_gt, dtype=np.float64).T
    d = np.linalg.norm(pe - pg, axis=1)
    return float(np.sqrt(np.mean(d * d))), float(np.max(d))


def run_registration(n_scenes: int = 4, lane: int = 192, overlap: int = 32, seeds: int = 2, outdir: Path = OUT):
    outdir.mkdir(parents=True, exist_ok=True)
    rows = []
    for path in _scene_paths(n_scenes):
        for seed in range(seeds):
            cfg = ArrayConfig(grid_x=2, grid_y=2, lane_w=lane, lane_h=lane, overlap=overlap, seed=seed + 1)
            canvas = load_canvas(path, cfg, black=0.0, white=4095.0)
            rng = np.random.default_rng(2000 + seed)
            arr = make_array(canvas, cfg, rng, distort=False, sensor=True, photometric=False)
            lanes = [correct_lane(x["img"], x) for x in arr["lanes"]]
            for ia, ib, axis in [(0, 1, "x"), (2, 3, "x"), (0, 2, "y"), (1, 3, "y")]:
                Mgt = _pair_gt(arr["lanes"][ia]["M"], arr["lanes"][ib]["M"], cfg, axis)
                methods = {}
                t0 = time.perf_counter()
                methods["phase"] = estimate_translation_pair(lanes[ia], lanes[ib], overlap, axis)[0]
                t1 = time.perf_counter()
                try:
                    methods["ecc"] = estimate_affine_pair(lanes[ia], lanes[ib], overlap, axis)[0]
                except cv2.error:
                    methods["ecc"] = None
                t2 = time.perf_counter()
                orb_M, orb_ratio = estimate_orb_pair(lanes[ia], lanes[ib], overlap, axis)
                t3 = time.perf_counter()
                if orb_M is not None:
                    methods["orb"] = orb_M
                for name, M in methods.items():
                    shape = (cfg.lane_h, overlap) if axis == "x" else (overlap, cfg.lane_w)
                    if M is None:
                        rows.append({"scene": path.stem, "seed": seed, "pair": f"{ia}-{ib}", "axis": axis,
                                     "method": name, "rms": float("nan"), "max": float("nan"),
                                     "ok": 0, "ms": 1000.0 * {"phase": t1 - t0, "ecc": t2 - t1, "orb": t3 - t2}[name]})
                        continue
                    rms, mx = _map_error(M, Mgt, shape)
                    rows.append({"scene": path.stem, "seed": seed, "pair": f"{ia}-{ib}", "axis": axis,
                                 "method": name, "rms": rms, "max": mx, "ok": 1,
                                 "ms": 1000.0 * {"phase": t1 - t0, "ecc": t2 - t1, "orb": t3 - t2}[name],
                                 "orb_inliers": orb_ratio if name == "orb" else float("nan")})
    csv_path = outdir / "registration_rows.csv"
    fields = ["scene", "seed", "pair", "axis", "method", "rms", "max", "ok", "ms", "orb_inliers"]
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        wr = csv.DictWriter(f, fieldnames=fields)
        wr.writeheader()
        wr.writerows(rows)
    summary = {}
    for name in sorted({r["method"] for r in rows}):
        sub = [r for r in rows if r["method"] == name]
        ok = [r for r in sub if r["ok"]]
        summary[name] = {
            "n": len(sub),
            "success": len(ok) / len(sub),
            "rms_median": float(np.median([r["rms"] for r in ok])) if ok else float("nan"),
            "rms_p95": float(np.percentile([r["rms"] for r in ok], 95)) if ok else float("nan"),
            "max_worst": float(np.max([r["max"] for r in ok])) if ok else float("nan"),
            "ms_median": float(np.median([r["ms"] for r in sub])),
        }
    (outdir / "registration_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return rows, summary


def run_photometric(n_scenes: int = 4, lane: int = 384, lane_h: int = 256, overlap: int = 64, outdir: Path = OUT):
    outdir.mkdir(parents=True, exist_ok=True)
    rows = []
    for path in _scene_paths(n_scenes):
        cfg = ArrayConfig(grid_x=2, grid_y=1, lane_w=lane, lane_h=lane_h, overlap=overlap, seed=7)
        canvas = load_canvas(path, cfg, black=0.0, white=4095.0)
        rng = np.random.default_rng(3000)
        canvas, positions = add_point_targets(canvas, rng, cfg, n=8, peak=700.0)
        arr = make_array(canvas, cfg, rng, distort=False, sensor=True, photometric=True, shading=False)
        base = [correct_lane(x["img"], x, photo=False) for x in arr["lanes"]]
        Ms = [x["M"] for x in arr["lanes"]]

        variants = {}
        variants["none"] = base
        known = []
        for img, p in zip(base, arr["lanes"]):
            z = apply_gain_offset(img, 1.0 / p["photo_map"], 0.0)
            z = apply_gain_offset(z, 1.0 / max(p["gain"], 1e-6), -p["offset"] / max(p["gain"], 1e-6))
            known.append(z)
        variants["known"] = known
        g, o = estimate_gain_offset(base[0][:, -overlap:], base[1][:, :overlap])
        glob = [base[0], apply_gain_offset(base[1], g, o)]
        variants["global"] = glob
        gt, ot = estimate_tiles(base[0][:, -overlap:], base[1][:, :overlap], tiles=8)
        tile = [base[0], base[1].copy()]
        tile[1][:, :overlap] = apply_tile_strip(base[1][:, :overlap], gt, ot)
        variants["tiles"] = tile
        for degree in (2, 3):
            coef, off = estimate_poly(base[0][:, -overlap:], base[1][:, :overlap], degree=degree)
            variants[f"poly{degree}"] = [base[0], apply_poly(base[1], coef, off, degree=degree)]

        for name, imgs in variants.items():
            out, valid = stitch_weighted(imgs, Ms, cfg, interp=cv2.INTER_LINEAR, feather=overlap // 2)
            row = {"scene": path.stem, "method": name}
            row.update(_metrics(out, canvas, valid, positions, cfg))
            rows.append(row)
    csv_path = outdir / "photometric_rows.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        wr = csv.DictWriter(f, fieldnames=list(rows[0]))
        wr.writeheader()
        wr.writerows(rows)
    summary = {}
    for name in sorted({r["method"] for r in rows}):
        sub = [r for r in rows if r["method"] == name]
        summary[name] = {
            "n": len(sub),
            "psnr_median": float(np.median([r["psnr"] for r in sub])),
            "seam_median": float(np.median([r["seam_step"] for r in sub])),
            "peak_median": float(np.median([r["peak"] for r in sub])),
        }
    (outdir / "photometric_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return rows, summary


def run_misalign(n_scenes: int = 3, lane: int = 256, overlap: int = 48, outdir: Path = OUT):
    """Sweep residual registration error to expose feather/peak tradeoffs."""
    outdir.mkdir(parents=True, exist_ok=True)
    rows = []
    shifts = [0.0, 0.25, 0.5, 1.0, 2.0]
    for path in _scene_paths(n_scenes):
        cfg = ArrayConfig(grid_x=2, grid_y=2, lane_w=lane, lane_h=lane, overlap=overlap, seed=11)
        canvas = load_canvas(path, cfg, black=0.0, white=4095.0)
        rng = np.random.default_rng(4000)
        canvas, positions = add_point_targets(canvas, rng, cfg, n=12, peak=700.0)
        arr = make_array(canvas, cfg, rng, distort=False, sensor=True, photometric=True, shading=False)
        corrected = [correct_lane(x["img"], x) for x in arr["lanes"]]
        Ms = [x["M"] for x in arr["lanes"]]
        for s in shifts:
            if s == 0:
                imgs = corrected
            else:
                imgs = [corrected[0]]
                for img in corrected[1:]:
                    M = np.array([[1.0, 0.0, s], [0.0, 1.0, s]], dtype=np.float64)
                    imgs.append(cv2.warpAffine(img, M, (cfg.lane_w, cfg.lane_h),
                                               flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE))
            variants = {
                "hard": stitch_hard(imgs, Ms, cfg, interp=cv2.INTER_LINEAR),
                "hard+bicubic": stitch_hard(imgs, Ms, cfg, interp=cv2.INTER_CUBIC),
                "voronoi": stitch_voronoi(imgs, Ms, cfg, interp=cv2.INTER_LINEAR),
                "voronoi+bicubic": stitch_voronoi(imgs, Ms, cfg, interp=cv2.INTER_CUBIC),
                "feather": stitch_weighted(imgs, Ms, cfg, interp=cv2.INTER_LINEAR, feather=overlap // 2),
                "feather+bicubic": stitch_weighted(imgs, Ms, cfg, interp=cv2.INTER_CUBIC, feather=overlap // 2),
                "cosine": stitch_cosine(imgs, Ms, cfg, feather=overlap // 2),
                "multiband": stitch_multiband(imgs, Ms, cfg, feather=overlap // 2, levels=3),
            }
            for name, (out, valid) in variants.items():
                row = {"scene": path.stem, "shift": s, "method": name}
                row.update(_metrics(out, canvas, valid, positions, cfg))
                rows.append(row)
    csv_path = outdir / "misalign_rows.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        wr = csv.DictWriter(f, fieldnames=list(rows[0]))
        wr.writeheader()
        wr.writerows(rows)
    summary = {}
    for name in sorted({r["method"] for r in rows}):
        for s in shifts:
            sub = [r for r in rows if r["method"] == name and r["shift"] == s]
            summary[f"{name}@{s}"] = {
                "psnr": float(np.median([r["psnr"] for r in sub])),
                "seam": float(np.median([r["seam_step"] for r in sub])),
                "peak": float(np.median([r["peak"] for r in sub])),
                "peak_worst": float(np.min([r["peak"] for r in sub])),
            }
    (outdir / "misalign_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return rows, summary


def run_double(n_scenes: int = 3, lane: int = 256, overlap: int = 48, outdir: Path = OUT):
    """Quantify the cost of two warps vs one combined warp."""
    outdir.mkdir(parents=True, exist_ok=True)
    rows = []
    for path in _scene_paths(n_scenes):
        cfg = ArrayConfig(grid_x=2, grid_y=2, lane_w=lane, lane_h=lane, overlap=overlap, seed=5)
        canvas = load_canvas(path, cfg, black=0.0, white=4095.0)
        rng = np.random.default_rng(5000)
        canvas, positions = add_point_targets(canvas, rng, cfg, n=10, peak=700.0)
        arr = make_array(canvas, cfg, rng, distort=False, sensor=True, photometric=True)
        corrected = [correct_lane(x["img"], x) for x in arr["lanes"]]
        Ms = [x["M"] for x in arr["lanes"]]
        for interp, tag in [(cv2.INTER_LINEAR, "bilinear"), (cv2.INTER_CUBIC, "bicubic")]:
            direct, valid = stitch_weighted(corrected, Ms, cfg, interp=interp, feather=overlap // 2)
            row = {"scene": path.stem, "method": f"single+{tag}"}
            row.update(_metrics(direct, canvas, valid, positions, cfg))
            rows.append(row)
            pre = [
                cv2.warpAffine(img, np.array([[1.0, 0.0, 0.5], [0.0, 1.0, 0.5]]),
                               (cfg.lane_w, cfg.lane_h), flags=interp, borderMode=cv2.BORDER_REPLICATE)
                for img in corrected
            ]
            double, valid = stitch_weighted(pre, Ms, cfg, interp=interp, feather=overlap // 2)
            row = {"scene": path.stem, "method": f"double+{tag}"}
            row.update(_metrics(double, canvas, valid, positions, cfg))
            rows.append(row)
    csv_path = outdir / "double_rows.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        wr = csv.DictWriter(f, fieldnames=list(rows[0]))
        wr.writeheader()
        wr.writerows(rows)
    summary = {}
    for name in sorted({r["method"] for r in rows}):
        sub = [r for r in rows if r["method"] == name]
        summary[name] = {
            "n": len(sub),
            "psnr": float(np.median([r["psnr"] for r in sub])),
            "seam": float(np.median([r["seam_step"] for r in sub])),
            "peak": float(np.median([r["peak"] for r in sub])),
            "peak_worst": float(np.min([r["peak"] for r in sub])),
        }
    (outdir / "double_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return rows, summary


def _pair_h(M_pair, cfg, axis):
    H = np.eye(3)
    H[:2, :] = M_pair
    if axis == "x":
        H[0, 2] += cfg.lane_w - cfg.overlap
    else:
        H[1, 2] += cfg.lane_h - cfg.overlap
    return H


def run_end2end(n_scenes: int = 4, lane: int = 256, overlap: int = 64, outdir: Path = OUT):
    """Oracle calibration vs estimated registration/photometric, end-to-end."""
    outdir.mkdir(parents=True, exist_ok=True)
    rows = []
    for path in _scene_paths(n_scenes):
        cfg = ArrayConfig(grid_x=2, grid_y=2, lane_w=lane, lane_h=lane, overlap=overlap, seed=13)
        canvas = load_canvas(path, cfg, black=0.0, white=4095.0)
        rng = np.random.default_rng(6000)
        canvas, positions = add_point_targets(canvas, rng, cfg, n=10, peak=700.0)
        arr = make_array(canvas, cfg, rng, distort=False, sensor=True, photometric=True)
        base = [correct_lane(x["img"], x, photo=False) for x in arr["lanes"]]
        true_M = [x["M"] for x in arr["lanes"]]

        # Oracle: true geometry + true photometric.
        oracle = []
        for img, p in zip(base, arr["lanes"]):
            z = apply_gain_offset(img, 1.0 / max(p["gain"], 1e-6), -p["offset"] / max(p["gain"], 1e-6))
            oracle.append(z)
        out_o, valid_o = stitch_hard(oracle, true_M, cfg, interp=cv2.INTER_CUBIC)
        row = {"scene": path.stem, "method": "oracle+hard+bicubic"}
        row.update(_metrics(out_o, canvas, valid_o, positions, cfg))
        rows.append(row)

        # Estimated: phase registration relative to lane 0 + overlap g/o.
        M0 = true_M[0]
        H01 = _pair_h(estimate_translation_pair(base[0], base[1], overlap, "x")[0], cfg, "x")
        H02 = _pair_h(estimate_translation_pair(base[0], base[2], overlap, "y")[0], cfg, "y")
        H13 = _pair_h(estimate_translation_pair(base[1], base[3], overlap, "y")[0], cfg, "y")
        M1 = (_H(M0) @ H01)[:2, :]
        M2 = (_H(M0) @ H02)[:2, :]
        M3 = (_H(M1) @ H13)[:2, :]
        g1, o1 = estimate_gain_offset(base[0][:, -overlap:], base[1][:, :overlap])
        g2, o2 = estimate_gain_offset(base[0][-overlap:, :], base[2][:overlap, :])
        g3, o3 = estimate_gain_offset(base[1][-overlap:, :], base[3][:overlap, :])
        est = [
            base[0],
            apply_gain_offset(base[1], g1, o1),
            apply_gain_offset(base[2], g2, o2),
            apply_gain_offset(apply_gain_offset(base[3], g3, o3), g1, o1),
        ]
        out_e, valid_e = stitch_hard(est, [M0, M1, M2, M3], cfg, interp=cv2.INTER_CUBIC)
        row = {"scene": path.stem, "method": "estimated+hard+bicubic"}
        row.update(_metrics(out_e, canvas, valid_e, positions, cfg))
        rows.append(row)

    csv_path = outdir / "end2end_rows.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        wr = csv.DictWriter(f, fieldnames=list(rows[0]))
        wr.writeheader()
        wr.writerows(rows)
    summary = {}
    for name in sorted({r["method"] for r in rows}):
        sub = [r for r in rows if r["method"] == name]
        summary[name] = {
            "n": len(sub),
            "psnr": float(np.median([r["psnr"] for r in sub])),
            "seam": float(np.median([r["seam_step"] for r in sub])),
            "peak": float(np.median([r["peak"] for r in sub])),
            "peak_worst": float(np.min([r["peak"] for r in sub])),
        }
    (outdir / "end2end_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return rows, summary


def run_mesh(n_scenes: int = 3, lane: int = 256, overlap: int = 48, outdir: Path = OUT):
    """Compare a single affine warp with a one-remap inverse-distortion mesh."""
    outdir.mkdir(parents=True, exist_ok=True)
    rows = []
    for path in _scene_paths(n_scenes):
        cfg = ArrayConfig(grid_x=2, grid_y=2, lane_w=lane, lane_h=lane, overlap=overlap, seed=17)
        canvas = load_canvas(path, cfg, black=0.0, white=4095.0)
        rng = np.random.default_rng(7000)
        canvas, positions = add_point_targets(canvas, rng, cfg, n=10, peak=700.0)
        arr = make_array(canvas, cfg, rng, distort=True, sensor=True, photometric=True)
        corrected = [correct_lane(x["img"], x) for x in arr["lanes"]]
        Ms = [x["M"] for x in arr["lanes"]]
        for name, fn, args in [
            ("affine+hard+bicubic", stitch_hard, (corrected, Ms, cfg)),
            ("mesh+hard+bicubic", stitch_mesh_hard, (corrected, arr["lanes"], cfg)),
        ]:
            if fn is stitch_mesh_hard:
                out, valid = fn(*args, interp=cv2.INTER_CUBIC)
            else:
                out, valid = fn(*args, interp=cv2.INTER_CUBIC)
            row = {"scene": path.stem, "method": name}
            row.update(_metrics(out, canvas, valid, positions, cfg))
            rows.append(row)
    csv_path = outdir / "mesh_rows.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        wr = csv.DictWriter(f, fieldnames=list(rows[0]))
        wr.writeheader()
        wr.writerows(rows)
    summary = {}
    for name in sorted({r["method"] for r in rows}):
        sub = [r for r in rows if r["method"] == name]
        summary[name] = {
            "n": len(sub),
            "psnr": float(np.median([r["psnr"] for r in sub])),
            "seam": float(np.median([r["seam_step"] for r in sub])),
            "peak": float(np.median([r["peak"] for r in sub])),
            "peak_worst": float(np.min([r["peak"] for r in sub])),
        }
    (outdir / "mesh_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return rows, summary


def _estimate_pair_h(a, b, cfg, axis):
    # Phase is robust for the rigid-array translation model; ECC is only used
    # when it agrees with phase to within 0.5 px (its local minima can bias).
    M_ph = estimate_translation_pair(a, b, cfg.overlap, axis)[0]
    try:
        M_ecc, cc = estimate_affine_pair(a, b, cfg.overlap, axis)
        if cc > 0.80 and np.linalg.norm(M_ecc[:2, 2] - M_ph[:2, 2]) < 0.5:
            return _pair_h(M_ecc, cfg, axis)
    except cv2.error:
        pass
    return _pair_h(M_ph, cfg, axis)


def run_nonoracle(n_scenes: int = 4, lane: int = 256, overlap: int = 64, outdir: Path = OUT):
    """Phase+ECC registration, checkerboard-calibrated mesh, estimated photometric."""
    outdir.mkdir(parents=True, exist_ok=True)
    rows = []
    for path in _scene_paths(n_scenes):
        cfg = ArrayConfig(grid_x=2, grid_y=2, lane_w=lane, lane_h=lane, overlap=overlap, seed=19)
        canvas = load_canvas(path, cfg, black=0.0, white=4095.0)
        rng = np.random.default_rng(8000)
        canvas, positions = add_point_targets(canvas, rng, cfg, n=10, peak=700.0)
        arr = make_array(canvas, cfg, rng, distort=True, sensor=True, photometric=True)
        base = [correct_lane(x["img"], x, photo=False) for x in arr["lanes"]]
        # Checkerboard calibration first; estimator only sees target/corners.
        calibs = [calibrate_lane(p["k1"], p["k2"], cfg, degree=3) for p in arr["lanes"]]
        rect = [rectify_lane(base[i], calibs[i]) for i in range(4)]
        # Reference frame is lane 0; only relative registration is estimated.
        M0 = arr["lanes"][0]["M"]
        H01 = _estimate_pair_h(rect[0], rect[1], cfg, "x")
        H02 = _estimate_pair_h(rect[0], rect[2], cfg, "y")
        H13 = _estimate_pair_h(rect[1], rect[3], cfg, "y")
        M1 = (_H(M0) @ H01)[:2, :]
        M2 = (_H(M0) @ H02)[:2, :]
        M3 = (_H(M1) @ H13)[:2, :]
        Ms = [M0, M1, M2, M3]
        g1, o1 = estimate_gain_offset(rect[0][:, -overlap:], rect[1][:, :overlap])
        g2, o2 = estimate_gain_offset(rect[0][-overlap:, :], rect[2][:overlap, :])
        g3, o3 = estimate_gain_offset(rect[1][-overlap:, :], rect[3][:overlap, :])
        est = [
            base[0],
            apply_gain_offset(base[1], g1, o1),
            apply_gain_offset(base[2], g2, o2),
            apply_gain_offset(apply_gain_offset(base[3], g3, o3), g1, o1),
        ]
        # Checkerboard calibration: estimator only sees (ideal pattern, observed corners).
        for name, out, valid in [
            ("phase+ECC affine", *stitch_hard(est, Ms, cfg, interp=cv2.INTER_CUBIC)),
            ("phase+ECC+mesh", *stitch_mesh_poly_hard(est, Ms, calibs, cfg, interp=cv2.INTER_CUBIC)),
        ]:
            row = {"scene": path.stem, "method": name}
            row.update(_metrics(out, canvas, valid, positions, cfg))
            rows.append(row)
    csv_path = outdir / "nonoracle_rows.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        wr = csv.DictWriter(f, fieldnames=list(rows[0]))
        wr.writeheader()
        wr.writerows(rows)
    summary = {}
    for name in sorted({r["method"] for r in rows}):
        sub = [r for r in rows if r["method"] == name]
        summary[name] = {
            "n": len(sub),
            "psnr": float(np.median([r["psnr"] for r in sub])),
            "seam": float(np.median([r["seam_step"] for r in sub])),
            "peak": float(np.median([r["peak"] for r in sub])),
            "peak_worst": float(np.min([r["peak"] for r in sub])),
        }
    (outdir / "nonoracle_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return rows, summary


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["basic", "registration", "photometric", "misalign", "double", "end2end", "mesh", "nonoracle"])
    ap.add_argument("--scenes", type=int, default=4)
    ap.add_argument("--lane", type=int, default=192)
    ap.add_argument("--overlap", type=int, default=32)
    ap.add_argument("--seeds", type=int, default=2)
    ap.add_argument("--distort", action="store_true")
    args = ap.parse_args(argv)
    if args.cmd == "basic":
        _, summ = run_basic(args.scenes, args.lane, args.overlap, args.seeds, distort=args.distort)
    elif args.cmd == "registration":
        _, summ = run_registration(args.scenes, args.lane, args.overlap, args.seeds)
    elif args.cmd == "photometric":
        _, summ = run_photometric(args.scenes, args.lane, max(args.lane // 2, args.overlap * 2), args.overlap)
    elif args.cmd == "double":
        _, summ = run_double(args.scenes, args.lane, args.overlap)
    elif args.cmd == "end2end":
        _, summ = run_end2end(args.scenes, args.lane, args.overlap)
    elif args.cmd == "mesh":
        _, summ = run_mesh(args.scenes, args.lane, args.overlap)
    elif args.cmd == "nonoracle":
        _, summ = run_nonoracle(args.scenes, args.lane, args.overlap)
    else:
        _, summ = run_misalign(args.scenes, args.lane, args.overlap)
    print(json.dumps(summ, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
