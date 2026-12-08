"""Stage-3 background-suppression benchmark driver.

Runs the five method families (seven keys: three IIR alphas) on the shared
trackbench synthetic sequences, calibrates thresholds on noise-only frames and
writes bg_results.json plus three figures.
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np

from trackbench import methods, run, synth

from . import bg
from .common import DATA_ROOT, DetectionAccum, save_json

FOCUS_SNRS = (4.0, 6.0)
OUT_ROOT = DATA_ROOT

SURFACE = "#ffffff"
INK = "#191919"
INK2 = "#666666"
GRID = "#e7e7e7"
AXIS = "#c2c2c2"
SERIES = [
    "#257de0", "#f47230", "#00b894", "#f2a600",
    "#ee7fac", "#008a17", "#6a4ce2",
]
SERIES_BY_KEY = {key: SERIES[i] for i, key in enumerate(bg.METHOD_KEYS)}
LABEL_BY_KEY = {m["key"]: m["label"] for m in bg.METHOD_INFO}


def _style_axis(ax: plt.Axes) -> None:
    ax.set_facecolor(SURFACE)
    ax.grid(True, color=GRID, linewidth=0.8, zorder=0)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(AXIS)
        ax.spines[side].set_linewidth(0.8)
    ax.tick_params(colors=INK2, labelsize=8)
    ax.xaxis.label.set_color(INK)
    ax.yaxis.label.set_color(INK)
    ax.title.set_color(INK)


def _run_sequence(
    seq: synth.Sequence,
    cal: dict[str, Any],
    snrs_registry: dict[str, dict[float, DetectionAccum]],
    rocs_registry: dict[str, dict[float, run.RocAccum]],
    runtime: dict[str, float],
) -> None:
    """Score, detect and accumulate one sequence for every method."""
    frames_f = seq.frames.astype(np.float32)
    start = synth.EVAL_START
    for key in bg.METHOD_KEYS:
        t0 = time.perf_counter()
        maps = bg.score_maps(key, frames_f, start=start)
        rec = cal["methods"][key]
        thr, floor, scale = rec["threshold"], rec["roc_floor"], rec["roc_scale"]
        for u, score in enumerate(maps):
            t = start + u
            dets = methods.detect_components(score, thr)
            snrs_registry[key][seq.snr].add(dets, seq.truth[t])
            tgt, false = methods.roc_observation_score(score, seq.truth[t], floor)
            rocs_registry[key][seq.snr].add(tgt - floor, false - floor, scale)
        runtime[key] += time.perf_counter() - t0


def _summaries(
    snrs: tuple[float, ...],
    accs: dict[str, dict[float, DetectionAccum]],
    rocs: dict[str, dict[float, run.RocAccum]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    detection: dict[str, Any] = {k: {} for k in bg.METHOD_KEYS}
    roc_out: dict[str, Any] = {k: {} for k in bg.METHOD_KEYS}
    for snr in snrs:
        caps = []
        for key in bg.METHOD_KEYS:
            acc = rocs[key][snr]
            fa = acc.fp / max(acc.n_frames, 1)
            caps.append(float(fa.max()) if fa.size else 0.0)
        cap = float(min(100.0, max(caps) if caps else 0.0))
        for key in bg.METHOD_KEYS:
            det = accs[key][snr].summary()
            acc = rocs[key][snr]
            n_frames = max(acc.n_frames, 1)
            n_truth = max(acc.n_truth, 1)
            fa_raw = acc.fp.astype(np.float64) / n_frames
            pd_raw = acc.tp.astype(np.float64) / n_truth
            det["pd_at_fa1"] = (
                float(pd_raw[fa_raw <= 1.0].max()) if np.any(fa_raw <= 1.0) else 0.0
            )
            detection[key][f"{snr:g}"] = det
            roc_out[key][f"{snr:g}"] = {
                "auc": run._auc_raw(acc, cap),
                "cap_fa_per_frame": cap,
            }
    return detection, roc_out


def _select(
    detection: dict[str, Any],
    roc: dict[str, Any],
    focus: tuple[float, ...] = FOCUS_SNRS,
) -> dict[str, Any]:
    """Rank by mean AUC at the focus SNRs; tie-break by mean Pd@FA1."""
    rows: list[tuple[float, float, str]] = []
    for key in bg.METHOD_KEYS:
        aucs, pds = [], []
        for snr in focus:
            tag = f"{snr:g}"
            if tag in roc.get(key, {}):
                aucs.append(roc[key][tag]["auc"])
                pds.append(detection[key][tag].get("pd_at_fa1", 0.0))
        if aucs:
            rows.append((float(np.mean(aucs)), float(np.mean(pds)), key))
    rows.sort(key=lambda r: (-r[0], -r[1], r[2]))
    if not rows:
        return {"main": None, "backup": None, "reason": "no ROC data"}
    main = rows[0]
    backup = rows[1] if len(rows) > 1 else rows[0]
    reason = (
        "ranked by mean ROC AUC over SNR 4 and 6 (available focus SNRs), "
        "tie-break mean Pd at FA<=1/frame; "
        f"main {main[2]} (AUC={main[0]:.3f}), "
        f"backup {backup[2]} (AUC={backup[0]:.3f})"
    )
    ranking = [
        {"key": key, "mean_auc": auc, "mean_pd_at_fa1": pd}
        for auc, pd, key in rows
    ]
    return {"main": main[2], "backup": backup[2], "reason": reason, "ranking": ranking}


def _figure_metric(
    results: dict[str, Any],
    outdir: Path,
    metric: str,
    ylabel: str,
    fname: str,
    title: str,
) -> None:
    snrs = results["meta"]["snrs"]
    src = results["roc"] if metric == "auc" else results["detection"]
    fig, ax = plt.subplots(figsize=(7.4, 4.3), dpi=150)
    _style_axis(ax)
    for m in results["methods"]:
        key = m["key"]
        ys = [src[key][f"{s:g}"][metric] for s in snrs]
        ax.plot(
            snrs, ys, color=SERIES_BY_KEY[key], linewidth=2.0,
            marker="o", markersize=5, label=m["label"], zorder=3,
        )
    ax.set_xlabel("SNR (peak / clutter sigma)")
    ax.set_ylabel(ylabel)
    ax.set_title(title, fontsize=10, loc="left")
    ax.set_ylim(-0.02, 1.05)
    ax.set_xticks(snrs)
    ax.legend(
        frameon=False, fontsize=7.5, ncol=2, loc="lower right",
        labelcolor=INK, handlelength=2.2, columnspacing=1.0,
    )
    fig.tight_layout()
    fig.savefig(outdir / fname, facecolor=SURFACE)
    plt.close(fig)


def _figure_runtime(results: dict[str, Any], outdir: Path) -> None:
    items = sorted(results["runtime_sec"].items(), key=lambda kv: kv[1])
    labels = [LABEL_BY_KEY[key] for key, _ in items]
    vals = [max(float(v), 1e-3) for _, v in items]
    colors = [SERIES_BY_KEY[key] for key, _ in items]
    fig, ax = plt.subplots(figsize=(7.4, 4.0), dpi=150)
    _style_axis(ax)
    ax.grid(True, axis="x", color=GRID, linewidth=0.8, zorder=0)
    ax.grid(False, axis="y")
    bars = ax.barh(labels, vals, color=colors, height=0.62, zorder=3)
    for bar, v in zip(bars, vals):
        ax.text(
            v * 1.06, bar.get_y() + bar.get_height() / 2,
            f"{v:.2f}s", va="center", fontsize=7.5, color=INK2,
        )
    if max(vals) / min(vals) > 20.0:
        ax.set_xscale("log")
        ax.set_xlabel("runtime per method (s, log scale, all sequences)")
    else:
        ax.set_xlim(0.0, max(vals) * 1.18)
        ax.set_xlabel("runtime per method (s, all sequences)")
    ax.set_title("Runtime", fontsize=10, loc="left")
    ax.tick_params(axis="y", colors=INK)
    fig.tight_layout()
    fig.savefig(outdir / "bg_runtime.png", facecolor=SURFACE)
    plt.close(fig)


def _make_figures(results: dict[str, Any], outdir: Path) -> None:
    _figure_metric(
        results, outdir, "pd", "Pd", "bg_pd_vs_snr.png",
        "Detection probability vs SNR",
    )
    _figure_metric(
        results, outdir, "auc", "AUC (FA <= cap)", "bg_auc_vs_snr.png",
        "ROC AUC vs SNR",
    )
    _figure_runtime(results, outdir)


def main(argv: list[str] | None = None) -> dict[str, Any]:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--outdir", default=str(OUT_ROOT))
    ap.add_argument("--snrs", default=",".join(f"{s:g}" for s in synth.SNRS))
    ap.add_argument("--seeds", default=",".join(str(s) for s in synth.SEEDS))
    ap.add_argument("--frames", type=int, default=24)
    ap.add_argument("--quick", action="store_true", help="smoke run: 1 bg, seed 0, SNR 4, 16 frames")
    args = ap.parse_args(argv)
    if args.quick:
        args.snrs, args.seeds, args.frames = "4", "0", 16

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    snrs = tuple(float(x) for x in args.snrs.split(",") if x)
    seeds = tuple(int(x) for x in args.seeds.split(",") if x)
    t_start = time.perf_counter()

    print("[bg] loading backgrounds ...", flush=True)
    backgrounds = synth.load_backgrounds(n=1 if args.quick else 4)
    params = synth.SensorParams()

    print("[bg] calibrating thresholds on 20 noise-only frames ...", flush=True)
    calibration: dict[str, Any] = {}
    noise_sigma: dict[str, float] = {}
    for b in backgrounds:
        noise, _ = synth.make_noise_frames(
            b, n_frames=20, seed=synth.CAL_SEED, params=params
        )
        calibration[b.name] = bg.calibrate_background(b.name, noise)
        noise_sigma[b.name] = synth.estimate_noise_sigma(b, params)
        c = calibration[b.name]["methods"]
        print(
            f"  {b.name}: sigma={noise_sigma[b.name]:.1f} LSB "
            f"thr_diff={c['frame_diff']['threshold']:.1f} "
            f"thr_med={c['temporal_median']['threshold']:.1f} "
            f"thr_vibe={c['vibe']['threshold']:.2f}",
            flush=True,
        )

    accs = {k: {s: DetectionAccum() for s in snrs} for k in bg.METHOD_KEYS}
    rocs = {k: {s: run.RocAccum() for s in snrs} for k in bg.METHOD_KEYS}
    runtime = {k: 0.0 for k in bg.METHOD_KEYS}

    print("[bg] running sequences ...", flush=True)
    t0 = time.perf_counter()
    n_seq = 0
    t_seq0 = time.perf_counter()
    for snr in snrs:
        for seed in seeds:
            for b in backgrounds:
                seq = synth.make_sequence(
                    b, snr, seed, n_frames=args.frames, params=params,
                    noise_sigma=noise_sigma[b.name],
                )
                _run_sequence(seq, calibration[b.name], accs, rocs, runtime)
                n_seq += 1
                if n_seq % 4 == 0:
                    print(
                        f"  {n_seq} sequences ({time.perf_counter() - t_seq0:.1f}s)",
                        flush=True,
                    )
    print(f"[bg] {n_seq} sequences in {time.perf_counter() - t0:.1f}s", flush=True)

    detection, roc_out = _summaries(snrs, accs, rocs)
    selection = _select(detection, roc_out)
    h, w = backgrounds[0].image.shape
    results: dict[str, Any] = {
        "meta": {
            "backgrounds": [b.name for b in backgrounds],
            "snrs": list(snrs),
            "seeds": list(seeds),
            "n_frames": args.frames,
            "eval_start": synth.EVAL_START,
            "pfa": bg.PFA,
            "note": (
                "thresholds calibrated only on 20 noise-only frames per background "
                "at per-pixel Pfa=1e-5; no target truth used. ROC scores are shifted "
                "by the 90th-percentile floor and scaled by (threshold-floor), so "
                "the calibrated operating point sits at 1.0 on the shared ROC grid."
            ),
            "match_radius_px": 2.0,
            "quick": bool(args.quick),
        },
        "methods": bg.METHOD_INFO,
        "calibration": calibration,
        "detection": detection,
        "roc": roc_out,
        "runtime_sec": {k: round(float(v), 3) for k, v in runtime.items()},
        "memory_bytes": bg.memory_bytes(h, w),
        "selection": selection,
    }
    fname = "bg_results_quick.json" if args.quick else "bg_results.json"
    save_json(outdir / fname, results)

    _make_figures(results, outdir)
    print(
        f"[bg] main={selection['main']} backup={selection['backup']} "
        f"total={time.perf_counter() - t_start:.1f}s -> {outdir / fname}",
        flush=True,
    )
    return results


if __name__ == "__main__":
    main()
