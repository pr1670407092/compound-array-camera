import csv
from pathlib import Path

import numpy as np

from .config import Config
from .correct import correct_lane, feather_blend, photometric_correct
from .fixed import shift_img
from .inject import (
    add_dead_pixels,
    add_noise,
    apply_gain_map,
    column_fpn,
    photometric,
    split_lanes,
    vignette_map,
)
from .io_utils import crc32, ensure_dir, save_bin, save_coe, save_json, save_params, save_png, sha256_file
from .metrics import (
    column_sigma,
    corner_ratio,
    dead_hit_rate,
    dead_pixel_error,
    max_abs,
    peak_preservation,
    psnr,
    seam_error_step,
    seam_step,
)
from .scenes import add_targets, default_targets, make_scene

CASES = ["C01", "C02", "C03", "C04", "C05", "C06", "C07", "C08", "C09", "C10"]
_CASE_SEED = {name: i + 1 for i, name in enumerate(CASES)}


def _params(cfg: Config, dead=None, bias=None, gain=None, vmap=None):
    w = cfg.lane_width
    return {
        "dead": dead,
        "bias": np.zeros(w) if bias is None else bias,
        "gain": np.ones(w) if gain is None else gain,
        "vmap": np.ones((cfg.height, w)) if vmap is None else vmap,
    }


def _scene(cfg: Config, kind: str, rng):
    base = make_scene(cfg, kind, rng)
    return np.clip(np.rint(base), 0, 65535).astype(np.uint16)


def _case_base(cfg: Config, name: str, rng):
    kind = "flat" if name in ("C03", "C04", "C06", "C10") else ("texture" if name == "C08" else "structured")
    base = _scene(cfg, kind, rng)
    targets = default_targets(cfg) if name in ("C07", "C09") else []
    if targets:
        base = np.clip(np.rint(add_targets(base, targets)), 0, 65535).astype(np.uint16)
    return base, targets


def _save_case(outdir: Path, name: str, cfg: Config, base, lane_l, lane_r, out, lp, rp, metrics, manifest, write_coe=False):
    d = outdir / "cases" / name
    ensure_dir(d)
    save_bin(d / "laneL.bin", lane_l)
    save_bin(d / "laneR.bin", lane_r)
    save_bin(d / "gt_base.bin", base)
    save_bin(d / "out.bin", out)
    save_png(d / "laneL.png", lane_l)
    save_png(d / "laneR.png", lane_r)
    save_png(d / "out.png", out)
    save_png(d / "gt_base.png", base)
    save_params(d / "laneL", lp)
    save_params(d / "laneR", rp)
    if lp.get("dead") is not None:
        np.save(d / "laneL_dead.npy", lp["dead"])
    if rp.get("dead") is not None:
        np.save(d / "laneR_dead.npy", rp["dead"])
    np.save(d / "vignette_map.npy", lp["vmap"])
    if write_coe:
        save_coe(d / "laneL.coe", lane_l)
        save_coe(d / "laneR.coe", lane_r)
    manifest = dict(manifest)
    manifest["config"] = cfg.to_dict()
    manifest["files"] = {
        "laneL.bin": {"sha256": sha256_file(d / "laneL.bin"), "crc32": crc32(lane_l)},
        "laneR.bin": {"sha256": sha256_file(d / "laneR.bin"), "crc32": crc32(lane_r)},
        "gt_base.bin": {"sha256": sha256_file(d / "gt_base.bin"), "crc32": crc32(base)},
        "out.bin": {"sha256": sha256_file(d / "out.bin"), "crc32": crc32(out)},
    }
    manifest["metrics"] = metrics
    save_json(d / "manifest.json", manifest)
    save_json(d / "metrics.json", metrics)
    return metrics


def run_case(name: str, cfg: Config, outdir: Path, write_coe: bool = False):
    rng = np.random.default_rng(cfg.seed + _CASE_SEED[name])
    base, targets = _case_base(cfg, name, rng)
    lane_l, lane_r = split_lanes(base, cfg.lane_width, cfg.overlap)
    vmap = vignette_map(cfg.height, cfg.lane_width, corner=0.60)
    lp = _params(cfg, vmap=vmap)
    rp = _params(cfg, vmap=vmap)
    metrics = {}
    manifest = {"case": name, "seed": cfg.seed + _CASE_SEED[name], "injections": {}}

    if name == "C01":
        out = feather_blend(lane_l, lane_r, cfg.overlap)
        metrics.update(max_abs=max_abs(out, base), psnr=psnr(out, base))

    elif name == "C02":
        lane_l, t_l = add_dead_pixels(lane_l, 0.001, rng)
        lane_r, t_r = add_dead_pixels(lane_r, 0.001, rng)
        lp["dead"], rp["dead"] = t_l, t_r
        before_l = dead_pixel_error(lane_l, base[:, : cfg.lane_width], t_l)
        before_r = dead_pixel_error(lane_r, base[:, cfg.lane_width - cfg.overlap :], t_r)
        lc = correct_lane(lane_l, lp, do_dead=True, do_nuc=False, do_vig=False)
        rc = correct_lane(lane_r, rp, do_dead=True, do_nuc=False, do_vig=False)
        out = feather_blend(lc, rc, cfg.overlap)
        mask = np.ones_like(out, dtype=bool)
        mask[t_l[:, 1], t_l[:, 0]] = False
        mask[t_r[:, 1], t_r[:, 0] + (cfg.lane_width - cfg.overlap)] = False
        metrics.update(
            dead_pixels=int(len(t_l) + len(t_r)),
            dead_err_before=float((before_l + before_r) / 2.0),
            dead_err_after=float((dead_pixel_error(lc, base[:, : cfg.lane_width], t_l) + dead_pixel_error(rc, base[:, cfg.lane_width - cfg.overlap :], t_r)) / 2.0),
            dead_hit_rate=0.5
            * (
                dead_hit_rate(lane_l, lc, base[:, : cfg.lane_width], t_l)
                + dead_hit_rate(lane_r, rc, base[:, cfg.lane_width - cfg.overlap :], t_r)
            ),
            misfire_max_abs=max_abs(out, base, mask),
        )
        manifest["injections"] = {"dead": int(len(t_l) + len(t_r)), "fraction": 0.001}

    elif name == "C03":
        lane_l, gain_l, bias_l = column_fpn(lane_l, rng)
        lane_r, gain_r, bias_r = column_fpn(lane_r, rng)
        lp["bias"], lp["gain"] = bias_l, gain_l
        rp["bias"], rp["gain"] = bias_r, gain_r
        before = 0.5 * (column_sigma(lane_l) + column_sigma(lane_r))
        lc = correct_lane(lane_l, lp, do_dead=False, do_nuc=True, do_vig=False)
        rc = correct_lane(lane_r, rp, do_dead=False, do_nuc=True, do_vig=False)
        out = feather_blend(lc, rc, cfg.overlap)
        after = 0.5 * (column_sigma(lc) + column_sigma(rc))
        metrics.update(col_sigma_before=before, col_sigma_after=after, col_sigma_ratio=before / max(after, 1e-9))
        manifest["injections"] = {"column_gain_sigma": 0.02, "column_bias_sigma": 15.0}

    elif name == "C04":
        lane_l = apply_gain_map(lane_l, vmap)
        lane_r = apply_gain_map(lane_r, vmap)
        before = 0.5 * (corner_ratio(lane_l) + corner_ratio(lane_r))
        lc = correct_lane(lane_l, lp, do_dead=False, do_nuc=False, do_vig=True)
        rc = correct_lane(lane_r, rp, do_dead=False, do_nuc=False, do_vig=True)
        out = feather_blend(lc, rc, cfg.overlap)
        after = 0.5 * (corner_ratio(lc) + corner_ratio(rc))
        metrics.update(corner_before=before, corner_after=after)
        manifest["injections"] = {"vignette_corner": 0.60, "grid": "64x64"}

    elif name == "C05":
        dy, dx = 2, 3
        lane_r = shift_img(lane_r, dy, dx)
        lc = correct_lane(lane_l, lp, do_dead=False, do_nuc=False, do_vig=False)
        rc = correct_lane(lane_r, rp, do_dead=False, do_nuc=False, do_vig=False, shift=(dy, dx))
        out = feather_blend(lc, rc, cfg.overlap)
        mask = np.zeros_like(out, dtype=bool)
        mask[4:-4, 4:-4] = True
        mask[:, cfg.lane_width - cfg.overlap : cfg.lane_width - cfg.overlap + abs(dx)] = False
        metrics.update(shift_dy=dy, shift_dx=dx, max_abs_interior=max_abs(out, base, mask), psnr=psnr(out, base, mask))
        manifest["injections"] = {"integer_shift": [dy, dx]}

    elif name == "C06":
        a, b = 0.92, 120.0
        lane_r = photometric(lane_r, a, b)
        lc = correct_lane(lane_l, lp, do_dead=False, do_nuc=False, do_vig=False)
        rc = correct_lane(lane_r, rp, do_dead=False, do_nuc=False, do_vig=False)
        rc = photometric_correct(rc, 1.0 / a, b)
        out = feather_blend(lc, rc, cfg.overlap)
        metrics.update(max_abs=max_abs(out, base), psnr=psnr(out, base))
        manifest["injections"] = {"photometric": [a, b], "correction": [1.0 / a, b]}

    elif name in ("C07", "C08", "C10"):
        shift = (0.35, -0.60)
        lane_r = shift_img(lane_r, *shift)
        lane_l, gain_l, bias_l = column_fpn(lane_l, rng)
        lane_r, gain_r, bias_r = column_fpn(lane_r, rng)
        lane_l = apply_gain_map(lane_l, vmap)
        lane_r = apply_gain_map(lane_r, vmap)
        lane_l = add_noise(lane_l, cfg.noise_sigma, rng)
        lane_r = add_noise(lane_r, cfg.noise_sigma, rng)
        lane_r = photometric(lane_r, 0.92, 120.0)
        lane_l, t_l = add_dead_pixels(lane_l, 0.001, rng)
        lane_r, t_r = add_dead_pixels(lane_r, 0.001, rng)
        lp.update(dead=t_l, bias=bias_l, gain=gain_l)
        rp.update(dead=t_r, bias=bias_r, gain=gain_r)
        lc = correct_lane(lane_l, lp, do_dead=True, do_nuc=True, do_vig=True)
        rc = correct_lane(lane_r, rp, do_dead=True, do_nuc=True, do_vig=True, shift=shift)
        rc = photometric_correct(rc, 1.0 / 0.92, 120.0)
        out = feather_blend(lc, rc, cfg.overlap)
        mask = np.ones_like(out, dtype=bool)
        dead_map = np.zeros_like(out, dtype=bool)
        dead_map[t_l[:, 1], t_l[:, 0]] = True
        dead_map[t_r[:, 1], t_r[:, 0] + (cfg.lane_width - cfg.overlap)] = True
        dilated = dead_map.copy()
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                dilated |= np.roll(np.roll(dead_map, dy, axis=0), dx, axis=1)
        mask &= ~dilated
        mask[:2, :] = False
        mask[-2:, :] = False
        mask[:, cfg.lane_width - cfg.overlap : cfg.lane_width - cfg.overlap + 2] = False
        col_bad = np.zeros(cfg.width, dtype=bool)
        col_bad[t_l[:, 0]] = True
        col_bad[t_r[:, 0] + (cfg.lane_width - cfg.overlap)] = True
        col_bad[cfg.lane_width - cfg.overlap : cfg.lane_width - cfg.overlap + 2] = True
        metrics.update(
            psnr=psnr(out, base, mask),
            max_abs=max_abs(out, base, mask),
            seam_error_step=seam_error_step(
                out, base, cfg.lane_width - cfg.overlap, cfg.lane_width, ~col_bad
            ),
        )
        if targets:
            metrics["peak_preservation"] = peak_preservation(out, base, targets)
        if name == "C10":
            metrics["col_sigma_out"] = column_sigma(out)
        manifest["injections"] = {
            "dead": int(len(t_l) + len(t_r)),
            "column_gain_sigma": 0.02,
            "vignette_corner": 0.60,
            "subpixel_shift": list(shift),
            "photometric": [0.92, 120.0],
            "noise_sigma": cfg.noise_sigma,
            "targets": len(targets),
        }

    elif name == "C09":
        shift = (0.5, 0.5)
        lane_r = shift_img(lane_r, *shift)
        lc = correct_lane(lane_l, lp, do_dead=False, do_nuc=False, do_vig=False)
        rc = correct_lane(lane_r, rp, do_dead=False, do_nuc=False, do_vig=False, shift=shift)
        out = feather_blend(lc, rc, cfg.overlap)
        metrics.update(psnr=psnr(out, base), peak_preservation=peak_preservation(out, base, targets))
        manifest["injections"] = {"halfpixel_shift": list(shift), "note": "Python-only, no RTL subpixel in week 1"}

    else:
        raise ValueError(f"unknown case {name}")

    return _save_case(outdir, name, cfg, base, lane_l, lane_r, out, lp, rp, metrics, manifest, write_coe)


def run_all(cfg: Config, out: str, names=None, write_coe: bool = False):
    outdir = Path(out)
    ensure_dir(outdir / "cases")
    ensure_dir(outdir / "reports")
    names = CASES if names is None else names
    rows = []
    for name in names:
        metrics = run_case(name, cfg, outdir, write_coe=write_coe)
        row = {"case": name}
        row.update({k: (f"{v:.3f}" if isinstance(v, float) else v) for k, v in metrics.items()})
        rows.append(row)
        print(
            name,
            " ".join(f"{k}={row[k]}" for k in row if k != "case"),
        )
    keys = []
    for row in rows:
        for k in row:
            if k not in keys:
                keys.append(k)
    with open(outdir / "reports" / "metrics.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=keys)
        writer.writeheader()
        writer.writerows(rows)
    return rows
