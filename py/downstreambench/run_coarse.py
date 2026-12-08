"""Stage-4 coarse detection / ROI benchmark driver.

Every detector runs on the registered frame difference
(``trackbench.methods.frame_diff_score`` with ``estimate_shifts``), so the
comparison isolates the coarse detector from the background method.
"""

from __future__ import annotations

import argparse
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np

from trackbench import methods as tb_methods
from trackbench import synth

from . import coarse, common

OUT_NAME = "coarse_results.json"
QUICK_NAME = "coarse_results_quick.json"
CAL_FRAMES = 20
MATCH_RADIUS = 2.0
ROI_BUDGET_CAP = 100.0


def build_diffs(frames: np.ndarray, start: int) -> dict[int, np.ndarray]:
    """Registered frame differences for ``t >= start`` keyed by frame index."""
    f = np.asarray(frames, dtype=np.float32)
    shifts = tb_methods.estimate_shifts(f)
    return {
        t: tb_methods.frame_diff_score(f, t, shifts)[0]
        for t in range(max(1, start), len(f))
    }


def calibrate_background(bg: synth.Background, params: synth.SensorParams) -> dict[str, Any]:
    """Thresholds from 20 noise-only frames of one background."""
    frames, _ = synth.make_noise_frames(
        bg, n_frames=CAL_FRAMES, seed=synth.CAL_SEED, params=params
    )
    diffs = build_diffs(frames, start=1)
    cal = coarse.calibrate(list(diffs.values()))
    cal["n_noise_frames"] = CAL_FRAMES
    return cal


@dataclass
class PointAccum:
    """Operating-point Pd / FA / ROI accounting over frames."""

    tp: int = 0
    n_truth: int = 0
    fa: int = 0
    n_frames: int = 0
    n_roi: int = 0
    frac_sum: float = 0.0

    def add(self, dets, truth, shape: tuple[int, int]) -> None:
        matches, fa, _ = common.match_frame(dets, truth, radius=MATCH_RADIUS)
        n_roi = len(common.det_array(dets))
        self.tp += len(matches)
        self.n_truth += len(truth)
        self.fa += fa
        self.n_frames += 1
        self.n_roi += n_roi
        self.frac_sum += coarse.roi_fraction(n_roi, shape)

    def summary(self) -> dict[str, float | None]:
        frac = self.frac_sum / self.n_frames if self.n_frames else 0.0
        return {
            "pd": self.tp / self.n_truth if self.n_truth else 0.0,
            "fa_per_frame": self.fa / self.n_frames if self.n_frames else 0.0,
            "roi_per_frame": self.n_roi / self.n_frames if self.n_frames else 0.0,
            "roi_fraction": float(min(1.0, frac)),
            "data_reduction": float(1.0 / frac) if frac > 0 else None,
        }


@dataclass
class BudgetAccum:
    """Recall and ROI cost of a fixed ROI/frame budget."""

    tp: int = 0
    n_truth: int = 0
    n_frames: int = 0
    n_roi: int = 0
    frac_sum: float = 0.0

    def add(self, roi, truth, shape: tuple[int, int]) -> None:
        matches, _, _ = common.match_frame(roi, truth, radius=MATCH_RADIUS)
        n_roi = len(common.det_array(roi))
        self.tp += len(matches)
        self.n_truth += len(truth)
        self.n_frames += 1
        self.n_roi += n_roi
        self.frac_sum += coarse.roi_fraction(n_roi, shape)

    def summary(self) -> dict[str, float | None]:
        frac = self.frac_sum / self.n_frames if self.n_frames else 0.0
        return {
            "pd": self.tp / self.n_truth if self.n_truth else 0.0,
            "roi_per_frame": self.n_roi / self.n_frames if self.n_frames else 0.0,
            "roi_fraction": float(min(1.0, frac)),
            "data_reduction": float(1.0 / frac) if frac > 0 else None,
        }


def pooled_operating_point(
    point: dict[str, dict[float, PointAccum]],
    keys: tuple[str, ...],
) -> dict[str, dict[str, float | None]]:
    """Truth-weighted pooled Pd/FA/ROI at the calibrated operating point."""
    out: dict[str, dict[str, float | None]] = {}
    for key in keys:
        tp = sum(a.tp for a in point[key].values())
        n_truth = sum(a.n_truth for a in point[key].values())
        fa = sum(a.fa for a in point[key].values())
        frames = sum(a.n_frames for a in point[key].values())
        roi = sum(a.n_roi for a in point[key].values())
        frac = sum(a.frac_sum for a in point[key].values()) / frames if frames else 0.0
        frac = float(min(1.0, frac))
        out[key] = {
            "pd": tp / n_truth if n_truth else 0.0,
            "fa_per_frame": fa / frames if frames else 0.0,
            "roi_per_frame": roi / frames if frames else 0.0,
            "roi_fraction": frac,
            "data_reduction": float(1.0 / frac) if frac > 0 else None,
        }
    return out


def choose_methods(
    pooled: dict[str, dict[str, float | None]],
    keys: tuple[str, ...],
) -> dict[str, Any]:
    """Highest pooled Pd at <=100 ROI/frame; tie-break lower FA/frame."""
    order = sorted(keys, key=lambda k: (-float(pooled[k]["pd"]), float(pooled[k]["fa_per_frame"])))
    eligible = [k for k in order if float(pooled[k]["roi_per_frame"]) <= ROI_BUDGET_CAP]
    if eligible:
        main = eligible[0]
        backup = eligible[1] if len(eligible) > 1 else None
        reason = (
            f"{main}: highest pooled Pd={pooled[main]['pd']:.3f} among methods with "
            f"{pooled[main]['roi_per_frame']:.1f} <= {ROI_BUDGET_CAP:g} ROI/frame "
            f"(FA/frame={pooled[main]['fa_per_frame']:.2f}); "
            + (
                f"backup {backup} Pd={pooled[backup]['pd']:.3f} at "
                f"{pooled[backup]['roi_per_frame']:.1f} ROI/frame"
                if backup
                else "no second method met the ROI cap"
            )
        )
    else:
        main = order[0]
        backup = order[1] if len(order) > 1 else None
        reason = (
            f"no method met the {ROI_BUDGET_CAP:g} ROI/frame cap; "
            f"falling back to the highest pooled Pd ({main}, "
            f"{pooled[main]['roi_per_frame']:.1f} ROI/frame)"
        )
    return {"main": main, "backup": backup, "reason": reason}


def make_figures(results: dict[str, Any], outdir: Path, quick: bool) -> None:
    """Recall-vs-ROI curves and the operating-point summary bars."""
    keys = [m["key"] for m in results["methods"]]
    labels = {m["key"]: m["label"] for m in results["methods"]}
    colors = plt.get_cmap("tab10")
    palette = {k: colors(i % 10) for i, k in enumerate(keys)}
    pooled = results["meta"]["operating_point_pooled"]
    title_note = " (quick)" if quick else ""

    fig, ax = plt.subplots(figsize=(7.6, 5.0))
    for key in keys:
        rows = results["budget"][key]
        budgets = sorted(int(b) for b in rows)
        xs = [max(float(rows[str(b)]["roi_per_frame"]), 0.1) for b in budgets]
        ys = [float(rows[str(b)]["pd"]) for b in budgets]
        ax.plot(xs, ys, "-o", ms=4, lw=1.6, color=palette[key], label=labels[key])
        ax.plot(
            [max(float(pooled[key]["roi_per_frame"]), 0.1)],
            [float(pooled[key]["pd"])],
            marker="*",
            ms=13,
            mec="k",
            mew=0.5,
            color=palette[key],
            linestyle="none",
        )
    ax.axvline(ROI_BUDGET_CAP, color="grey", ls="--", lw=1.0)
    ax.text(ROI_BUDGET_CAP * 1.08, 0.03, "100 ROI/frame cap", color="grey", fontsize=8)
    ax.set_xscale("log")
    ax.set_xlabel("ROI per frame (log scale)")
    ax.set_ylabel("recall / Pd (truth within 2 px)")
    ax.set_ylim(-0.02, 1.02)
    ax.grid(True, which="both", alpha=0.25)
    ax.set_title(f"Coarse detection: recall vs ROI budget{title_note}")
    ax.legend(fontsize=7.5, loc="lower right", title="stars = operating point", title_fontsize=8)
    fig.tight_layout()
    fig.savefig(outdir / "coarse_recall_vs_roi.png", dpi=140)
    plt.close(fig)

    fig, axes = plt.subplots(1, 2, figsize=(11.0, 4.3))
    xs = np.arange(len(keys))
    pds = [float(pooled[k]["pd"]) for k in keys]
    fracs = [100.0 * float(pooled[k]["roi_fraction"]) for k in keys]
    axes[0].bar(xs, pds, color=[palette[k] for k in keys])
    axes[0].set_ylim(0.0, 1.05)
    axes[0].set_ylabel("Pd (truth within 2 px)")
    axes[0].set_title("Detection probability at operating point")
    axes[1].bar(xs, fracs, color=[palette[k] for k in keys])
    axes[1].set_ylabel("ROI pixel fraction (%)")
    axes[1].set_title("ROI pixel cost at operating point")
    for ax, vals in ((axes[0], pds), (axes[1], fracs)):
        for x, v in zip(xs, vals):
            ax.text(x, v + 0.02 * max(vals + [1.0]), f"{v:.3f}", ha="center", va="bottom", fontsize=7)
        ax.set_xticks(xs)
        ax.set_xticklabels(keys, rotation=30, ha="right", fontsize=8)
        ax.grid(True, axis="y", alpha=0.25)
    fig.suptitle(f"Coarse detector summary{title_note}")
    fig.tight_layout()
    fig.savefig(outdir / "coarse_summary.png", dpi=140)
    plt.close(fig)


def main(argv: list[str] | None = None) -> dict[str, Any]:
    ap = argparse.ArgumentParser(prog="downstreambench.run_coarse", description=__doc__)
    ap.add_argument("--quick", action="store_true", help="1 background, seed 0, SNR 4, 16 frames")
    ap.add_argument("--outdir", default=str(common.DATA_ROOT))
    ap.add_argument("--snrs", default=",".join(f"{s:g}" for s in synth.SNRS))
    ap.add_argument("--seeds", default=",".join(str(s) for s in synth.SEEDS))
    ap.add_argument("--frames", type=int, default=24)
    args = ap.parse_args(argv)
    if args.quick:
        args.snrs = "4"
        args.seeds = "0"
        args.frames = 16

    snrs = tuple(float(x) for x in args.snrs.split(",") if x)
    seeds = tuple(int(x) for x in args.seeds.split(",") if x)
    frames = int(args.frames)
    if frames <= synth.EVAL_START + 1:
        raise SystemExit(f"--frames must exceed EVAL_START={synth.EVAL_START}")

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    t_start = time.perf_counter()
    timings: dict[str, float] = {}

    print("[coarse] loading backgrounds ...", flush=True)
    t0 = time.perf_counter()
    backgrounds = synth.load_backgrounds(n=1 if args.quick else 4)
    params = synth.SensorParams()
    timings["load_backgrounds"] = time.perf_counter() - t0

    print("[coarse] calibrating on noise-only frames ...", flush=True)
    t0 = time.perf_counter()
    noise_sigma: dict[str, float] = {}
    calibration: dict[str, dict[str, Any]] = {}
    for bg in backgrounds:
        noise_sigma[bg.name] = synth.estimate_noise_sigma(bg, params)
        cal = calibrate_background(bg, params)
        cal["background"] = bg.name
        cal["noise_sigma_lsb"] = float(noise_sigma[bg.name])
        calibration[bg.name] = cal
        print(
            f"  {bg.name}: sigma={noise_sigma[bg.name]:.1f} LSB "
            f"thr_global={cal['thresholds']['global']['thr']:.1f} "
            f"thr_matched={cal['thresholds']['matched']['thr']:.1f} "
            f"thr_ca_cfar={cal['thresholds']['ca_cfar']['thr']:.2f}",
            flush=True,
        )
    timings["calibration"] = time.perf_counter() - t0

    keys = coarse.METHOD_KEYS
    point: dict[str, dict[float, PointAccum]] = {
        key: {snr: PointAccum() for snr in snrs} for key in keys
    }
    budget_acc: dict[str, dict[int, BudgetAccum]] = {
        key: {b: BudgetAccum() for b in coarse.BUDGETS} for key in keys
    }
    runtime = {key: 0.0 for key in keys}
    budget_runtime = {key: 0.0 for key in keys}
    n_sequences = 0
    n_eval_frames = 0

    print("[coarse] running sequences ...", flush=True)
    t0 = time.perf_counter()
    for snr in snrs:
        for seed in seeds:
            for bg in backgrounds:
                seq = synth.make_sequence(
                    bg,
                    snr,
                    seed,
                    n_frames=frames,
                    params=params,
                    noise_sigma=noise_sigma[bg.name],
                )
                diffs = build_diffs(seq.frames, start=synth.EVAL_START)
                th = calibration[bg.name]["thresholds"]
                shape = seq.frames.shape[1:]
                for t in range(synth.EVAL_START, frames):
                    diff = diffs[t]
                    truth = seq.truth[t]
                    diff_cands: np.ndarray | None = None
                    for key in keys:
                        t_key = time.perf_counter()
                        score = coarse.method_score(key, diff)
                        dets = coarse.detect(key, score, th[key])
                        runtime[key] += time.perf_counter() - t_key
                        point[key][snr].add(dets, truth, shape)
                        t_key = time.perf_counter()
                        if key in ("global", "localmax"):
                            if diff_cands is None:
                                diff_cands = coarse.local_max_candidates(diff)
                            cands = diff_cands
                        else:
                            cands = coarse.budget_candidates(key, score, th[key])
                        budget_runtime[key] += time.perf_counter() - t_key
                        for b in coarse.BUDGETS:
                            budget_acc[key][b].add(cands[:b], truth, shape)
                    n_eval_frames += 1
                n_sequences += 1
                if n_sequences % 4 == 0:
                    print(
                        f"  {n_sequences} sequences ({time.perf_counter() - t0:.1f}s)",
                        flush=True,
                    )
    timings["sequences"] = time.perf_counter() - t0

    detection = {
        key: {
            f"{snr:g}": point[key][snr].summary()
            for snr in snrs
        }
        for key in keys
    }
    budget = {
        key: {str(b): budget_acc[key][b].summary() for b in coarse.BUDGETS}
        for key in keys
    }
    pooled = pooled_operating_point(point, keys)
    selection = choose_methods(pooled, keys)

    results: dict[str, Any] = {
        "meta": {
            "quick": bool(args.quick),
            "n_backgrounds": len(backgrounds),
            "backgrounds": [bg.name for bg in backgrounds],
            "noise_sigma_lsb": noise_sigma,
            "snrs": list(snrs),
            "seeds": list(seeds),
            "n_frames": frames,
            "eval_start": synth.EVAL_START,
            "eval_frames_per_sequence": frames - synth.EVAL_START,
            "n_sequences": n_sequences,
            "n_eval_frames": n_eval_frames,
            "input": "registered frame difference (frame_diff_score + estimate_shifts)",
            "pfa": {
                "operating": coarse.PFA,
                "dual_low": coarse.PFA_LOW,
                "dual_high": coarse.PFA_HIGH,
            },
            "roi_size": coarse.ROI_SIZE,
            "budgets": list(coarse.BUDGETS),
            "match_radius_px": MATCH_RADIUS,
            "cfar": {
                "window": coarse.CFAR_SIZE,
                "guard": coarse.CFAR_GUARD,
                "os_percentile": coarse.OS_PERCENTILE,
                "eps": coarse.CFAR_EPS,
            },
            "operating_point_pooled": pooled,
            "budget_runtime_sec": {key: float(v) for key, v in budget_runtime.items()},
            "timings_sec": timings,
            "note": (
                "thresholds calibrated on 20 noise-only frames per background at the "
                "stated Pfa; evals use truth only for scoring. runtime_sec times the "
                "operating-point score map + ROI extraction; budget sweep time is "
                "reported separately in budget_runtime_sec."
            ),
        },
        "methods": [
            {"key": k, "label": lab, "family": fam, "description": desc}
            for k, lab, fam, desc in coarse.METHOD_INFO
        ],
        "detection": detection,
        "budget": budget,
        "calibration": calibration,
        "runtime_sec": {key: float(v) for key, v in runtime.items()},
        "selection": selection,
    }
    name = QUICK_NAME if args.quick else OUT_NAME
    common.save_json(outdir / name, results)
    make_figures(results, outdir, quick=bool(args.quick))
    results["meta"]["wall_time_sec"] = time.perf_counter() - t_start
    common.save_json(outdir / name, results)

    print("[coarse] summary (pooled operating point)")
    for key in keys:
        p = pooled[key]
        print(
            f"  {key:10s} Pd={p['pd']:.3f} FA/frame={p['fa_per_frame']:.2f} "
            f"ROI/frame={p['roi_per_frame']:.1f} runtime={runtime[key]:.1f}s"
        )
    print(
        f"  selection: main={selection['main']} backup={selection['backup']}\n"
        f"  wrote {outdir / name} in {results['meta']['wall_time_sec']:.1f}s"
    )
    return results


if __name__ == "__main__":
    main()
