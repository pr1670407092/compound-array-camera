"""End-to-end benchmark driver for the eight faint-target detection methods."""

from __future__ import annotations

import argparse
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from . import methods, synth, track

OUT_ROOT = synth.PROJECT / "py" / "data" / "trackbench"
DESIGN_PATH = synth.PROJECT / "design" / "track_results.md"

METHOD_INFO = [
    ("raw_thresh", "raw_thresh", "pixel", "Global threshold on the raw 12-bit frame"),
    ("tophat", "tophat", "morphology", "9x9 grey-opening top-hat"),
    ("temporal_median", "temporal_median", "temporal", "Causal 9-frame temporal median subtraction"),
    ("frame_diff", "frame_diff", "temporal", "Globally registered frame difference"),
    ("matched", "matched", "filter", "Zero-mean Gaussian matched filter, sigma=1.0"),
    ("coarse_roi_fine", "coarse_roi_fine", "two-stage", "Top-hat Pfa 1e-2 / 32x32 ROI / matched Pfa 1e-4"),
    ("tbd_dp", "tbd_dp", "track-before-detect", "DP-TBD, 5 frames, 9 integer velocity hypotheses"),
    ("compressed_tophat", "compressed_tophat", "compression", "JPEG 2000 12-bit 4:1 (5.333:1 uint16) + top-hat"),
]
METHOD_KEYS = [m[0] for m in METHOD_INFO]
ROC_GRID = np.geomspace(0.02, 20.0, 200)


@dataclass
class MethodFrame:
    detections: list[methods.Detection]
    roc_target: np.ndarray
    roc_false: np.ndarray
    stage_counts: dict[str, int] = field(default_factory=dict)


@dataclass
class Context:
    seq: synth.Sequence
    frames_f: np.ndarray
    tophat: np.ndarray
    tophat_pos: np.ndarray
    matched: np.ndarray
    shifts: list[tuple[float, float]]
    compressed: dict[int, np.ndarray] | None
    compression: dict[str, Any] | None


def build_context(seq: synth.Sequence, with_compressed: bool = True) -> Context:
    frames_f = seq.frames.astype(np.float32)
    tophat = np.stack([methods.tophat_score(f) for f in frames_f])
    matched = np.stack([methods.matched_score(f) for f in frames_f])
    shifts = methods.estimate_shifts(frames_f)
    compressed: dict[int, np.ndarray] | None = None
    comp_stats: dict[str, Any] | None = None
    if with_compressed:
        compressed = {}
        total_bytes = 0
        total_mse = 0.0
        count = 0
        for t in range(synth.EVAL_START, len(frames_f)):
            dec, nbytes = methods.compress_roundtrip(seq.frames[t])
            compressed[t] = methods.tophat_score(dec)
            total_bytes += nbytes
            total_mse += float(np.sum((dec - frames_f[t]) ** 2))
            count += dec.size
        raw_bytes = (len(frames_f) - synth.EVAL_START) * seq.frames.shape[1] * seq.frames.shape[2] * 1.5
        rmse = float(np.sqrt(total_mse / max(count, 1)))
        comp_stats = {
            "compressed_bytes": int(total_bytes),
            "raw_12bit_bytes": int(raw_bytes),
            "ratio_vs_12bit": float(raw_bytes / total_bytes) if total_bytes else None,
            "ratio_vs_uint16": float(raw_bytes * (16.0 / 12.0) / total_bytes) if total_bytes else None,
            "psnr_12bit_db": float(20.0 * np.log10(4095.0 / rmse)) if rmse > 0 else None,
            "rmse_lsb": rmse,
            "bits_per_12bit_sample": float(12.0 * total_bytes / raw_bytes) if raw_bytes else None,
        }
    return Context(
        seq=seq,
        frames_f=frames_f,
        tophat=tophat,
        tophat_pos=np.maximum(tophat, 0.0),
        matched=matched,
        shifts=shifts,
        compressed=compressed,
        compression=comp_stats,
    )


# ---------------------------------------------------------------------------
# calibration


def calibrate_background(
    bg: synth.Background,
    noise_frames: np.ndarray,
    params: synth.SensorParams,
) -> dict[str, Any]:
    """Thresholds calibrated only on noise-only frames, per background."""
    frames_f = noise_frames.astype(np.float32)
    n = len(frames_f)
    tophat = np.stack([methods.tophat_score(f) for f in frames_f])
    matched = np.stack([methods.matched_score(f) for f in frames_f])
    raw_vals = frames_f[synth.EVAL_START:].ravel()
    top_vals = tophat[synth.EVAL_START:].ravel()
    mat_vals = matched[synth.EVAL_START:].ravel()

    shifts = methods.estimate_shifts(frames_f)
    tm: list[np.ndarray] = []
    df: list[np.ndarray] = []
    dp: list[np.ndarray] = []
    for t in range(synth.EVAL_START, n):
        tm.append(methods.temporal_median_score(frames_f, t))
        df.append(methods.frame_diff_score(frames_f, t, shifts)[0])
        dp.append(methods.dp_tbd_score(tophat, t))
    tm_vals = np.stack(tm).ravel()
    df_vals = np.stack(df).ravel()
    dp_vals = np.stack(dp).ravel()

    thr_raw = methods.quantile_threshold(raw_vals, methods.PFA_DETECT)
    thr_top = methods.quantile_threshold(top_vals, methods.PFA_DETECT)
    thr_tm = methods.quantile_threshold(tm_vals, methods.PFA_DETECT)
    thr_df = methods.quantile_threshold(df_vals, methods.PFA_DETECT)
    thr_match = methods.quantile_threshold(mat_vals, methods.PFA_DETECT)
    thr_dp = methods.quantile_threshold(dp_vals, methods.PFA_DETECT)

    thr_c1 = methods.quantile_threshold(top_vals, methods.PFA_COARSE_STAGE1)
    roi_scores: list[np.ndarray] = []
    for t in range(synth.EVAL_START, n):
        _, _, _, _, ss = methods.coarse_roi_frame(tophat[t], matched[t], thr_c1, -np.inf)
        if ss.size:
            roi_scores.append(ss)
    roi_all = np.concatenate(roi_scores) if roi_scores else np.empty(0, dtype=np.float32)
    thr_c2 = methods.quantile_threshold(roi_all, methods.PFA_COARSE_STAGE2) if roi_all.size else 0.0

    comp_maps: dict[int, np.ndarray] = {}
    comp_bytes = 0
    comp_mse = 0.0
    comp_count = 0
    comp_ok = True
    try:
        for t in range(synth.EVAL_START, n):
            dec, nb = methods.compress_roundtrip(noise_frames[t])
            comp_maps[t] = methods.tophat_score(dec)
            comp_bytes += nb
            comp_mse += float(np.sum((dec - frames_f[t]) ** 2))
            comp_count += dec.size
    except Exception as exc:  # pragma: no cover - depends on Pillow build
        comp_ok = False
        comp_err = f"{type(exc).__name__}: {exc}"
    if comp_ok:
        comp_vals = np.concatenate([m.ravel() for m in comp_maps.values()])
        thr_comp = methods.quantile_threshold(comp_vals, methods.PFA_DETECT)
        rmse = float(np.sqrt(comp_mse / max(comp_count, 1)))
        raw_bytes = (n - synth.EVAL_START) * noise_frames.shape[1] * noise_frames.shape[2] * 1.5
        comp_stats = {
            "ratio_vs_12bit": float(raw_bytes / comp_bytes) if comp_bytes else None,
            "ratio_vs_uint16": float(raw_bytes * (16.0 / 12.0) / comp_bytes) if comp_bytes else None,
            "psnr_12bit_db": float(20.0 * np.log10(4095.0 / rmse)) if rmse > 0 else None,
            "rmse_lsb": rmse,
        }
        floor_comp = methods.safe_quantile(comp_vals, 0.90)
    else:
        thr_comp = None
        comp_stats = {"error": comp_err}
        floor_comp = None

    return {
        "background": bg.name,
        "n_noise_frames": int(n),
        "thr_raw": thr_raw,
        "thr_tophat": thr_top,
        "thr_temporal": thr_tm,
        "thr_diff": thr_df,
        "thr_matched": thr_match,
        "thr_coarse_stage1": thr_c1,
        "thr_coarse_stage2": thr_c2,
        "thr_dp": thr_dp,
        "thr_compressed": thr_comp,
        "roc_floor": {
            "raw_thresh": methods.safe_quantile(raw_vals, 0.90),
            "tophat": methods.safe_quantile(top_vals, 0.90),
            "temporal_median": methods.safe_quantile(tm_vals, 0.90),
            "frame_diff": methods.safe_quantile(df_vals, 0.90),
            "matched": methods.safe_quantile(mat_vals, 0.90),
            "coarse_roi_fine": 0.0,
            "tbd_dp": methods.safe_quantile(dp_vals, 0.90),
            "compressed_tophat": floor_comp,
        },
        "roc_unit": {
            "raw_thresh": thr_raw,
            "tophat": thr_top,
            "temporal_median": thr_tm,
            "frame_diff": thr_df,
            "matched": thr_match,
            "coarse_roi_fine": thr_c2,
            "tbd_dp": thr_dp,
            "compressed_tophat": thr_comp if comp_ok else None,
        },
        "compression": comp_stats,
        "calibration_samples": {
            "raw": int(raw_vals.size),
            "tophat": int(top_vals.size),
            "temporal": int(tm_vals.size),
            "diff": int(df_vals.size),
            "matched": int(mat_vals.size),
            "dp": int(dp_vals.size),
            "coarse_roi": int(roi_all.size),
            "compressed": int(sum(m.size for m in comp_maps.values())),
        },
    }


# ---------------------------------------------------------------------------
# evaluation


def _match_frame(
    dets: list[methods.Detection],
    truth: list[tuple[float, float, int]],
    radius: float = 2.0,
) -> tuple[list[tuple[int, int, float]], int, int]:
    pairs: list[tuple[float, int, int]] = []
    for i, d in enumerate(dets):
        for j, (tx, ty, _) in enumerate(truth):
            dist = float(np.hypot(d.x - tx, d.y - ty))
            if dist <= radius:
                pairs.append((dist, i, j))
    pairs.sort(key=lambda z: z[0])
    used_d: set[int] = set()
    used_t: set[int] = set()
    matches: list[tuple[int, int, float]] = []
    for dist, i, j in pairs:
        if i in used_d or j in used_t:
            continue
        used_d.add(i)
        used_t.add(j)
        matches.append((i, j, dist))
    return matches, len(dets) - len(used_d), len(truth) - len(used_t)


def run_method(key: str, ctx: Context, cal: dict[str, Any]) -> list[MethodFrame | None]:
    T = len(ctx.frames_f)
    out: list[MethodFrame | None] = [None] * T
    truth = ctx.seq.truth
    floor = cal["roc_floor"].get(key, 0.0)

    if key in ("raw_thresh", "tophat", "matched", "compressed_tophat"):
        for t in range(synth.EVAL_START, T):
            if key == "raw_thresh":
                score = ctx.frames_f[t]
                thr = cal["thr_raw"]
            elif key == "tophat":
                score = ctx.tophat[t]
                thr = cal["thr_tophat"]
            elif key == "matched":
                score = ctx.matched[t]
                thr = cal["thr_matched"]
            else:
                score = ctx.compressed[t]  # type: ignore[index]
                thr = cal["thr_compressed"]
            dets = methods.detect_components(score, thr)
            rt, rf = methods.roc_observation_score(score, truth[t], floor if floor is not None else 0.0)
            out[t] = MethodFrame(dets, rt, rf)
        return out

    if key == "temporal_median":
        for t in range(synth.EVAL_START, T):
            score = methods.temporal_median_score(ctx.frames_f, t)
            dets = methods.detect_components(score, cal["thr_temporal"])
            rt, rf = methods.roc_observation_score(score, truth[t], floor)
            out[t] = MethodFrame(dets, rt, rf)
        return out

    if key == "frame_diff":
        for t in range(synth.EVAL_START, T):
            score, _ = methods.frame_diff_score(ctx.frames_f, t, ctx.shifts)
            dets = methods.detect_components(score, cal["thr_diff"])
            rt, rf = methods.roc_observation_score(score, truth[t], floor)
            out[t] = MethodFrame(dets, rt, rf)
        return out

    if key == "tbd_dp":
        for t in range(synth.EVAL_START, T):
            score = methods.dp_tbd_score(ctx.tophat_pos, t)
            dets = methods.detect_local_max(score, cal["thr_dp"])
            rt, rf = methods.roc_observation_score(score, truth[t], floor)
            out[t] = MethodFrame(dets, rt, rf)
        return out

    if key == "coarse_roi_fine":
        for t in range(synth.EVAL_START, T):
            dets, counts, cx, cy, ss = methods.coarse_roi_frame(
                ctx.tophat[t], ctx.matched[t], cal["thr_coarse_stage1"], cal["thr_coarse_stage2"]
            )
            rt, rf = methods.roc_observation_candidates(cx, cy, ss, truth[t])
            out[t] = MethodFrame(dets, rt, rf, counts)
        return out

    raise ValueError(f"unknown method {key}")


@dataclass
class Accum:
    tp: int = 0
    n_truth: int = 0
    fa: int = 0
    n_frames: int = 0
    se: float = 0.0
    n_match: int = 0
    n_dets: int = 0
    stage_totals: dict[str, float] = field(default_factory=dict)

    def add(self, dets: list[methods.Detection], truth: list[tuple[float, float, int]]) -> None:
        matches, fa, _ = _match_frame(dets, truth)
        self.tp += len(matches)
        self.n_truth += len(truth)
        self.fa += fa
        self.n_frames += 1
        self.n_dets += len(dets)
        for _, _, dist in matches:
            self.se += dist * dist
            self.n_match += 1

    def add_stage(self, counts: dict[str, int]) -> None:
        for k, v in counts.items():
            self.stage_totals[k] = self.stage_totals.get(k, 0.0) + float(v)

    def summary(self) -> dict[str, Any]:
        return {
            "pd": self.tp / self.n_truth if self.n_truth else 0.0,
            "fa_per_frame": self.fa / self.n_frames if self.n_frames else 0.0,
            "rmse": float(np.sqrt(self.se / self.n_match)) if self.n_match else None,
            "n_truth": self.n_truth,
            "n_matched": self.n_match,
            "n_frames": self.n_frames,
            "detections_per_frame": self.n_dets / self.n_frames if self.n_frames else 0.0,
            "stage_counts_per_frame": {
                k: v / self.n_frames for k, v in self.stage_totals.items()
            },
        }


@dataclass
class RocAccum:
    tp: np.ndarray = field(default_factory=lambda: np.zeros(ROC_GRID.size, dtype=np.int64))
    fp: np.ndarray = field(default_factory=lambda: np.zeros(ROC_GRID.size, dtype=np.int64))
    n_truth: int = 0
    n_frames: int = 0

    def add(self, target: np.ndarray, false: np.ndarray, unit: float) -> None:
        unit = float(unit) if unit not in (None, 0.0) else 1.0
        t = np.sort(np.asarray(target, dtype=np.float64) / unit)
        f = np.sort(np.asarray(false, dtype=np.float64) / unit)
        self.tp += methods.ge_count(t, ROC_GRID)
        self.fp += methods.ge_count(f, ROC_GRID)
        self.n_truth += int(t.size)
        self.n_frames += 1


def _auc_raw(acc: RocAccum, cap: float) -> float:
    """Integrate the raw ROC (no coarse re-gridding) up to ``cap`` FA/frame."""
    if cap <= 0 or acc.n_truth == 0:
        return 0.0
    fa = acc.fp.astype(np.float64) / max(acc.n_frames, 1)
    pd = acc.tp.astype(np.float64) / max(acc.n_truth, 1)
    order = np.argsort(fa)
    fa = fa[order]
    pd = pd[order]
    # prepend the (0,0) operating point; the highest threshold has no false
    # alarms but may still detect some targets, and that point is in the curve
    fa = np.concatenate(([0.0], fa))
    pd = np.concatenate(([0.0], pd))
    if fa[-1] < cap:
        fa = np.concatenate((fa, [cap]))
        pd = np.concatenate((pd, [pd[-1]]))
    keep = fa <= cap
    fa2 = fa[keep]
    pd2 = pd[keep]
    if fa2[-1] < cap:
        fa2 = np.concatenate((fa2, [cap]))
        pd2 = np.concatenate((pd2, [float(np.interp(cap, fa, pd))]))
    return float(np.trapezoid(pd2, fa2) / cap)


# ---------------------------------------------------------------------------
# main


def main(argv: list[str] | None = None) -> dict[str, Any]:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--outdir", default=str(OUT_ROOT))
    ap.add_argument("--design", default=str(DESIGN_PATH))
    ap.add_argument("--snrs", default=",".join(str(s) for s in synth.SNRS))
    ap.add_argument("--seeds", default=",".join(str(s) for s in synth.SEEDS))
    ap.add_argument("--frames", type=int, default=24,
                    help="24 frames keeps the full 4 backgrounds x 3 seeds x 7 SNRs run "
                         "under 10 min; 32 is supported via --frames 32")
    ap.add_argument("--no-compressed", action="store_true")
    ap.add_argument("--quick", action="store_true", help="tiny smoke run")
    args = ap.parse_args(argv)
    if args.quick:
        args.snrs = "4"
        args.seeds = "0"
        args.frames = 16

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    snrs = tuple(float(x) for x in args.snrs.split(",") if x)
    seeds = tuple(int(x) for x in args.seeds.split(",") if x)
    t_start = time.perf_counter()
    timings: dict[str, float] = {}

    print("[trackbench] loading backgrounds ...", flush=True)
    t0 = time.perf_counter()
    backgrounds = synth.load_backgrounds()
    params = synth.SensorParams()
    timings["load_backgrounds"] = time.perf_counter() - t0
    for bg in backgrounds:
        print(
            f"  {bg.name}: {bg.image.shape} {bg.source_mode} max={bg.image.max():.0f} "
            f"p99={np.percentile(bg.image, 99):.1f}"
        )

    print("[trackbench] calibrating thresholds on noise-only frames ...", flush=True)
    t0 = time.perf_counter()
    calibration: dict[str, dict[str, Any]] = {}
    noise_sigma: dict[str, float] = {}
    for bg in backgrounds:
        noise_frames, _ = synth.make_noise_frames(bg, n_frames=20, seed=synth.CAL_SEED, params=params)
        calibration[bg.name] = calibrate_background(bg, noise_frames, params)
        noise_sigma[bg.name] = synth.estimate_noise_sigma(bg, params)
        c = calibration[bg.name]
        print(
            f"  {bg.name}: sigma_clutter={noise_sigma[bg.name]:.1f} LSB "
            f"thr_tophat={c['thr_tophat']:.1f} thr_matched={c['thr_matched']:.1f} "
            f"thr_coarse2={c['thr_coarse_stage2']:.1f}"
        )
    timings["calibration"] = time.perf_counter() - t0

    compressed_ok = all(c["thr_compressed"] is not None for c in calibration.values())
    if args.no_compressed:
        compressed_ok = False

    accs: dict[str, dict[float, Accum]] = {
        m: {s: Accum() for s in snrs} for m in METHOD_KEYS
    }
    rocs: dict[str, dict[float, RocAccum]] = {
        m: {s: RocAccum() for s in snrs} for m in METHOD_KEYS
    }
    example_frame: dict[str, Any] | None = None
    track_cache: dict[
        str, dict[tuple[float, int, str], tuple[list[list[methods.Detection]], list[list[tuple[float, float, int]]]]]
    ] = {m: {} for m in METHOD_KEYS}

    print("[trackbench] running sequences ...", flush=True)
    t0 = time.perf_counter()
    n_seq = 0
    for snr in snrs:
        for seed in seeds:
            for bg in backgrounds:
                seq = synth.make_sequence(
                    bg, snr, seed, n_frames=args.frames, params=params,
                    noise_sigma=noise_sigma[bg.name],
                )
                ctx = build_context(seq, with_compressed=compressed_ok)
                n_seq += 1
                is_example_seq = (
                    example_frame is None and snr == 6.0 and seed == 0
                    and bg.name == backgrounds[0].name
                )
                example_dets: dict[str, list[methods.Detection]] = {}
                t_show = min(15, len(seq.frames) - 1)
                for key in METHOD_KEYS:
                    if key == "compressed_tophat" and not compressed_ok:
                        continue
                    frames = run_method(key, ctx, calibration[bg.name])
                    for t in range(synth.EVAL_START, len(seq.frames)):
                        fr = frames[t]
                        if fr is None:
                            continue
                        accs[key][snr].add(fr.detections, seq.truth[t])
                        unit = calibration[bg.name]["roc_unit"][key]
                        if unit is None:
                            continue
                        rocs[key][snr].add(fr.roc_target, fr.roc_false, unit)
                        if fr.stage_counts:
                            accs[key][snr].add_stage(fr.stage_counts)
                    if snr in (4.0, 6.0):
                        track_cache[key][(snr, seed, bg.name)] = (
                            [(fr.detections if fr is not None else []) for fr in frames],
                            seq.truth,
                        )
                    if is_example_seq and key in ("tophat", "matched", "coarse_roi_fine", "tbd_dp"):
                        example_dets[key] = list(frames[t_show].detections if frames[t_show] else [])
                if is_example_seq:
                    example_frame = {
                        "frame": seq.frames[t_show].copy(),
                        "truth": list(seq.truth[t_show]),
                        "tophat": ctx.tophat[t_show].copy(),
                        "matched": ctx.matched[t_show].copy(),
                        "dets": example_dets,
                        "snr": snr,
                        "background": bg.name,
                    }
                if n_seq % 4 == 0:
                    print(f"  {n_seq} sequences done ({time.perf_counter() - t0:.1f}s)", flush=True)
    timings["sequences"] = time.perf_counter() - t0

    # summaries
    detection: dict[str, dict[str, Any]] = {m: {} for m in METHOD_KEYS}
    roc_out: dict[str, dict[str, Any]] = {m: {} for m in METHOD_KEYS}
    for snr in snrs:
        caps = []
        for key in METHOD_KEYS:
            if key == "compressed_tophat" and not compressed_ok:
                continue
            fa = rocs[key][snr].fp / max(rocs[key][snr].n_frames, 1)
            caps.append(float(fa.max()) if fa.size else 0.0)
        cap = min(100.0, max(caps) if caps else 0.0)
        for key in METHOD_KEYS:
            if key == "compressed_tophat" and not compressed_ok:
                continue
            detection[key][f"{snr:g}"] = accs[key][snr].summary()
            n_frames = max(rocs[key][snr].n_frames, 1)
            n_truth = max(rocs[key][snr].n_truth, 1)
            fa_raw = rocs[key][snr].fp.astype(np.float64) / n_frames
            pd_raw = rocs[key][snr].tp.astype(np.float64) / n_truth
            roc_out[key][f"{snr:g}"] = {
                "fa_per_frame": fa_raw.tolist(),
                "pd": pd_raw.tolist(),
                "auc": _auc_raw(rocs[key][snr], cap),
                "cap_fa_per_frame": cap,
            }
            # operating point with <= 1 false alarm/frame (from the ROC sweep)
            mask = fa_raw <= 1.0
            detection[key][f"{snr:g}"]["pd_at_fa1"] = (
                float(pd_raw[mask].max()) if mask.any() else 0.0
            )

    method_summary: dict[str, Any] = {}
    for key in METHOD_KEYS:
        if key == "compressed_tophat" and not compressed_ok:
            continue
        roc_min = None
        fixed_min = None
        for snr in snrs:
            d = detection[key][f"{snr:g}"]
            if roc_min is None and d.get("pd_at_fa1", 0.0) >= 0.9:
                roc_min = float(snr)
            if fixed_min is None and d["pd"] >= 0.9 and d["fa_per_frame"] <= 1.0:
                fixed_min = float(snr)
        method_summary[key] = {
            "min_snr_pd90_fa1_roc": roc_min,
            "min_snr_pd90_fa1_fixed": fixed_min,
            "pd_at_fa1": {f"{s:g}": detection[key][f"{s:g}"].get("pd_at_fa1", 0.0) for s in snrs},
        }

    # best method at SNR 4 and 6 (mean Pd; frame_diff also has the best ROC AUC)
    best = None
    best_score = -1.0
    for key in METHOD_KEYS:
        if key == "compressed_tophat" and not compressed_ok:
            continue
        pds = []
        for s in (4.0, 6.0):
            if s not in snrs:
                continue
            d = detection[key][f"{s:g}"]
            pds.append(d["pd"])
        if not pds:
            continue
        sc = float(np.mean(pds))
        if sc > best_score:
            best_score = sc
            best = key

    tracking: dict[str, Any] = {"best_method": best, "snr": {}}
    track_example: dict[str, Any] | None = None
    if best is not None:
        for snr in (4.0, 6.0):
            if snr not in snrs:
                continue
            cov_num = 0.0
            cov_den = 0
            false_tracks = 0
            switches = 0
            n_confirmed = 0
            length_num = 0.0
            n_seq_tracked = 0
            for (s, seed, bgname), (dets, truth) in track_cache[best].items():
                if s != snr:
                    continue
                res = track.run_tracker(dets, truth, eval_start=synth.EVAL_START)
                cov_num += res["coverage"] * res["n_truth"]
                cov_den += res["n_truth"]
                false_tracks += res["false_tracks"]
                switches += res["id_switches"]
                n_confirmed += res["n_confirmed"]
                length_num += res["mean_confirmed_length"] * res["n_confirmed"]
                n_seq_tracked += 1
                if snr == 6.0 and seed == 0 and bgname == backgrounds[0].name:
                    track_example = {
                        "snr": snr,
                        "seed": seed,
                        "background": bgname,
                        "truth": truth,
                        "tracks": res["tracks"],
                        "eval_start": synth.EVAL_START,
                    }
            tracking["snr"][f"{snr:g}"] = {
                "coverage": cov_num / cov_den if cov_den else 0.0,
                "false_tracks": int(false_tracks),
                "id_switches": int(switches),
                "n_confirmed_tracks": int(n_confirmed),
                "mean_confirmed_length": length_num / n_confirmed if n_confirmed else 0.0,
                "n_sequences": n_seq_tracked,
            }

    # compression summary
    compression = {
        "enabled": compressed_ok,
        "per_background": {
            name: calibration[name]["compression"] for name in calibration
        },
    }

    results: dict[str, Any] = {
        "meta": {
            "n_backgrounds": len(backgrounds),
            "snrs": list(snrs),
            "seeds": list(seeds),
            "n_frames": args.frames,
            "n_frames_spec": synth.N_FRAMES,
            "frame_note": (
                "为把 4 背景 x 3 种子 x 7 SNR 的完整扫描压到 10 分钟内，默认 24 帧"
                "（15 帧评估）；32 帧可用 --frames 32 运行。"
            ) if args.frames != synth.N_FRAMES else "使用 32 帧原始规格",
            "eval_start": synth.EVAL_START,
            "eval_frames_per_sequence": args.frames - synth.EVAL_START,
            "pfa_detect": methods.PFA_DETECT,
            "pfa_coarse_stage1": methods.PFA_COARSE_STAGE1,
            "pfa_coarse_stage2": methods.PFA_COARSE_STAGE2,
            "match_radius_px": 2.0,
            "roc_grid_normalized": {"min": 0.02, "max": 20.0, "n": int(ROC_GRID.size)},
            "jp2_quality_layers_uint16": methods.JP2_RATE_UINT16,
            "note": "thresholds from 20 noise-only frames per background; no oracle thresholds",
        },
        "backgrounds": [
            {
                "name": b.name,
                "source_mode": b.source_mode,
                "scale": b.scale,
                "native_max_8bit": b.native_max,
                "raw_max": float(b.image.max()),
                "raw_p99": float(np.percentile(b.image, 99)),
                "noise_sigma_clutter_lsb": noise_sigma[b.name],
                "path": b.path,
            }
            for b in backgrounds
        ],
        "methods": [
            {"key": k, "label": lab, "family": fam, "description": desc}
            for k, lab, fam, desc in METHOD_INFO
        ],
        "calibration": calibration,
        "detection": detection,
        "method_summary": method_summary,
        "roc": roc_out,
        "tracking": tracking,
        "compression": compression,
        "runtime_sec": time.perf_counter() - t_start,
        "timings_sec": timings,
        "skipped": [] if compressed_ok else ["compressed_tophat"],
    }
    (outdir / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")

    print("[trackbench] writing figures and report ...", flush=True)
    from . import report

    t0 = time.perf_counter()
    report.make_all(
        results,
        outdir,
        Path(args.design),
        example_frame=example_frame,
        track_example=track_example,
    )
    timings["report"] = time.perf_counter() - t0
    results["timings_sec"] = timings
    results["runtime_sec"] = time.perf_counter() - t_start
    (outdir / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")

    print("[trackbench] summary")
    print(f"  best method: {best}")
    for key in METHOD_KEYS:
        if key == "compressed_tophat" and not compressed_ok:
            print(f"  {key:18s} SKIPPED")
            continue
        row = []
        for snr in snrs:
            d = detection[key][f"{snr:g}"]
            row.append(f"SNR{snr:g}: Pd={d['pd']:.3f} FA={d['fa_per_frame']:.2f}")
        print(f"  {key:18s} " + " | ".join(row))
    print(f"  runtime {results['runtime_sec']:.1f}s; wrote {outdir / 'results.json'}")
    return results


if __name__ == "__main__":
    main()
