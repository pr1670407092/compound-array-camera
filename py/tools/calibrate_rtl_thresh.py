"""Calibrate downstream_top.THRESH on the bit-exact RTL chain.

Recalibrates the compile-time downstream threshold on the exact RTL arithmetic
chain:

    downsample2_rtl -> bg_iir_rtl(alpha=13/256, warmup=8, first_score_frame=9)
    -> matched5_rtl(Q6)

Protocol reproduced from the research side:
  * synth.make_noise_frames(bg, n_frames=20, seed=synth.CAL_SEED) per background
  * frame window 9..19 (= trackbench.synth.EVAL_START=9, 20-frame protocol)
  * per-pixel Pfa quantile with np.quantile(method="higher"), the convention
    of trackbench.methods.quantile_threshold
and extended with:
  * a 100-frame run (same seed; first 20 frames equal the 20-frame run)
  * steady-state window frames 16..99
  * per-frame q(1e-5)/std/max stability
  * candidate thresholds 250..500 with exact exceedance counts and expected
    FA pixels/frame at the board resolution 480x224 = 107,520 px
  * a PSF blob response calibration for the sensitivity cost.

Valid region of matched5_rtl is rows>=4, cols>=4 (the borders are structural
zeros): 252*252 = 63,504 samples per frame.

Run:  uv run python tools/calibrate_rtl_thresh.py
Writes: py/data/downstreambench/rtl_thresh_cal.json
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from golden import downstream_ref as ref
from trackbench import synth

PFAS = (1e-3, 1e-4, 1e-5, 1e-6)
CAND = (250, 300, 350, 400, 430, 450, 500)


def pk(p: float) -> str:
    """Stable dict key for a Pfa, e.g. '1e-05'."""
    return f"{p:g}"
BOARD_PX = 480 * 224  # 107,520
OUT = PROJECT / "data" / "downstreambench" / "rtl_thresh_cal.json"


def chain(frames: np.ndarray) -> np.ndarray:
    """Bit-exact RTL chain: downsample2 -> IIR -> matched5, int32 score maps."""
    half = np.stack([ref.downsample2_rtl(f) for f in frames])
    scores = ref.bg_iir_rtl(half, warmup=8, first_score_frame=9)
    mf = np.stack([ref.matched5_rtl(s) for s in scores]).astype(np.int32)
    return mf


def vals_of(mf: np.ndarray, lo: int, hi: int) -> np.ndarray:
    """Pooled valid-region samples for frames lo..hi inclusive."""
    return np.concatenate([mf[t, 4:, 4:].ravel() for t in range(lo, hi + 1)])


def q_higher(vals: np.ndarray, pfa: float) -> float:
    return float(np.quantile(vals.astype(np.float64), 1.0 - pfa, method="higher"))


def q_linear(vals: np.ndarray, pfa: float) -> float:
    return float(np.quantile(vals.astype(np.float64), 1.0 - pfa))


def wstats(vals: np.ndarray) -> dict:
    """Window statistics with the research protocol's higher-quantile rule."""
    n = int(vals.size)
    q = {pk(p): q_higher(vals, p) for p in PFAS}
    ngt = {pk(p): int(np.count_nonzero(vals > q[pk(p)])) for p in PFAS}
    return {
        "n": n,
        "q_higher": q,
        "q_linear_1e-5": round(q_linear(vals, 1e-5), 3),
        "q_linear_1e-6": round(q_linear(vals, 1e-6), 3),
        "n_gt_at_q": ngt,
        "mean": round(float(np.mean(vals, dtype=np.float64)), 3),
        "std": round(float(np.std(vals, dtype=np.float64)), 3),
        "max": int(vals.max()),
        "min": int(vals.min()),
    }


def cand_block(vals: np.ndarray) -> dict:
    """Exact empirical exceedance at candidate thresholds (CCL uses > THRESH)."""
    n = int(vals.size)
    rows = []
    for t in CAND:
        ng = int(np.count_nonzero(vals > t))
        p = ng / n
        rows.append(
            {
                "thresh": t,
                "n_gt": ng,
                "p": p,
                "fa_per_frame_107520": p * BOARD_PX,
            }
        )
    return {"n": n, "rows": rows}


def fa_at(vals: np.ndarray, t: float) -> dict:
    n = int(vals.size)
    ng = int(np.count_nonzero(vals > t))
    p = ng / n
    return {
        "thresh": float(t),
        "n": n,
        "n_gt": ng,
        "p": p,
        "fa_per_frame_107520": p * BOARD_PX,
    }


def stat4(a: np.ndarray) -> dict:
    return {
        "max": float(a.max()),
        "median": float(np.median(a)),
        "mean": float(a.mean()),
        "q75": float(np.quantile(a, 0.75)),
        "min": float(a.min()),
    }


def blob_response(sigmas=(0.8, 1.0, 1.2), amp: float = 1000.0) -> dict:
    """Peak matched5 score per LSB of ideal moving-target amplitude.

    A Gaussian PSF of peak amplitude ``amp`` is rendered at 25 subpixel phases
    on a 512x512 empty frame, rounded to integer LSB (as apply_sensor does),
    then pushed through downsample2_rtl -> matched5_rtl.  This is the ideal
    (background-free) peak response, an upper bound on a real moving target.
    """
    out = {}
    for s in sigmas:
        gs = []
        for fy in np.linspace(0.1, 0.9, 5):
            for fx in np.linspace(0.1, 0.9, 5):
                img = np.zeros((512, 512), dtype=np.float64)
                synth.render_gaussian_patch(img, 256 + fx, 256 + fy, s, amp)
                blob = np.rint(img).astype(np.int64)
                mf = ref.matched5_rtl(ref.downsample2_rtl(blob))
                gs.append(float(mf.max()) / amp)
        out[f"{s:g}"] = {
            "mean": float(np.mean(gs)),
            "min": float(np.min(gs)),
            "max": float(np.max(gs)),
        }
    out["mean_over_sigmas"] = float(
        np.mean([out[f"{s:g}"]["mean"] for s in sigmas])
    )
    return out


def main() -> dict:
    t0 = time.perf_counter()
    bgs = synth.load_backgrounds(n=4)
    params = synth.SensorParams()
    names = [b.name for b in bgs]
    print(f"backgrounds: {names}", flush=True)

    data_bg = []
    eval_pool, steady_pool = [], []
    for b in bgs:
        t1 = time.perf_counter()
        sigma = float(synth.estimate_noise_sigma(b, params))
        f20, _ = synth.make_noise_frames(
            b, n_frames=20, seed=synth.CAL_SEED, params=params
        )
        f100, _ = synth.make_noise_frames(
            b, n_frames=100, seed=synth.CAL_SEED, params=params
        )
        prefix_ok = bool(np.array_equal(f20, f100[:20]))
        if not prefix_ok:
            raise RuntimeError(f"{b.name}: 20-frame run is not a prefix of the 100-frame run")
        mf20 = chain(f20)
        mf100 = chain(f100)
        if not np.array_equal(mf20, mf100[:20]):
            raise RuntimeError(f"{b.name}: chain(20) != chain(100)[:20]")

        ev = vals_of(mf100, 9, 19).astype(np.int32)
        st = vals_of(mf100, 16, 99).astype(np.int32)
        eval_pool.append(ev)
        steady_pool.append(st)

        per_frame = {"frames": [9, 99], "q1e-5": [], "std": [], "max": []}
        for t in range(9, 100):
            v = mf100[t, 4:, 4:].astype(np.float64)
            per_frame["q1e-5"].append(round(float(np.quantile(v, 1.0 - 1e-5)), 1))
            per_frame["std"].append(round(float(v.std()), 2))
            per_frame["max"].append(int(v.max()))

        rec = {
            "name": b.name,
            "sigma_lsb": round(sigma, 3),
            "eval": wstats(ev),
            "steady": wstats(st),
            "per_frame": per_frame,
            "candidates_eval": cand_block(ev),
            "candidates_steady": cand_block(st),
        }
        data_bg.append(rec)
        print(
            f"  {b.name}: sigma={sigma:6.1f} LSB  prefix_ok={prefix_ok} "
            f"q1e-5(eval)={rec['eval']['q_higher'][pk(1e-5)]:.0f} "
            f"q1e-5(steady)={rec['steady']['q_higher'][pk(1e-5)]:.0f} "
            f"q1e-6(steady)={rec['steady']['q_higher'][pk(1e-6)]:.0f} "
            f"[{time.perf_counter() - t1:.1f}s]",
            flush=True,
        )

    ep = np.concatenate(eval_pool)
    sp = np.concatenate(steady_pool)
    pooled = {
        "eval": wstats(ep),
        "steady": wstats(sp),
        "candidates_eval": cand_block(ep),
        "candidates_steady": cand_block(sp),
    }
    print(
        f"pooled: q1e-5(eval)={pooled['eval']['q_higher'][pk(1e-5)]:.0f} "
        f"q1e-5(steady)={pooled['steady']['q_higher'][pk(1e-5)]:.0f} "
        f"q1e-6(steady)={pooled['steady']['q_higher'][pk(1e-6)]:.0f}",
        flush=True,
    )

    # ---- spread of per-background q(1e-5) / q(1e-6) -----------------------
    spread = {}
    for win in ("eval", "steady"):
        q5 = np.array([r[win]["q_higher"][pk(1e-5)] for r in data_bg])
        q6 = np.array([r[win]["q_higher"][pk(1e-6)] for r in data_bg])
        spread[win] = {
            "q1e-5_per_bg": dict(zip(names, q5.tolist())),
            "stats_1e-5": stat4(q5),
            "q1e-6_per_bg": dict(zip(names, q6.tolist())),
            "stats_1e-6": stat4(q6),
        }

    # ---- FA at the spread statistics, steady window -----------------------
    q5 = np.array([r["steady"]["q_higher"][pk(1e-5)] for r in data_bg])
    st5 = stat4(q5)
    crit = {}
    for label, t in (
        ("max", st5["max"]),
        ("q75", st5["q75"]),
        ("median", st5["median"]),
        ("mean", st5["mean"]),
        ("pooled", pooled["steady"]["q_higher"][pk(1e-5)]),
        ("max_1e-6", max(r["steady"]["q_higher"][pk(1e-6)] for r in data_bg)),
    ):
        rec = {
            "thresh": t,
            "per_bg": {},
            "pooled": fa_at(sp, t),
        }
        for r, s in zip(data_bg, steady_pool):
            ng = int(np.count_nonzero(s > t))
            rec["per_bg"][r["name"]] = {"n_gt": ng, "p": ng / int(s.size)}
        worst = max(v["p"] for v in rec["per_bg"].values())
        rec["worst_bg_p"] = worst
        rec["worst_bg_fa_per_frame_107520"] = worst * BOARD_PX
        crit[label] = rec

    # compile-time default: smallest measured candidate threshold that covers
    # the worst-background q(1e-5); 430 fails (IMG_0408 p=1.29e-5) so this is 450
    t_max = st5["max"]
    t_ceil10 = float(np.ceil(t_max / 10.0) * 10.0)
    t_default = float(min((t for t in CAND if t >= t_max), default=t_ceil10))
    default_fa = {}
    for r, s in zip(data_bg, steady_pool):
        rec = fa_at(s, t_default)
        default_fa[r["name"]] = {"n_gt": rec["n_gt"], "p": rec["p"],
                                 "fa_per_frame_107520": rec["fa_per_frame_107520"]}
    default_fa["pooled"] = fa_at(sp, t_default)

    # ---- sensitivity: ideal blob peak response ----------------------------
    sens = blob_response()
    g = sens["mean_over_sigmas"]
    sens["counts_per_lsb"] = g
    sens["delta_counts_50_to_lsb"] = 50.0 / g
    sens["delta_max_vs_median_counts"] = st5["max"] - st5["median"]
    sens["delta_max_vs_median_lsb"] = (st5["max"] - st5["median"]) / g
    sens["delta_max_vs_mean_lsb"] = (st5["max"] - st5["mean"]) / g
    sens["delta_default_vs_median_lsb"] = (t_default - st5["median"]) / g
    sens["delta_default_vs_median_snr_units"] = {
        r["name"]: (t_default - st5["median"]) / g / r["sigma_lsb"] for r in data_bg
    }

    # reference: research float half-res chain thresholds (parity_results.json)
    research_ref = None
    p = PROJECT / "data" / "downstreambench" / "parity_results.json"
    if p.exists():
        d = json.loads(p.read_text())
        c4 = d.get("calibration", {}).get("stage4", {})
        c3 = d.get("calibration", {}).get("stage3", {})
        research_ref = {}
        for name in names:
            r4 = c4.get(name, {})
            r3 = c3.get(name, {})
            k4 = next((k for k in r4 if k.startswith("mean|0.05|gauss5")), None)
            k3 = next((k for k in r3 if k.startswith("mean|0.05")), None)
            research_ref[name] = {
                "float_thr_stage4_gauss5": None if k4 is None else r4[k4]["threshold"],
                "float_thr_stage3": None if k3 is None else r3[k3]["threshold"],
            }

    out = {
        "script": Path(__file__).name,
        "command": "uv run python tools/calibrate_rtl_thresh.py",
        "seed": synth.CAL_SEED,
        "chain": "downsample2_rtl -> bg_iir_rtl(alpha=13/256, warmup=8, first_score_frame=9) -> matched5_rtl(Q6, zero border)",
        "windows": {"eval": [9, 19], "steady": [16, 99]},
        "n_noise_frames": [20, 100],
        "quantile_rule": "np.quantile(method='higher'), trackbench.methods.quantile_threshold convention",
        "valid_px_per_frame": 252 * 252,
        "board_px": BOARD_PX,
        "domain": (
            "12-bit pixel values 0..4095 (Gehler-Shi 1-99% stretched), "
            "Q6 matched-score LSB, 0.2 px/frame background motion"
        ),
        "board_note": (
            "THRESH is in this 12-bit Q6 domain. The current C05 ROM path is "
            "16-bit (mean ~19652); a moving C05-like scene calibrates near "
            "623-732, so a full 16-bit camera path needs its own calibration."
        ),
        "backgrounds": [],
        "pooled": pooled,
        "spread": spread,
        "criteria_steady": crit,
        "recommended_default": {
            "thresh": t_default,
            "rule": "smallest measured candidate >= max over backgrounds of steady q(1e-5)",
            "raw_max_q1e-5": t_max,
            "ceil10_alternative": t_ceil10,
            "fa_per_bg": default_fa,
        },
        "per_frame_note": (
            "per_frame q1e-5 uses np.quantile default linear interpolation; with "
            "63,504 samples/frame the 'higher' protocol rule at Pfa=1e-5 collapses "
            "to the frame max (0.635 expected exceedances)"
        ),
        "sensitivity": sens,
        "research_float_reference": research_ref,
        "runtime_sec": None,
    }
    for r in data_bg:
        r.pop("_steady_vals", None)
        out["backgrounds"].append(r)

    out["runtime_sec"] = round(time.perf_counter() - t0, 1)
    OUT.write_text(json.dumps(out, indent=1))
    print(f"\nwrote {OUT} in {out['runtime_sec']}s")
    print(
        "q1e-5 steady per bg:", {k: v for k, v in spread["steady"]["q1e-5_per_bg"].items()}
    )
    print("stats steady q1e-5:", spread["steady"]["stats_1e-5"])
    print("stats steady q1e-6:", spread["steady"]["stats_1e-6"])
    print(f"recommended default THRESH = {t_default:.0f} (raw max q1e-5 {t_max:.0f})")
    print("candidate pooled steady:")
    for row in pooled["candidates_steady"]["rows"]:
        print(
            f"  t={row['thresh']:4d}  n_gt={row['n_gt']:7d}  "
            f"p={row['p']:.3e}  FA/frame@107520={row['fa_per_frame_107520']:.3f}"
        )
    print(
        f"sensitivity: g={g:.3f} score/LSB, 50 counts = {50.0 / g:.1f} LSB, "
        f"max-median = {st5['max'] - st5['median']:.0f} counts = "
        f"{(st5['max'] - st5['median']) / g:.1f} LSB"
    )
    return out


if __name__ == "__main__":
    main()
