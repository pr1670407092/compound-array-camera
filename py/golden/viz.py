from pathlib import Path
import json

import matplotlib
import numpy as np
from PIL import Image

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from .cases import _CASE_SEED, _case_base, _params
from .config import Config
from .correct import bad_pixel_correct, column_nuc, feather_blend, photometric_correct, vignette_correct
from .fixed import shift_img
from .inject import add_dead_pixels, add_noise, apply_gain_map, column_fpn, photometric, split_lanes, vignette_map
from .metrics import max_abs, peak_preservation, psnr, seam_error_step

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUT = DATA / "viz"


def save_u8(path, img, vmin, vmax):
    x = (img.astype(np.float64) - vmin) / max(vmax - vmin, 1e-9)
    x = np.clip(x, 0, 1) * 255.0
    Image.fromarray(x.astype(np.uint8)).save(path)


def show(ax, img, title, vmin, vmax):
    ax.imshow(img, cmap="gray", vmin=vmin, vmax=vmax, aspect="auto")
    ax.set_title(title, fontsize=9)
    ax.axis("off")


def build_c07():
    cfg = Config(height=256, seed=20261203)
    rng = np.random.default_rng(cfg.seed + _CASE_SEED["C07"])
    base, targets = _case_base(cfg, "C07", rng)
    vmap = vignette_map(cfg.height, cfg.lane_width, corner=0.60)
    lane_l, lane_r = split_lanes(base, cfg.lane_width, cfg.overlap)
    base_l = lane_l.copy()
    base_r = lane_r.copy()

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

    lb = bad_pixel_correct(lane_l, t_l)
    ln = column_nuc(lb, bias_l, gain_l)
    lv = vignette_correct(ln, vmap)
    rb = bad_pixel_correct(lane_r, t_r)
    rn = column_nuc(rb, bias_r, gain_r)
    rv = vignette_correct(rn, vmap)
    rsh = shift_img(rv, -shift[0], -shift[1])
    rp = photometric_correct(rsh, 1.0 / 0.92, 120.0)
    out = feather_blend(lv, rp, cfg.overlap)

    mf = DATA / "cases" / "C07" / "manifest.json"
    if mf.exists():
        mm = json.loads(mf.read_text(encoding="utf-8"))["metrics"]
        psnr_v = mm.get("psnr", psnr(out, base))
        max_v = mm.get("max_abs", max_abs(out, base))
        seam_v = mm.get("seam_error_step", seam_error_step(out, base, cfg.lane_width - cfg.overlap, cfg.lane_width))
        peak_v = mm.get("peak_preservation", peak_preservation(out, base, targets))
    else:
        psnr_v = psnr(out, base)
        max_v = max_abs(out, base)
        seam_v = seam_error_step(out, base, cfg.lane_width - cfg.overlap, cfg.lane_width)
        peak_v = peak_preservation(out, base, targets)

    return {
        "cfg": cfg,
        "base": base,
        "base_l": base_l,
        "base_r": base_r,
        "lane_l": lane_l,
        "lane_r": lane_r,
        "lb": lb,
        "ln": ln,
        "lv": lv,
        "rb": rb,
        "rn": rn,
        "rv": rv,
        "rsh": rsh,
        "rp": rp,
        "out": out,
        "t_l": t_l,
        "t_r": t_r,
        "targets": targets,
        "psnr": psnr_v,
        "max_abs": max_v,
        "seam": seam_v,
        "peak": peak_v,
    }


def make_stage_sheet(s):
    cfg = s["cfg"]
    OUT.mkdir(parents=True, exist_ok=True)
    vmin = np.percentile(s["base"], 0.5)
    vmax = np.percentile(s["base"], 99.5)

    fig, axes = plt.subplots(3, 3, figsize=(15, 9), constrained_layout=True)
    panels = [
        (s["base"], "GT 大图（目标输出 960×256）"),
        (s["lane_l"], "左路退化（坏点+列FPN+渐晕+噪声）"),
        (s["lane_r"], "右路退化（再加位移+光度差）"),
        (s["lb"], "左路→坏点校正"),
        (s["ln"], "左路→列NUC"),
        (s["lv"], "左路→渐晕校正"),
        (s["rsh"], "右路→反位移（整/亚像素）"),
        (s["rp"], "右路→光度对齐"),
        (s["out"], "最终拼接输出（960×256）"),
    ]
    for ax, (img, title) in zip(axes.ravel(), panels):
        show(ax, img, title, vmin, vmax)
    fig.suptitle(
        f"C07 全链可视化：PSNR={s['psnr']:.1f} dB，max|Δ|={s['max_abs']}，"
        f"接缝残差={s['seam']:.1f} DN，跨缝峰值保持={s['peak']:.3f}",
        fontsize=11,
    )
    path = OUT / "C07_stages.png"
    fig.savefig(path, dpi=120)
    plt.close(fig)
    for name, img, title in [
        ("00_gt_base", s["base"], "GT"),
        ("01_laneL_degraded", s["lane_l"], "L degraded"),
        ("02_laneR_degraded", s["lane_r"], "R degraded"),
        ("03_laneL_bpc", s["lb"], "L BPC"),
        ("04_laneL_nuc", s["ln"], "L NUC"),
        ("05_laneL_vignette", s["lv"], "L vignette"),
        ("06_laneR_shift", s["rsh"], "R shift"),
        ("07_laneR_photometric", s["rp"], "R photo"),
        ("08_final", s["out"], "final"),
    ]:
        save_u8(OUT / f"{name}.png", img, vmin, vmax)
    return path


def make_zoom_profiles(s):
    cfg = s["cfg"]
    h, w = s["lane_l"].shape
    t = s["t_l"]
    cand = t[(t[:, 1] > 16) & (t[:, 1] < h - 16) & (t[:, 0] > 16) & (t[:, 0] < w - 16)]
    x, y = int(cand[0, 0]), int(cand[0, 1])
    r = 32
    vmin = np.percentile(s["base_l"], 0.5)
    vmax = np.percentile(s["base_l"], 99.5)

    fig, axes = plt.subplots(2, 2, figsize=(13, 9), constrained_layout=True)
    show(axes[0, 0], s["lane_l"][y - r : y + r, x - r : x + r], f"坏点区域（退化） ({x},{y})", vmin, vmax)
    show(axes[0, 1], s["lb"][y - r : y + r, x - r : x + r], "坏点区域（BPC 后）", vmin, vmax)
    ax = axes[1, 0]
    ax.plot(s["lane_l"].mean(0), label="L 退化", lw=1)
    ax.plot(s["ln"].mean(0), label="列NUC 后", lw=1)
    ax.plot(s["base_l"].mean(0), label="GT", lw=1)
    ax.set_title("列均值剖面（列 FPN 是否被压平）", fontsize=9)
    ax.legend(fontsize=8)
    ax.grid(alpha=0.3)
    err = np.abs(s["out"].astype(np.float64) - s["base"].astype(np.float64))
    show(axes[1, 1], err, f"最终误差图（放大显示，max={s['max_abs']}）", 0, max(np.percentile(err, 99.9), 1))
    path = OUT / "C07_zoom_profiles.png"
    fig.savefig(path, dpi=120)
    plt.close(fig)
    return path


def make_testset_overview():
    cases = ["C01", "C02", "C03", "C04", "C05", "C06", "C07", "C08", "C09", "C10"]
    desc = {
        "C01": "直通（无缺陷）",
        "C02": "坏点",
        "C03": "列 FPN",
        "C04": "渐晕",
        "C05": "整像素平移",
        "C06": "路间光度",
        "C07": "全链+目标",
        "C08": "纹理全链",
        "C09": "半像素",
        "C10": "平整场全链",
    }
    fig, axes = plt.subplots(2, 5, figsize=(17, 6.5), constrained_layout=True)
    imgs = []
    for c in cases:
        imgs.append(np.frombuffer((DATA / "cases" / c / "laneL.bin").read_bytes(), dtype="<u2").reshape(256, 512))
    flat = np.concatenate([im.ravel() for im in imgs])
    vmin, vmax = np.percentile(flat, 0.5), np.percentile(flat, 99.5)
    for ax, c, img in zip(axes.ravel(), cases, imgs):
        show(ax, img, f"{c} · {desc[c]}", vmin, vmax)
    fig.suptitle("最小评测集 C01–C10（每例左路 512×256；右路同源重叠 64 列）", fontsize=11)
    path = OUT / "testset_overview.png"
    fig.savefig(path, dpi=120)
    plt.close(fig)
    return path


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    s = build_c07()
    p1 = make_stage_sheet(s)
    p2 = make_zoom_profiles(s)
    p3 = make_testset_overview()
    print("written", p1)
    print("written", p2)
    print("written", p3)


if __name__ == "__main__":
    main()
