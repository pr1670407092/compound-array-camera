"""Stage-8 association benchmark driver: GNN, JPDA, GM-PHD and LMB-GNN."""

from __future__ import annotations

import argparse
import time
from pathlib import Path
from typing import Any

import numpy as np

from . import assoc
from .common import DATA_ROOT, save_json

METHOD_INFO = [
    (
        "gnn",
        "GNN-Kalman",
        "GNN",
        "CV Kalman + Hungarian assignment, gate 12 px, confirm 3 hits / delete 3 misses",
    ),
    (
        "jpda",
        "JPDA-Kalman",
        "JPDA",
        "Exact joint events for clusters up to 5x5 (GNN fallback), same Kalman/track management",
    ),
    (
        "gmphd",
        "GM-PHD",
        "PHD",
        "Linear-Gaussian PHD, birth at measurements (w=0.1), prune/merge/cap, extract w>0.5",
    ),
    (
        "lmb",
        "LMB-GNN",
        "LMB",
        "Single-hypothesis LMB approximation with GNN updates, birth r=0.2, extract r>0.5",
    ),
]
METHOD_KEYS = [m[0] for m in METHOD_INFO]

# validated categorical palette (bounded set: four methods, fixed order)
COLORS = ["#257de0", "#f47230", "#00b894", "#f2a600"]
INK = "#191919"
INK_2 = "#666666"
GRID = "#e7e7e7"
BASELINE = "#c2c2c2"
SURFACE = "#ffffff"


def run_method(key: str, scene: assoc.Scene) -> list[list[tuple[float, float, int]]]:
    """Run one tracker on one scene with the scene's clutter density."""
    clutter = assoc.CLUTTER_PER_FRAME / float(scene.width * scene.height)
    if key == "gnn":
        return assoc.run_gnn(scene.dets)
    if key == "jpda":
        return assoc.run_jpda(scene.dets, clutter=clutter)
    if key == "gmphd":
        return assoc.run_gmphd(scene.dets, clutter=clutter)
    if key == "lmb":
        return assoc.run_lmb(scene.dets, clutter=clutter)
    raise ValueError(f"unknown method {key}")


def run_benchmark(
    n_scenes: int = 20,
    n_frames: int = 50,
    n_targets: int = 20,
    seed0: int = 0,
) -> dict[str, Any]:
    """Generate scenes, run all four trackers, and score them."""
    t_start = time.perf_counter()
    scenes = [
        assoc.make_scene(seed0 + i, n_frames=n_frames, n_targets=n_targets)
        for i in range(n_scenes)
    ]

    per_scene: dict[str, list[dict[str, Any]]] = {key: [] for key in METHOD_KEYS}
    scene_purity: dict[str, list[float]] = {key: [] for key in METHOD_KEYS}
    scene_false: dict[str, list[int]] = {key: [] for key in METHOD_KEYS}
    runtime = {key: 0.0 for key in METHOD_KEYS}

    for scene_idx, scene in enumerate(scenes):
        for key in METHOD_KEYS:
            t0 = time.perf_counter()
            est = run_method(key, scene)
            runtime[key] += time.perf_counter() - t0
            metrics = assoc.evaluate_frames(est, scene.truth)
            per_scene[key].append(
                {
                    "scene": scene_idx,
                    "gospa": float(metrics.gospa),
                    "cardinality_error": float(metrics.cardinality_error),
                    "id_switches": int(metrics.id_switches),
                }
            )
            scene_purity[key].append(float(metrics.purity))
            scene_false[key].append(int(metrics.false_tracks))

    results: dict[str, dict[str, Any]] = {}
    for key in METHOD_KEYS:
        gospas = np.array([row["gospa"] for row in per_scene[key]], dtype=float)
        results[key] = {
            "gospa": float(gospas.mean()),
            "gospa_std": float(gospas.std(ddof=1)) if gospas.size > 1 else 0.0,
            "cardinality_error": float(
                np.mean([row["cardinality_error"] for row in per_scene[key]])
            ),
            "id_switches": int(sum(row["id_switches"] for row in per_scene[key])),
            "purity": float(np.mean(scene_purity[key])),
            "false_tracks": int(sum(scene_false[key])),
            "runtime_sec": float(runtime[key]),
        }

    ranked = sorted(METHOD_KEYS, key=lambda k: results[k]["gospa"])
    main, backup = ranked[0], ranked[1]
    labels = {key: label for key, label, _, _ in METHOD_INFO}
    selection = {
        "main": main,
        "backup": backup,
        "reason": (
            f"{labels[main]} has the lowest mean GOSPA "
            f"({results[main]['gospa']:.3f} px); {labels[backup]} is next "
            f"({results[backup]['gospa']:.3f} px) with runtime "
            f"{results[backup]['runtime_sec']:.2f} s vs "
            f"{results[main]['runtime_sec']:.2f} s."
        ),
    }

    return {
        "meta": {
            "n_scenes": n_scenes,
            "n_frames": n_frames,
            "n_targets": n_targets,
            "p_detect": assoc.P_DETECT,
            "clutter_per_frame": assoc.CLUTTER_PER_FRAME,
            "noise_sigma": assoc.NOISE_SIGMA,
            "seed_range": f"{seed0}-{seed0 + n_scenes - 1}",
            "seeds": [seed0 + i for i in range(n_scenes)],
            "image_size": [assoc.WIDTH, assoc.HEIGHT],
            "target_speed_px_frame": [assoc.MIN_SPEED, assoc.MAX_SPEED],
            "gospa": {
                "cutoff_px": assoc.GOSPA_CUTOFF,
                "p": assoc.GOSPA_P,
                "alpha": assoc.GOSPA_ALPHA,
            },
            "id_match_radius_px": assoc.ID_MATCH_RADIUS,
            "aggregation": (
                "gospa = mean of per-scene mean GOSPA; gospa_std = std of "
                "per-scene mean GOSPA; cardinality_error = mean per frame; "
                "id_switches and false_tracks are summed over scenes; purity "
                "is the mean of per-scene track purity; runtime is total "
                "tracker wall time over scenes"
            ),
        },
        "methods": [
            {"key": key, "label": label, "family": family, "description": desc}
            for key, label, family, desc in METHOD_INFO
        ],
        "results": results,
        "per_scene": per_scene,
        "selection": selection,
        "runtime_sec": float(time.perf_counter() - t_start),
    }


def _style_axes(ax) -> None:
    ax.set_facecolor(SURFACE)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(BASELINE)
    ax.tick_params(colors=INK_2, labelsize=8)
    ax.xaxis.label.set_color(INK_2)
    ax.yaxis.label.set_color(INK_2)
    ax.title.set_color(INK)


def _bar_panel(ax, keys, labels, values, errors, colors, fmt, xlabel, title) -> None:
    order = np.argsort(values)
    y = np.arange(len(keys))
    for pos, idx in enumerate(order):
        color = colors[keys[idx]]
        ax.barh(
            pos,
            values[idx],
            height=0.68,
            color=color,
            xerr=errors[idx] if errors is not None else None,
            error_kw={"ecolor": INK_2, "lw": 1.0, "capsize": 3} if errors is not None else None,
        )
        offset = (errors[idx] if errors is not None else 0.0)
        ax.text(
            values[idx] + offset + 0.02 * max(values) if max(values) > 0 else 0.02,
            pos,
            fmt(values[idx]),
            va="center",
            ha="left",
            fontsize=8,
            color=INK,
        )
    ax.set_yticks(y)
    ax.set_yticklabels([labels[keys[i]] for i in order])
    ax.set_xlabel(xlabel)
    ax.set_title(title, fontsize=10, loc="left")
    top = max(
        values[i] + (errors[i] if errors is not None else 0.0)
        for i in range(len(keys))
    )
    ax.set_xlim(0.0, top * 1.18 if top > 0 else 1.0)
    ax.grid(axis="x", color=GRID, lw=0.8)
    ax.set_axisbelow(True)


def _line_panel(
    ax,
    results,
    keys,
    labels,
    colors,
    value_key,
    ylabel,
    title,
    integer_y=False,
    symlog_y=False,
) -> None:
    from matplotlib.ticker import MaxNLocator

    for key in keys:
        rows = results["per_scene"][key]
        xs = [row["scene"] for row in rows]
        ys = [row[value_key] for row in rows]
        ax.plot(
            xs,
            ys,
            "-o",
            color=colors[key],
            lw=1.6,
            ms=4.5,
            label=labels[key],
        )
    ax.set_xlabel("scene index")
    ax.set_ylabel(ylabel)
    ax.set_title(title, fontsize=10, loc="left")
    ax.xaxis.set_major_locator(MaxNLocator(integer=True))
    if symlog_y:
        data_max = max(
            (
                row[value_key]
                for key in keys
                for row in results["per_scene"][key]
            ),
            default=0.0,
        )
        ticks = [
            t
            for t in (0, 1, 2, 3, 5, 10, 20, 50, 100, 200, 500, 1000)
            if t <= max(3.0, float(data_max))
        ]
        ax.set_yscale("symlog", linthresh=3.0, linscale=1.0)
        ax.set_yticks(ticks)
        ax.set_yticklabels([str(t) for t in ticks])
        ax.set_ylim(0.0, max(3.0, float(data_max)) * 1.15)
    elif integer_y:
        ax.yaxis.set_major_locator(MaxNLocator(integer=True))
    ax.grid(color=GRID, lw=0.8)
    ax.set_axisbelow(True)
    ax.legend(
        frameon=True,
        facecolor=SURFACE,
        edgecolor=GRID,
        framealpha=0.95,
        fontsize=8,
        labelcolor=INK_2,
    )


def make_figures(results: dict[str, Any], outdir: Path) -> list[Path]:
    """Write the three association benchmark figures."""
    import matplotlib

    matplotlib.use("Agg", force=True)
    import matplotlib.pyplot as plt

    outdir.mkdir(parents=True, exist_ok=True)
    keys = [m["key"] for m in results["methods"]]
    labels = {m["key"]: m["label"] for m in results["methods"]}
    colors = {key: COLORS[i] for i, key in enumerate(keys)}
    meta = results["meta"]
    written: list[Path] = []

    # GOSPA: mean + std across scenes, plus per-scene spread
    fig, axes = plt.subplots(
        1, 2, figsize=(12.4, 4.4), gridspec_kw={"width_ratios": [1.0, 1.45]}
    )
    _bar_panel(
        axes[0],
        keys,
        labels,
        [results["results"][k]["gospa"] for k in keys],
        [results["results"][k]["gospa_std"] for k in keys],
        colors,
        lambda v: f"{v:.2f}",
        "mean GOSPA (px), error bars = std over scenes",
        "Mean GOSPA (cutoff 20 px, lower is better)",
    )
    _line_panel(
        axes[1],
        results,
        keys,
        labels,
        colors,
        "gospa",
        "GOSPA (px)",
        f"Per-scene GOSPA ({meta['n_scenes']} scenes)",
    )
    fig.tight_layout()
    path = outdir / "assoc_gospa.png"
    fig.savefig(path, dpi=170, facecolor=SURFACE)
    plt.close(fig)
    written.append(path)

    # ID switches: total over scenes, plus per-scene detail
    fig, axes = plt.subplots(
        1, 2, figsize=(12.4, 4.4), gridspec_kw={"width_ratios": [1.0, 1.45]}
    )
    _bar_panel(
        axes[0],
        keys,
        labels,
        [results["results"][k]["id_switches"] for k in keys],
        None,
        colors,
        lambda v: f"{int(round(v))}",
        "ID switches (total over scenes)",
        "ID switches (lower is better)",
    )
    _line_panel(
        axes[1],
        results,
        keys,
        labels,
        colors,
        "id_switches",
        "ID switches",
        f"Per-scene ID switches ({meta['n_scenes']} scenes)",
        symlog_y=True,
    )
    fig.tight_layout()
    path = outdir / "assoc_idsw.png"
    fig.savefig(path, dpi=170, facecolor=SURFACE)
    plt.close(fig)
    written.append(path)

    # runtime: total tracker wall time
    fig, ax = plt.subplots(figsize=(7.4, 4.2))
    _bar_panel(
        ax,
        keys,
        labels,
        [results["results"][k]["runtime_sec"] for k in keys],
        None,
        colors,
        lambda v: f"{v:.2f} s",
        "tracker wall time (s)",
        f"Runtime ({meta['n_scenes']} x {meta['n_frames']} frames)",
    )
    fig.tight_layout()
    path = outdir / "assoc_runtime.png"
    fig.savefig(path, dpi=170, facecolor=SURFACE)
    plt.close(fig)
    written.append(path)
    return written


def main(argv: list[str] | None = None) -> dict[str, Any]:
    """CLI entry point; writes JSON and figures and returns the results."""
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--quick", action="store_true", help="3 scenes x 30 frames x 8 targets")
    ap.add_argument("--outdir", default=str(DATA_ROOT))
    ap.add_argument("--scenes", type=int, default=20)
    ap.add_argument("--frames", type=int, default=50)
    ap.add_argument("--targets", type=int, default=20)
    args = ap.parse_args(argv)
    if args.quick:
        args.scenes, args.frames, args.targets = 3, 30, 8

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    print(
        f"[assoc] {args.scenes} scenes x {args.frames} frames x "
        f"{args.targets} targets",
        flush=True,
    )
    results = run_benchmark(args.scenes, args.frames, args.targets)
    name = "assoc_results_quick.json" if args.quick else "assoc_results.json"
    save_json(outdir / name, results)
    make_figures(results, outdir)

    print(f"[assoc] results: {outdir / name}")
    for method in results["methods"]:
        key = method["key"]
        r = results["results"][key]
        print(
            f"  {method['label']:12s} GOSPA={r['gospa']:6.2f}+-{r['gospa_std']:5.2f} "
            f"card={r['cardinality_error']:5.2f} idsw={r['id_switches']:4d} "
            f"purity={r['purity']:.4f} false={r['false_tracks']:3d} "
            f"runtime={r['runtime_sec']:6.2f}s"
        )
    sel = results["selection"]
    print(f"[assoc] main={sel['main']} backup={sel['backup']}")
    print(f"[assoc] total {results['runtime_sec']:.1f}s")
    return results


if __name__ == "__main__":
    main()
