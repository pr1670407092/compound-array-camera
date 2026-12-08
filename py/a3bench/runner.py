"""One-command bake-offs for AWB, AE and AF; writes CSV/JSON/Markdown/plots."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import numpy as np

from . import ae, af, awb, color, datasets, focus_data
from .metrics import bootstrap_ci, delta_e00, delta_uv, gains_from_illuminant, summary_stats

OUT = Path(__file__).resolve().parents[1] / "data" / "a3bench"


def _write_rows(path: Path, rows: list[dict]):
    path.parent.mkdir(parents=True, exist_ok=True)
    keys = []
    for r in rows:
        for k in r:
            if k not in keys:
                keys.append(k)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


def _json(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def _md_table(headers, rows):
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    for r in rows:
        out.append("| " + " | ".join(str(x) for x in r) + " |")
    return "\n".join(out)


def _expose_to_clip(refl, illum, frac: float, lo=0.05, hi=12.0):
    """Binary-search exposure so that ~frac of pixels clip in any channel."""
    target = float(np.clip(frac, 0.0, 0.9))

    def clipped(e):
        x = color.expose(refl, illum, e)
        return float((x >= 0.98).any(axis=2).mean())

    for _ in range(30):
        mid = 0.5 * (lo + hi)
        if clipped(mid) < target:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def _awb_scene(scene: str, seed: int):
    if scene == "macbeth":
        return color.make_patch_scene(shading=0.0), "Macbeth 24"
    if scene == "hue":
        return color.make_hue_scene(), "12 hues + greys"
    if scene == "mono_card":
        refl = color.make_mono_scene(0.33, rng=np.random.default_rng(seed))
        refl[24:72, 24:72] = 0.80
        return refl, "mono + white card"
    if scene.startswith("mono"):
        hue = {"mono_red": 0.0, "mono_green": 0.33, "mono_blue": 0.60}[scene]
        return color.make_mono_scene(hue, rng=np.random.default_rng(seed)), scene
    if scene == "random":
        return color.make_random_scene(rng=np.random.default_rng(seed)), "random field"
    raise ValueError(scene)


def run_awb_synth(seeds=(0, 1, 2), temps=(2800, 4000, 5000, 6500, 7500)):
    rows = []
    scenes = ("macbeth", "hue", "mono_card", "mono_red", "mono_green", "mono_blue", "random")
    variants = ("clean", "noise", "clip5", "clip20", "grgb")
    var_idx = {v: i for i, v in enumerate(variants)}
    for temp in temps:
        illum = color.planckian_linear_rgb(temp)
        for scene_i, scene in enumerate(scenes):
            for seed in seeds:
                refl, scene_label = _awb_scene(scene, seed)
                if scene.startswith("mono"):
                    variants_here = ("clean", "noise", "grgb")
                else:
                    variants_here = variants
                for variant in variants_here:
                    if variant.startswith("clip"):
                        exposure = _expose_to_clip(refl, illum, 0.05 if variant == "clip5" else 0.20)
                    else:
                        exposure = 0.35 / max(float((refl * illum).mean()), 1e-6)
                        if scene == "mono_card":
                            exposure *= 0.40  # keep the white card below clipping
                    gr = gb = 1.0
                    if variant == "grgb":
                        gr, gb = 1.03, 0.97
                    rgb = color.expose(refl, illum, exposure)
                    rng = np.random.default_rng(1000 * seed + int(temp) + 17 * scene_i + var_idx[variant])
                    if variant == "noise":
                        u16, valid = color.capture_u16(rgb, shot_gain=3e-5, read_sigma=1.2e-3, rng=rng)
                    elif variant.startswith("clip"):
                        u16, valid = color.capture_u16(rgb, shot_gain=1e-5, read_sigma=4e-4, rng=rng, clip=0.995)
                    else:
                        u16, valid = color.capture_u16(rgb, shot_gain=0.0, read_sigma=0.0, rng=rng, clip=0.995)
                    rgb_q = u16.astype(np.float64) / 65535.0
                    mosaic, _ = color.mosaic_rggb(rgb_q, gr, gb)
                    group = "mono_no_ref" if scene in ("mono_red", "mono_green", "mono_blue") else ("mono_card" if scene == "mono_card" else "colour")
                    base = {
                        "dataset": "synthetic",
                        "scene": scene_label,
                        "group": group,
                        "illum_K": temp,
                        "variant": variant,
                        "seed": seed,
                        "exposure": round(float(exposure), 4),
                    }
                    for method in awb.METHODS:
                        r = awb.evaluate(rgb_q, illum, method, reference=refl, mask=valid)
                        r.update(base)
                        r["domain"] = "RGB"
                        rows.append(r)
                    for method in awb.RTL_METHODS:
                        est = awb.estimate_bayer(method, mosaic)
                        gains = gains_from_illuminant(est)
                        corrected = awb.apply_gains(rgb_q, gains)
                        de = delta_e00(corrected, refl)
                        r = {
                            **base,
                            "method": method,
                            "domain": "Bayer",
                            "ang_err": float(np.degrees(np.arccos(np.clip(
                                np.dot(est / np.linalg.norm(est), illum / np.linalg.norm(illum)), -1, 1)))),
                            "duv": float(delta_uv(est, illum)),
                            "g_r": float(gains[0]),
                            "g_b": float(gains[2]),
                            "de00_mean": float(de[valid].mean()),
                            "de00_p95": float(np.percentile(de[valid], 95)),
                            "de00_max": float(de[valid].max()),
                            "clip_ratio": float((rgb_q >= 0.98).any(axis=2).mean()),
                        }
                        st = awb.bayer_stats(mosaic, valid)
                        r["gr_gb_imbalance"] = (st["sum_gr"] / max(st["n_gr"], 1) - st["sum_gb"] / max(st["n_gb"], 1)) / max(
                            st["sum_gr"] / max(st["n_gr"], 1), 1e-9
                        )
                        rows.append(r)
    _write_rows(OUT / "awb_synth" / "rows.csv", rows)
    summ = {}
    for group in ("colour", "mono_card", "mono_no_ref"):
        for domain in ("RGB", "Bayer"):
            for method in sorted({r["method"] for r in rows if r["domain"] == domain and r["group"] == group}):
                vals = [r["ang_err"] for r in rows if r["domain"] == domain and r["group"] == group and r["method"] == method]
                summ[f"{group}:{domain}:{method}"] = summary_stats(vals)
    _json(OUT / "awb_synth" / "summary.json", summ)
    return rows, summ


def run_awb_gehler(limit=None, step=1, downsample=2, camera=None, compute_de=True):
    imgs = datasets.load_gehler(limit=limit, step=step, downsample=downsample, camera=camera)
    ds_name = f"Gehler-Shi-{len(imgs)}" if limit is None else f"Gehler-Shi-{len(imgs)}-subset"
    rows = []
    for item in imgs:
        rgb, gt, valid = item["rgb"], item["gt"], item["valid"]
        ref = np.clip(rgb / np.maximum(gt, 1e-9), 0.0, 1.0)
        for method in awb.METHODS:
            if compute_de:
                r = awb.evaluate(rgb, gt, method, reference=ref, mask=valid)
            else:
                est = awb.METHODS[method](rgb, valid)
                gains = awb.gains_from_illuminant(est)
                cos = np.dot(est / max(np.linalg.norm(est), 1e-12), gt / max(np.linalg.norm(gt), 1e-12))
                r = {"method": method, "ang_err": float(np.degrees(np.arccos(np.clip(cos, -1, 1)))),
                     "duv": float(delta_uv(est, gt)),
                     "g_r": float(gains[0]), "g_b": float(gains[2]),
                     "clip_ratio": float((rgb >= 0.98).any(axis=2).mean()),
                     "de00_mean": float("nan")}
            r.update({"dataset": ds_name, "image": item["name"], "domain": "RGB",
                      "camera": item.get("camera", ""), "gt_row": item.get("gt_row", -1)})
            rows.append(r)
    _write_rows(OUT / "awb_gehler" / "rows.csv", rows)
    summ = {}
    for method in sorted({r["method"] for r in rows}):
        vals = [r["ang_err"] for r in rows if r["method"] == method]
        de = [r["de00_mean"] for r in rows if r["method"] == method and np.isfinite(r["de00_mean"])]
        per_cam = {}
        for cam in sorted({r["camera"] for r in rows}):
            cv = [r["ang_err"] for r in rows if r["method"] == method and r["camera"] == cam]
            if cv:
                per_cam[cam] = summary_stats(cv)
        summ[method] = {"angle": summary_stats(vals), "de00_mean": summary_stats(de),
                        "angle_ci": bootstrap_ci(vals), "by_camera": per_cam}
    _json(OUT / "awb_gehler" / "summary.json", summ)
    return rows, summ


def run_awb_cube(limit=None, step=1, downsample=4):
    imgs = datasets.load_cube_plus(limit=limit, step=step, downsample=downsample)
    rows = []
    for item in imgs:
        rgb, gt, valid = item["rgb"], item["gt"], item["valid"]
        ref = np.clip(rgb / np.maximum(gt, 1e-9), 0.0, 1.0)
        for method in awb.METHODS:
            r = awb.evaluate(rgb, gt, method, reference=ref, mask=valid)
            r.update({"dataset": f"Cube+-{len(imgs)}", "image": item["name"], "domain": "RGB",
                      "camera": item.get("camera", ""), "gt_row": item.get("gt_row", -1)})
            rows.append(r)
    _write_rows(OUT / "awb_cube" / "rows.csv", rows)
    summ = {}
    for method in sorted({r["method"] for r in rows}):
        vals = [r["ang_err"] for r in rows if r["method"] == method]
        de = [r["de00_mean"] for r in rows if r["method"] == method]
        summ[method] = {"angle": summary_stats(vals), "de00_mean": summary_stats(de),
                        "angle_ci": bootstrap_ci(vals)}
    _json(OUT / "awb_cube" / "summary.json", summ)
    return rows, summ


def run_awb_nus8(per_camera=8, downsample=4):
    imgs = datasets.load_nus8(per_camera=per_camera, downsample=downsample)
    rows = []
    for item in imgs:
        rgb, gt, valid = item["rgb"], item["gt"], item["valid"]
        ref = np.clip(rgb / np.maximum(gt, 1e-9), 0.0, 1.0)
        for method in awb.METHODS:
            r = awb.evaluate(rgb, gt, method, reference=ref, mask=valid)
            r.update({"dataset": f"NUS-8-{len(imgs)}", "image": item["name"], "domain": "RGB",
                      "camera": item.get("camera", ""), "gt_row": -1})
            rows.append(r)
    _write_rows(OUT / "awb_nus8" / "rows.csv", rows)
    summ = {}
    for method in sorted({r["method"] for r in rows}):
        vals = [r["ang_err"] for r in rows if r["method"] == method]
        de = [r["de00_mean"] for r in rows if r["method"] == method]
        per_cam = {}
        for cam in sorted({r["camera"] for r in rows}):
            cv = [r["ang_err"] for r in rows if r["method"] == method and r["camera"] == cam]
            if cv:
                per_cam[cam] = summary_stats(cv)
        summ[method] = {"angle": summary_stats(vals), "de00_mean": summary_stats(de),
                        "angle_ci": bootstrap_ci(vals), "by_camera": per_cam}
    _json(OUT / "awb_nus8" / "summary.json", summ)
    return rows, summ


def run_af_hci(scene="all", downsample=2):
    if scene == "all":
        names = []
        for p in sorted(focus_data.HCI.iterdir()):
            if p.is_dir() and ((p / p.name / "input_Cam000.png").exists() or (p / "input_Cam000.png").exists()):
                names.append(p.name)
    else:
        names = [scene]
    rows = []
    for name in names:
        rows.extend(focus_data.eval_hci(name, downsample=downsample))
    _write_rows(OUT / "af_hci" / "rows.csv", rows)
    summ = {}
    for name in names:
        for op in af.OPERATORS:
            sub = [r for r in rows if r.get("scene") == name and r.get("operator") == op]
            if sub:
                summ[f"{name}:{op}"] = {
                    "n_rois": len(sub),
                    "peak_err_median": float(np.median([r["peak_err"] for r in sub])),
                    "peak_err_worst": int(np.max([r["peak_err"] for r in sub])),
                    "unimodal_rate": float(np.mean([r["unimodal"] for r in sub])),
                    "psr_median": float(np.median([r["psr"] for r in sub])),
                    "pn_median": float(np.median([r["peak_neighbor"] for r in sub])),
                }
    _json(OUT / "af_hci" / "summary.json", summ)
    return rows, summ


def run_af_real_mff(n_sets=30):
    rows = focus_data.eval_real_mff(n_sets=n_sets)
    _write_rows(OUT / "af_realmff" / "rows.csv", rows)
    summ = {}
    for op in af.OPERATORS:
        sub = [r for r in rows if r["operator"] == op]
        if sub:
            summ[op] = {
                "n_sets": len(sub),
                "fusion_beats_both_rate": float(np.mean([r["fusion_beats_both"] for r in sub])),
                "block_win_rate_mean": float(np.nanmean([r["block_win_rate"] for r in sub])),
                "block_margin_mean": float(np.nanmean([r["block_margin_mean"] for r in sub])),
                "global_margin_median": float(np.median([r["global_margin"] for r in sub])),
            }
    _json(OUT / "af_realmff" / "summary.json", summ)
    return rows, summ


def run_ae(seeds=(0, 1, 2), frames=150):
    scenes = ("bright_sky", "backlit", "lowlight", "highlight", "flat", "texture", "hdr")
    cases = [(s, "step") for s in scenes] + [("flat", "flicker"), ("hdr", "ramp"), ("backlit", "cut")]
    rows = []
    for scene, prof in cases:
        for seed in seeds:
            for cname in ae.CONTROLLERS:
                seq = ae.run_sequence(scene, prof, cname, frames=frames, seed=seed)
                meter = "p50" if cname == "R2-P50PI" else "mean"
                m = ae.sequence_metrics(seq, meter=meter)
                m.update({"scene": scene, "profile": prof, "seed": seed, "controller": cname, "meter": meter})
                rows.append(m)
    _write_rows(OUT / "ae" / "rows.csv", rows)
    summ = {}
    for cname in ae.CONTROLLERS:
        sub = [r for r in rows if r["controller"] == cname and r["profile"] == "step"]
        flick = [r for r in rows if r["controller"] == cname and r["profile"] == "flicker"]
        summ[cname] = {
            "settle_median": float(np.nanmedian([r["settle"] for r in sub])),
            "settle_p95": float(np.nanpercentile([r["settle"] for r in sub], 95)),
            "settle_mean_median": float(np.nanmedian([r["settle_mean"] for r in sub])),
            "os_median": float(np.median([r["os"] for r in sub])),
            "os_max": float(np.max([r["os"] for r in sub])),
            "sse_median": float(np.median([r["sse"] for r in sub])),
            "sse_mean_median": float(np.median([r["sse_mean"] for r in sub])),
            "clip_max": float(np.max([r["clip_max"] for r in sub])),
            "ripple_median": float(np.median([r["ripple"] for r in flick])),
            "clips": [r["scene"] for r in sub if r["clip_max"] > 0.01],
            "fail_settle": [r["scene"] for r in sub if not np.isfinite(r["settle"])],
            "n": len(sub),
        }
    _json(OUT / "ae" / "summary.json", summ)
    return rows, summ


def run_ae_bayer(frames=60):
    rows = []
    for scene in ("macbeth", "hue"):
        for temp in (4000.0, 6500.0):
            seq_b = ae.run_bayer_sequence(scene, "step2", "M1", frames=frames, temp=temp, meter="bayer")
            seq_f = ae.run_bayer_sequence(scene, "step2", "M1-Float", frames=frames, temp=temp, meter="bayer")
            seq_l = ae.run_bayer_sequence(scene, "step2", "M1", frames=frames, temp=temp, meter="luma")
            gb = ae.steady_gain(seq_b)
            gf = ae.steady_gain(seq_f)
            gl = ae.steady_gain(seq_l)
            rows.append({
                "scene": scene,
                "temp_K": temp,
                "gain_bayer_int": gb,
                "gain_bayer_float": gf,
                "gain_luma": gl,
                "rel_bayer_int_float": abs(gb / gf - 1.0),
                "rel_bayer_vs_luma": abs(gb / gl - 1.0),
                "gate_int_float": abs(gb / gf - 1.0) <= 0.01,
                "gain_min": min(r["next_gain"] for r in seq_b),
                "gain_max": max(r["next_gain"] for r in seq_b),
            })
    _write_rows(OUT / "ae_bayer" / "rows.csv", rows)
    summ = {
        "gate_pass": bool(all(r["gate_int_float"] for r in rows)),
        "max_rel_int_float": float(max(r["rel_bayer_int_float"] for r in rows)),
        "max_rel_bayer_vs_luma": float(max(r["rel_bayer_vs_luma"] for r in rows)),
        "rows": rows,
    }
    _json(OUT / "ae_bayer" / "summary.json", summ)
    return rows, summ


def run_af(seeds=(0, 1), snrs=(None, 40, 30, 20, 10), gains=(0.5, 1.0, 2.0)):
    textures = ("checker", "slant_edge", "star", "random", "natural", "low_texture")
    rows = []
    for tex in textures:
        base = af.make_texture(tex, size=160, seed=0)
        for snr in snrs:
            sigma = 0.0 if snr is None else 0.45 / (10 ** (snr / 20.0)) * 65535.0
            for seed in seeds:
                stack, sigmas = af.focus_stack(base, levels=9, focus=4, smax=3.2, noise_sigma=sigma, seed=seed)
                for item in af.evaluate_stack(stack, gt=4):
                    item.update({"texture": tex, "snr": "clean" if snr is None else snr, "seed": seed})
                    rows.append(item)
                # gain invariance on the clean stack
                for g in gains:
                    st = np.clip(stack.astype(np.float64) * g, 0, 65535).astype(np.uint16)
                    for name in af.OPERATORS:
                        v = af.curve(st, name)
                        cm = af.curve_metrics(v, 4)
                        cm.update({"texture": tex, "snr": "clean" if snr is None else snr, "seed": seed,
                                   "operator": name, "gain": g, "search": "gain_invariance"})
                        rows.append(cm)
    _write_rows(OUT / "af" / "rows.csv", rows)
    curve_rows = [r for r in rows if "search" not in r and "gain" not in r]
    search_rows = [r for r in rows if r.get("search") not in (None, "gain_invariance")]
    summ = {}
    for op in af.OPERATORS:
        sub = [r for r in curve_rows if r["operator"] == op]
        for snr in ("clean", 40, 30, 20, 10):
            s2 = [r for r in sub if str(r["snr"]) == str(snr)]
            summ[f"{op}@snr{snr}"] = {
                "unimodal_rate": float(np.mean([r["unimodal"] for r in s2])),
                "peak_err_median": float(np.median([r["peak_err"] for r in s2])),
                "peak_err_worst": int(np.max([r["peak_err"] for r in s2])),
                "psr_median": float(np.median([r["psr"] for r in s2])),
                "pn_median": float(np.median([r["peak_neighbor"] for r in s2])),
                "n": len(s2),
            }
    for op in af.OPERATORS:
        for sname in af.SEARCHES:
            s2 = [r for r in search_rows if r["operator"] == op and r["search"] == sname]
            summ[f"{op}:{sname}"] = {
                "n_meas_median": float(np.median([r["n_meas"] for r in s2])),
                "n_meas_p95": float(np.percentile([r["n_meas"] for r in s2], 95)),
                "peak_err_median": float(np.median([r["peak_err"] for r in s2])),
                "success_rate": float(np.mean([r["peak_err"] <= 1 for r in s2])),
                "reversals_median": float(np.median([r["reversals"] for r in s2])),
            }
    _json(OUT / "af" / "summary.json", summ)
    return rows, summ


def run_af_roi():
    """S1-D: same RTL window, Bayer-FV vs luma-FV over a colour focus stack."""
    rows = [af.window_compare(scene, temp)
            for scene in ("macbeth", "hue") for temp in (4000.0, 6500.0)]
    pre = [af.window_compare(scene, temp, prefilter="2x2")
           for scene in ("macbeth", "hue") for temp in (4000.0, 6500.0)]
    summ = {
        "gate_pass": bool(all(r["accept"] for r in rows)),
        "prefilter_gate_pass": bool(all(r["accept"] for r in pre)),
        "roi": list(af.RTL_AF_ROI),
        "roi_2x2": list(af.RTL_AF_ROI_2X2),
        "lane_wh": list(af.RTL_LANE_WH),
        "rows": rows,
        "rows_prefilter_2x2": pre,
    }
    _json(OUT / "af_roi" / "summary.json", summ)
    return rows, summ


def _plots():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    p = OUT / "plots"
    p.mkdir(parents=True, exist_ok=True)

    def read_csv(path):
        with open(path, encoding="utf-8") as f:
            return list(csv.DictReader(f))

    awb_path = OUT / "awb_synth" / "rows.csv"
    if awb_path.exists():
        rows = read_csv(awb_path)
        methods = ["GW", "WP-max", "WP-P99", "SoG-p2", "SoG-p4", "SoG-p6", "GE1-p1", "GE1-p6", "Hybrid"]
        data = [[float(r["ang_err"]) for r in rows if r["domain"] == "RGB" and r["method"] == m] for m in methods]
        fig, ax = plt.subplots(figsize=(10, 4))
        ax.boxplot(data, tick_labels=methods, showfliers=False)
        ax.set_ylabel("angular error (deg)")
        ax.set_title("AWB synthetic, linear RGB")
        fig.tight_layout()
        fig.savefig(p / "awb_synth_angle.png", dpi=150)
        plt.close(fig)

    for dirname, label in (("awb_cube", "Cube+ 200"), ("awb_nus8", "NUS-8 64")):
        path = OUT / dirname / "rows.csv"
        if not path.exists():
            continue
        rows = read_csv(path)
        methods = ["GW", "WP-P99", "SoG-p2", "SoG-p4", "SoG-p6", "Hybrid"]
        data = [[float(r["ang_err"]) for r in rows if r["method"] == m] for m in methods]
        fig, ax = plt.subplots(figsize=(8, 4))
        ax.boxplot(data, tick_labels=methods, showfliers=False)
        ax.set_ylabel("angular error (deg)")
        ax.set_title(f"AWB {label}")
        fig.tight_layout()
        fig.savefig(p / f"{dirname}_angle.png", dpi=150)
        plt.close(fig)

    ae_path = OUT / "ae" / "rows.csv"
    if ae_path.exists():
        rows = read_csv(ae_path)
        names = list(ae.CONTROLLERS)
        data = [[float(r["settle"]) for r in rows if r["controller"] == n and np.isfinite(float(r["settle"]))] for n in names]
        fig, ax = plt.subplots(figsize=(9, 4))
        ax.boxplot(data, tick_labels=names, showfliers=False)
        ax.set_ylabel("settle frames (entry)")
        ax.set_title("AE synthetic, 7 scene families")
        fig.tight_layout()
        fig.savefig(p / "ae_settle.png", dpi=150)
        plt.close(fig)

    af_path = OUT / "af" / "rows.csv"
    if af_path.exists():
        rows = read_csv(af_path)
        # re-generate one clean curve for display
        base = af.make_texture("natural", size=160, seed=0)
        stack, _ = af.focus_stack(base, levels=9, focus=4, smax=3.2, noise_sigma=0, seed=0)
        fig, ax = plt.subplots(figsize=(8, 4))
        for op in af.OPERATORS:
            v = af.curve(stack, op)
            v = v / max(v.max(), 1e-9)
            ax.plot(range(9), v, marker="o", label=op)
        ax.set_xlabel("focus level (4 = sharp)")
        ax.set_ylabel("normalized FV")
        ax.set_title("Focus curves, natural texture, clean")
        ax.legend()
        fig.tight_layout()
        fig.savefig(p / "af_curves.png", dpi=150)
        plt.close(fig)


def write_summary():
    lines = ["# 3A bake-off 结果（自动生成）", ""]
    for name, path in (("AWB synthetic", OUT / "awb_synth" / "summary.json"),
                       ("AWB Gehler-Shi", OUT / "awb_gehler" / "summary.json"),
                       ("AWB Cube+", OUT / "awb_cube" / "summary.json"),
                       ("AWB NUS-8", OUT / "awb_nus8" / "summary.json"),
                       ("AE", OUT / "ae" / "summary.json"),
                       ("AF", OUT / "af" / "summary.json"),
                       ("AF HCI", OUT / "af_hci" / "summary.json"),
                       ("AF Real-MFF", OUT / "af_realmff" / "summary.json")):
        if not path.exists():
            lines.append(f"## {name}\n\nN/A（尚未运行）\n")
            continue
        obj = json.loads(path.read_text(encoding="utf-8"))
        lines.append(f"## {name}\n")
        if name.startswith("AWB"):
            if name == "AWB synthetic":
                for group in ("colour", "mono_card", "mono_no_ref"):
                    lines.append(f"### {group}\n")
                    lines.append(_md_table(
                        ["domain", "method", "n", "mean", "median", "tri-mean", "P95", "max"],
                        [[k.split(":")[1], k.split(":", 2)[2], v.get("n", 0), f"{v.get('mean', float('nan')):.3f}",
                          f"{v.get('median', float('nan')):.3f}", f"{v.get('tri_mean', float('nan')):.3f}",
                          f"{v.get('p95', float('nan')):.3f}", f"{v.get('max', float('nan')):.3f}"]
                         for k, v in obj.items() if k.startswith(group + ":")],
                    ))
                    lines.append("")
            else:
                lines.append(_md_table(
                    ["method", "n", "mean", "median", "tri-mean", "P95", "max"],
                    [[k, v["angle"].get("n", 0), f"{v['angle'].get('mean', float('nan')):.3f}",
                      f"{v['angle'].get('median', float('nan')):.3f}", f"{v['angle'].get('tri_mean', float('nan')):.3f}",
                      f"{v['angle'].get('p95', float('nan')):.3f}", f"{v['angle'].get('max', float('nan')):.3f}"]
                     for k, v in obj.items() if isinstance(v, dict) and "angle" in v],
                ))
                lines.append("")
        elif name == "AE":
            lines.append(_md_table(
                ["controller", "settle median", "settle P95", "OS median", "OS max", "SSE median", "clip max", "fails"],
                [[k, f"{v['settle_median']:.1f}", f"{v['settle_p95']:.1f}", f"{v['os_median']:.3f}",
                  f"{v['os_max']:.3f}", f"{v['sse_median']:.4f}", f"{v['clip_max']:.4f}",
                  ",".join(v["fail_settle"]) or "-"] for k, v in obj.items()],
            ))
            lines.append("")
        elif name == "AF HCI":
            lines.append(_md_table(
                ["operator", "ROIs", "peak err median", "worst", "unimodal", "PSR", "PN"],
                [[k, v["n_rois"], f"{v['peak_err_median']:.1f}", v["peak_err_worst"],
                  f"{v['unimodal_rate']:.2f}", f"{v['psr_median']:.2f}", f"{v['pn_median']:.2f}"]
                 for k, v in obj.items()],
            ))
            lines.append("")
        elif name == "AF Real-MFF":
            lines.append(_md_table(
                ["operator", "sets", "fusion beats both", "block win", "block margin", "global margin"],
                [[k, v["n_sets"], f"{v['fusion_beats_both_rate']:.2f}",
                  f"{v['block_win_rate_mean']:.2f}", f"{v['block_margin_mean']:.3f}",
                  f"{v['global_margin_median']:.3f}"] for k, v in obj.items()],
            ))
            lines.append("")
        else:
            lines.append(_md_table(
                ["operator@snr", "unimodal", "peak err median", "PSR median", "PN median", "n"],
                [[k, f"{v['unimodal_rate']:.2f}", f"{v['peak_err_median']:.1f}",
                  f"{v['psr_median']:.2f}", f"{v['pn_median']:.2f}", v["n"]]
                 for k, v in obj.items() if "@" in k],
            ))
            lines.append("")
    (OUT / "summary.md").write_text("\n".join(lines), encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description="3A bake-off runner")
    ap.add_argument("cmd", choices=["awb-synth", "awb-gehler", "awb-cube", "awb-nus8", "ae", "ae-bayer", "af", "af-hci", "af-realmff", "af-roi", "plots", "all"])
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--step", type=int, default=1)
    ap.add_argument("--downsample", type=int, default=2)
    ap.add_argument("--no-de", action="store_true", help="skip per-method DeltaE00 for a fast angle-only table")
    ap.add_argument("--camera", choices=["1D", "5D"], default=None)
    args = ap.parse_args(argv)
    if args.cmd in ("awb-synth", "all"):
        rows, summ = run_awb_synth()
        print(f"AWB synthetic: {len(rows)} rows")
    if args.cmd in ("awb-gehler", "all"):
        try:
            rows, summ = run_awb_gehler(limit=args.limit, step=args.step,
                                         downsample=args.downsample, camera=args.camera,
                                         compute_de=not args.no_de)
            print(f"AWB Gehler: {len(rows)} rows")
        except Exception as exc:
            print(f"AWB Gehler: N/A ({exc})")
    if args.cmd in ("awb-cube",):
        try:
            rows, summ = run_awb_cube(limit=args.limit, step=args.step, downsample=args.downsample)
            print(f"AWB Cube+: {len(rows)} rows")
        except Exception as exc:
            print(f"AWB Cube+: N/A ({exc})")
    if args.cmd in ("awb-nus8",):
        try:
            rows, summ = run_awb_nus8()
            print(f"AWB NUS-8: {len(rows)} rows")
        except Exception as exc:
            print(f"AWB NUS-8: N/A ({exc})")
    if args.cmd in ("ae", "all"):
        rows, summ = run_ae()
        print(f"AE: {len(rows)} sequences")
    if args.cmd in ("ae-bayer",):
        rows, summ = run_ae_bayer()
        print(f"AE Bayer: {len(rows)} rows gate={'PASS' if summ['gate_pass'] else 'FAIL'}")
    if args.cmd in ("af", "all"):
        rows, summ = run_af()
        print(f"AF: {len(rows)} rows")
    if args.cmd in ("af-hci",):
        rows, summ = run_af_hci()
        print(f"AF HCI: {len(rows)} rows")
    if args.cmd in ("af-realmff",):
        rows, summ = run_af_real_mff()
        print(f"AF Real-MFF: {len(rows)} rows")
    if args.cmd in ("af-roi",):
        rows, summ = run_af_roi()
        print(f"AF ROI: {len(rows)} rows gate={'PASS' if summ['gate_pass'] else 'FAIL'}")
    _plots()
    write_summary()
    print(f"results -> {OUT}")


if __name__ == "__main__":
    main()
