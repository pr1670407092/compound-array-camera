"""Evaluate RTL-implementable zero-mean matched-filter kernels on stage-4 detection.

Candidates are compared with the exact float 5x5 zero-mean Gaussian sigma=0.5
used by the parity baseline.  All candidates use the same half-resolution IIR
score maps, per-background Pfa=1e-5 thresholds, 8-connected CCL and weighted
centroid, so only the kernel shape/quantization changes.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi

from trackbench import methods, synth

from downstreambench import common, parity


def _gauss1d(sigma: float, rad: int) -> np.ndarray:
    x = np.arange(-rad, rad + 1, dtype=np.float64)
    g = np.exp(-x * x / (2.0 * sigma * sigma))
    return g / g.sum()


def _l2(k: np.ndarray) -> np.ndarray:
    return (k / np.sqrt((k * k).sum())).astype(np.float32)


def _quantize(k: np.ndarray, scale: int) -> np.ndarray:
    q = np.round(np.asarray(k, dtype=np.float64) * scale).astype(np.int64)
    q[q.shape[0] // 2, q.shape[1] // 2] -= int(q.sum())
    return _l2(q.astype(np.float64))


def candidates() -> dict[str, np.ndarray]:
    exact = parity.KERNELS["gauss5"].astype(np.float64)
    g5 = _gauss1d(0.5, 2)
    k5 = g5 - g5.mean()
    k5 = k5 / np.sqrt((k5 * k5).sum())
    sep5 = np.outer(k5, k5)
    k3 = np.array([-1.0, 2.0, -1.0])
    k3 = k3 / np.sqrt((k3 * k3).sum())
    sep3 = np.outer(k3, k3)
    g1 = _gauss1d(0.5, 2)
    g2 = _gauss1d(1.0, 2)
    dog5 = np.outer(g1, g1) - np.outer(g2, g2)
    return {
        "exact5_float": _l2(exact),
        "exact5_q8": _quantize(exact, 256),
        "exact5_q6": _quantize(exact, 64),
        "sep5z_float": _l2(sep5),
        "sep5z_q8": _quantize(sep5, 256),
        "sep3z_float": _l2(sep3),
        "dog5_float": _l2(dog5),
    }


def main() -> dict:
    snrs = (3.0, 4.0, 5.0, 6.0, 8.0)
    seeds = (0, 1, 2)
    n_bg = 4
    t0 = time.perf_counter()

    backgrounds = synth.load_backgrounds(n=n_bg)
    params = synth.SensorParams()
    noise_sigma = {b.name: synth.estimate_noise_sigma(b, params) for b in backgrounds}
    ks = candidates()

    cal: dict[tuple[str, str], dict[str, float]] = {}
    for b in backgrounds:
        noise, _ = synth.make_noise_frames(
            b, n_frames=20, seed=synth.CAL_SEED, params=params
        )
        maps = parity.iir_maps(noise, "mean", 0.05)
        for name, k in ks.items():
            vals = np.concatenate([
                ndi.correlate(m.astype(np.float32), k, mode="reflect").ravel()
                for m in maps
            ])
            thr = methods.quantile_threshold(vals, parity.PFA)
            floor = methods.safe_quantile(vals, 0.90)
            cal[(b.name, name)] = {
                "threshold": float(thr),
                "floor": float(floor),
                "scale": float(max(thr - floor, 1e-6)),
            }
        print(f"calibrated {b.name}", flush=True)

    accs = {name: {s: parity.DetAcc() for s in snrs} for name in ks}
    n_seq = 0
    for snr in snrs:
        for seed in seeds:
            for b in backgrounds:
                seq = synth.make_sequence(
                    b, snr, seed, n_frames=24, params=params,
                    noise_sigma=noise_sigma[b.name],
                )
                shape = (seq.frames.shape[1] // 2, seq.frames.shape[2] // 2)
                maps = parity.iir_maps(seq.frames, "mean", 0.05)
                for name, k in ks.items():
                    thr = cal[(b.name, name)]["threshold"]
                    for u, score in enumerate(maps):
                        mscore = ndi.correlate(
                            score.astype(np.float32), k, mode="reflect"
                        )
                        dets = methods.detect_components(mscore, thr)
                        accs[name][snr].add(
                            dets, seq.truth[parity.EVAL_START + u], shape, 16, True
                        )
                n_seq += 1
                if n_seq % 10 == 0:
                    print(f"  {n_seq} sequences ({time.perf_counter() - t0:.1f}s)", flush=True)

    out: dict[str, dict] = {}
    for name in ks:
        pooled = parity._merge_det([accs[name][s] for s in snrs])
        out[name] = {
            "pooled": pooled.summary(),
            "per_snr": {f"{s:g}": accs[name][s].summary() for s in snrs},
        }
    out["_meta"] = {
        "snrs": list(snrs),
        "seeds": list(seeds),
        "backgrounds": [b.name for b in backgrounds],
        "n_sequences": n_seq,
        "runtime_sec": time.perf_counter() - t0,
        "kernel_shapes": {k: list(v.shape) for k, v in ks.items()},
    }
    common.save_json(common.DATA_ROOT / "kernel_study.json", out)
    print("\nname              Pd      FA/f    ROI/f")
    for name in ks:
        p = out[name]["pooled"]
        print(f"{name:16s} {p['pd']:.4f}  {p['fa_per_frame']:6.2f}  {p['roi_per_frame']:6.2f}")
    print(f"\nruntime {out['_meta']['runtime_sec']:.1f}s; wrote {common.DATA_ROOT / 'kernel_study.json'}")
    return out


if __name__ == "__main__":
    main()
