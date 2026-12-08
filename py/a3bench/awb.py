"""White-balance estimators, gains and scene-level evaluation."""

from __future__ import annotations

import numpy as np

from . import color
from .metrics import angular_error_deg, delta_e00, delta_uv, gains_from_illuminant, normalized_illuminant


def _as_rgb(rgb):
    x = np.asarray(rgb, dtype=np.float64)
    if x.ndim != 3 or x.shape[2] != 3:
        raise ValueError("expected HxWx3 linear RGB")
    return x


def _valid_mask(x, mask=None, floor: float = 0.002, clip: float = 0.98):
    v = np.all(np.isfinite(x), axis=2) & np.all(x > floor, axis=2) & np.all(x < clip, axis=2)
    if mask is not None:
        v &= mask
    return v


def _mean(x, v, axis=None):
    if v.sum() == 0:
        return np.ones(3)
    return x[v].mean(axis=0)


def estimate_gw(rgb, mask=None):
    x = _as_rgb(rgb)
    v = _valid_mask(x, mask)
    return _mean(x, v)


def estimate_wp(rgb, mask=None, percentile: float | None = None):
    x = _as_rgb(rgb)
    v = _valid_mask(x, mask)
    if v.sum() == 0:
        return np.ones(3)
    pix = x[v]
    if percentile is None:
        return pix.max(axis=0)
    return np.percentile(pix, percentile, axis=0)


def estimate_sog(rgb, p: float = 6.0, mask=None):
    x = np.clip(_as_rgb(rgb), 0.0, 1.0)
    v = _valid_mask(x, mask)
    if v.sum() == 0:
        return np.ones(3)
    pix = x[v]
    return np.mean(pix**p, axis=0) ** (1.0 / p)


def _grad_energy(x, axis: int, p: float):
    d = np.diff(x, axis=axis)
    return np.abs(d) ** p


def estimate_ge(rgb, p: float = 1.0, order: int = 1, mask=None):
    x = np.clip(_as_rgb(rgb), 0.0, 1.0)
    v = _valid_mask(x, mask)
    if v.sum() == 0:
        return np.ones(3)
    if order == 1:
        ex = _grad_energy(x, 1, p)
        ey = _grad_energy(x, 0, p)
        # interior mask (drop the last row/col used by diff)
        vi = v[:-1, :-1] & v[:-1, 1:] & v[1:, :-1] & v[1:, 1:]
        ex = ex[:-1, :, :]
        ey = ey[:, :-1, :]
        e = (ex + ey)[vi]
    else:
        lap = (
            -4.0 * x[1:-1, 1:-1]
            + x[:-2, 1:-1]
            + x[2:, 1:-1]
            + x[1:-1, :-2]
            + x[1:-1, 2:]
        )
        vi = v[1:-1, 1:-1]
        e = (np.abs(lap) ** p)[vi]
    if e.size == 0:
        return np.ones(3)
    return np.mean(e, axis=0) ** (1.0 / p)


def estimate_cct_project(est, t_min: float = 2000.0, t_max: float = 10000.0, n: int = 81):
    """Project an illuminant estimate onto the Planckian locus (CCT prior)."""
    e = normalized_illuminant(np.asarray(est, dtype=np.float64))
    temps = np.linspace(t_min, t_max, n)
    curve = np.stack([color.planckian_linear_rgb(t) for t in temps], axis=0)
    err = angular_error_deg(curve, e[None, :])
    return curve[int(np.argmin(err))]


def estimate_hybrid(rgb, mask=None, clip_warn: float = 0.02):
    x = _as_rgb(rgb)
    v = _valid_mask(x, mask)
    gw = estimate_gw(x, mask)
    sog = estimate_sog(x, 6.0, mask)
    wp = estimate_wp(x, mask, 99.0)
    clip_ratio = float((x >= 0.98).any(axis=2).mean())
    highlight = float(np.max(wp) / max(np.mean(gw), 1e-9))
    # geometric blend of GW and SoG; WP only when a credible highlight exists
    base = np.exp(0.5 * np.log(np.clip(gw, 1e-9, None)) + 0.5 * np.log(np.clip(sog, 1e-9, None)))
    if highlight > 2.0 and clip_ratio < clip_warn:
        base = np.exp(0.8 * np.log(np.clip(base, 1e-9, None)) + 0.2 * np.log(np.clip(wp, 1e-9, None)))
    return normalized_illuminant(base)


METHODS = {
    "GW": lambda rgb, m=None: estimate_gw(rgb, m),
    "WP-max": lambda rgb, m=None: estimate_wp(rgb, m, None),
    "WP-P99": lambda rgb, m=None: estimate_wp(rgb, m, 99.0),
    "SoG-p2": lambda rgb, m=None: estimate_sog(rgb, 2.0, m),
    "SoG-p4": lambda rgb, m=None: estimate_sog(rgb, 4.0, m),
    "SoG-p6": lambda rgb, m=None: estimate_sog(rgb, 6.0, m),
    "SoG-p8": lambda rgb, m=None: estimate_sog(rgb, 8.0, m),
    "GE1-p1": lambda rgb, m=None: estimate_ge(rgb, 1.0, 1, m),
    "GE1-p6": lambda rgb, m=None: estimate_ge(rgb, 6.0, 1, m),
    "GE2-p1": lambda rgb, m=None: estimate_ge(rgb, 1.0, 2, m),
    "Hybrid": lambda rgb, m=None: estimate_hybrid(rgb, m),
    "GW+CCT": lambda rgb, m=None: estimate_cct_project(estimate_gw(rgb, m)),
    "SoG6+CCT": lambda rgb, m=None: estimate_cct_project(estimate_sog(rgb, 6.0, m)),
}

RTL_METHODS = ("GW", "WP-max", "WP-P99-rtl", "WP-P99", "SoG-p2", "SoG-p4", "SoG-p6", "SoG-p8", "Hybrid", "SoG6+CCT")


def _fit_mask(m, mask):
    if mask is None:
        return None
    mask = np.asarray(mask, dtype=bool)
    h, w = m.shape[:2]
    return mask[:h, :w]


def _bayer_valid(mosaic, mask=None, floor: float = 0.002, clip: float = 0.98):
    m = np.asarray(mosaic, dtype=np.float64)
    v = (m > floor) & (m < clip)
    mask = _fit_mask(m, mask)
    if mask is not None:
        v &= mask
    return v


def bayer_wp99_rtl(mosaic, mask=None):
    """WP-P99 with the RTL bin semantics: 16-bit DN, 8-bit histogram bin.

    Valid pixels use the same x>0.002 / x<0.98 gate as the research mask,
    quantized to the RTL thresholds (0x0083 / 0xFAE1).  Each phase returns
    ``bin*257``; G is the geometric mean of Gr/Gb, matching the RTL log-domain
    combine.  Empty phases fall back to 1.0 (RTL raises zero_eff).
    """
    m = np.asarray(mosaic, dtype=np.float64)
    dn = np.clip(np.rint(m * 65535.0), 0, 65535).astype(np.int64)
    v = (dn > 0x0083) & (dn < 0xFAE1) & np.isfinite(m)
    mask = _fit_mask(m, mask)
    if mask is not None:
        v &= mask
    wp = []
    for plane, vm in zip(color.bayer_planes(dn), color.bayer_planes(v)):
        vals = plane[vm]
        if vals.size == 0:
            wp.append(1.0)
            continue
        hist = np.bincount(vals >> 8, minlength=256)[:256]
        cnt = int(vals.size)
        cc = np.cumsum(hist)
        hit = int(np.argmax(cc * 100 >= cnt * 99))
        wp.append((hit * 257) / 65535.0)
    return np.array([wp[0], float(np.sqrt(max(wp[1], 1e-12) * max(wp[2], 1e-12))), wp[3]])


def bayer_wp99_percentile(mosaic, mask=None):
    """Research WP-P99 on Bayer: interpolated percentile per phase."""
    m = np.asarray(mosaic, dtype=np.float64)
    v = _bayer_valid(m, mask)
    wp = []
    for plane, vm in zip(color.bayer_planes(m), color.bayer_planes(v)):
        vals = plane[vm]
        wp.append(float(np.percentile(vals, 99.0)) if vals.size else 1.0)
    return np.array([wp[0], 0.5 * (wp[1] + wp[2]), wp[3]])


def sequence_metrics(rows):
    """Measure IIR alpha, deadband holds, slew clamps and zero-effective holds."""
    out = {"frames": len(rows), "alpha": {}, "deadband_holds": {},
           "slew_clamps": {}, "zero_eff_frames": 0, "frame_latch": 1}
    for ch in ("r", "b"):
        xs, ys, dh, sc = [], [], 0, 0
        for a, b in zip(rows, rows[1:]):
            prev = a[f"gain_{ch}"]
            tgt = a[f"target_{ch}"]
            nxt = b[f"gain_{ch}"]
            d = nxt - prev
            lim = prev >> 3
            if d != 0 and abs(d) == lim:
                sc += 1
                continue
            if nxt == prev:
                if prev - (prev >> 7) < tgt < prev + (prev >> 7):
                    dh += 1
                continue
            if tgt != prev:
                xs.append(float(tgt - prev))
                ys.append(float(d))
        if xs:
            xs = np.asarray(xs)
            ys = np.asarray(ys)
            out["alpha"][ch] = float((xs * ys).sum() / (xs * xs).sum())
        else:
            out["alpha"][ch] = None
        out["deadband_holds"][ch] = dh
        out["slew_clamps"][ch] = sc
    out["zero_eff_frames"] = int(sum(1 for r in rows if r.get("zero_eff", 0)))
    return out


def estimate_bayer(method: str, mosaic, p: float = 6.0, mask=None):
    """Bayer-domain estimates available to RTL (GW/WP/SoG), same valid mask."""
    m = np.asarray(mosaic, dtype=np.float64)
    v = _bayer_valid(m, mask)
    if method == "GW":
        return color.bayer_phase_means(m, v)
    if method == "WP-max":
        r, gr, gb, b = color.bayer_planes(m)
        vr, vgr, vgb, vb = color.bayer_planes(v)
        return np.array([
            r[vr].max() if vr.any() else 1.0,
            0.5 * ((gr[vgr].max() if vgr.any() else 1.0) + (gb[vgb].max() if vgb.any() else 1.0)),
            b[vb].max() if vb.any() else 1.0,
        ])
    if method == "WP-P99":
        return bayer_wp99_percentile(m, mask)
    if method == "WP-P99-rtl":
        return bayer_wp99_rtl(m, mask)
    if method == "SoG6+CCT":
        return estimate_cct_project(color.bayer_phase_sog(m, 6.0, v))
    if method.startswith("SoG"):
        pp = float(method.split("-p")[1]) if "-p" in method else p
        return color.bayer_phase_sog(m, pp, v)
    if method == "Hybrid":
        gw = color.bayer_phase_means(m, v)
        sog = color.bayer_phase_sog(m, 6.0, v)
        base = np.exp(0.5 * np.log(np.clip(gw, 1e-9, None)) + 0.5 * np.log(np.clip(sog, 1e-9, None)))
        return normalized_illuminant(base)
    raise ValueError(f"unsupported Bayer method {method}")


def apply_gains(rgb, gains):
    return np.clip(np.asarray(rgb, dtype=np.float64) * np.asarray(gains, dtype=np.float64), 0.0, 1.0)


def evaluate(rgb, gt_illum, method: str, reference=None, mask=None):
    """Estimate illuminant and compute AWB metrics for one scene."""
    x = _as_rgb(rgb)
    est = METHODS[method](x, mask)
    gt = normalized_illuminant(np.asarray(gt_illum, dtype=np.float64))
    gains = gains_from_illuminant(est)
    corrected = apply_gains(x, gains)
    out = {
        "method": method,
        "ang_err": float(angular_error_deg(est, gt)),
        "duv": float(delta_uv(est, gt)),
        "g_r": float(gains[0]),
        "g_b": float(gains[2]),
        "clip_ratio": float((x >= 0.98).any(axis=2).mean()),
    }
    if reference is not None:
        ref = np.clip(np.asarray(reference, dtype=np.float64), 0.0, 1.0)
        if ref.shape == x.shape:
            de = delta_e00(corrected, ref)
            valid = _valid_mask(x, mask)
            out["de00_mean"] = float(de[valid].mean()) if valid.any() else float("nan")
            out["de00_p95"] = float(np.percentile(de[valid], 95)) if valid.any() else float("nan")
            out["de00_max"] = float(de[valid].max()) if valid.any() else float("nan")
    return out


def bayer_stats(mosaic, mask=None, floor: float = 0.002, clip: float = 0.98):
    """Per-phase sums/counts matching the RTL statistics contract.

    Valid pixels use the same x>floor / x<clip gate as the RGB estimators;
    clipped counts are taken before the dark gate, as in the RTL.
    """
    m = np.asarray(mosaic, dtype=np.float64)
    v = _bayer_valid(m, mask, floor, clip)
    vc = m >= clip
    mask = _fit_mask(m, mask)
    if mask is not None:
        vc &= mask
    r, gr, gb, b = color.bayer_planes(m)
    vr, vgr, vgb, vb = color.bayer_planes(v)
    cr, cgr, cgb, cb = color.bayer_planes(vc)
    return {
        "sum_r": float(r[vr].sum()),
        "sum_gr": float(gr[vgr].sum()),
        "sum_gb": float(gb[vgb].sum()),
        "sum_b": float(b[vb].sum()),
        "n_r": int(vr.sum()),
        "n_gr": int(vgr.sum()),
        "n_gb": int(vgb.sum()),
        "n_b": int(vb.sum()),
        "clip_r": int(cr.sum()),
        "clip_gr": int(cgr.sum()),
        "clip_gb": int(cgb.sum()),
        "clip_b": int(cb.sum()),
    }
