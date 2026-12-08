"""Focus-value operators, two-sided focus stacks and search strategies."""

from __future__ import annotations

import numpy as np
from scipy.ndimage import gaussian_filter
from scipy.signal import find_peaks

from . import color


def make_texture(kind: str, size: int = 160, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float64)
    if kind == "checker":
        img = 0.25 + 0.5 * (((xx // 8 + yy // 8) % 2) == 0)
    elif kind == "slant_edge":
        edge = 0.5 * size + 0.35 * (yy - 0.5 * size)
        img = np.where(xx > edge, 0.85, 0.15)
    elif kind == "star":
        ang = np.arctan2(yy - size / 2, xx - size / 2)
        r = np.hypot(yy - size / 2, xx - size / 2)
        img = 0.45 + 0.4 * np.sign(np.sin(24 * ang)) * (r < 0.48 * size)
    elif kind == "random":
        small = rng.normal(size=(size // 4 + 2, size // 4 + 2))
        img = 0.4 + 0.25 * np.kron(small, np.ones((4, 4)))[:size, :size]
    elif kind == "natural":
        img = 0.35 + 0.12 * np.sin(xx / 13.0) * np.cos(yy / 19.0)
        img += 0.10 * np.sin((xx + yy) / 7.0)
        img += 0.05 * rng.normal(size=(size, size))
    elif kind == "low_texture":
        img = 0.45 + 0.01 * (xx / size) + 0.002 * rng.normal(size=(size, size))
    else:
        raise ValueError(kind)
    return np.clip(np.rint(img * 65535.0), 0, 65535).astype(np.uint16)


def focus_stack(base: np.ndarray, levels: int = 9, focus: int = 4, smax: float = 3.2,
                noise_sigma: float = 0.0, seed: int = 0):
    """Two-sided blur stack; level `focus` is sharp (GT peak)."""
    rng = np.random.default_rng(seed)
    k = int(focus)
    denom = max(k, levels - 1 - k, 1)
    stack = []
    sigmas = []
    for i in range(levels):
        s = smax * abs(i - k) / denom
        x = base.astype(np.float64)
        if s > 1e-6:
            x = gaussian_filter(x, sigma=s, mode="reflect")
        if noise_sigma > 0:
            x = x + rng.normal(0.0, noise_sigma, size=x.shape)
        stack.append(np.clip(np.rint(x), 0, 65535).astype(np.uint16))
        sigmas.append(float(s))
    return np.stack(stack, axis=0), sigmas


def _luma(img):
    x = np.asarray(img)
    if x.ndim == 2:
        return x
    if x.ndim == 3:
        return 0.299 * x[..., 0] + 0.587 * x[..., 1] + 0.114 * x[..., 2]
    raise ValueError(f"unsupported image shape {x.shape}")


def _scale_of(img):
    x = _luma(img)
    return 255.0 if float(np.max(x)) <= 255.0 else 65535.0


def _roi(img, roi=None):
    img = _luma(img)
    if roi is None:
        h, w = img.shape
        s = min(h, w)
        y0 = (h - s) // 2
        x0 = (w - s) // 2
        return img[y0 : y0 + s, x0 : x0 + s]
    x, y, w, h = roi
    return img[y : y + h, x : x + w]


def _sobel(img):
    p = np.pad(img.astype(np.float64), 1, mode="edge")
    gx = (
        -p[:-2, :-2] + p[:-2, 2:]
        - 2 * p[1:-1, :-2] + 2 * p[1:-1, 2:]
        - p[2:, :-2] + p[2:, 2:]
    ) / 8.0
    gy = (
        -p[:-2, :-2] - 2 * p[:-2, 1:-1] - p[:-2, 2:]
        + p[2:, :-2] + 2 * p[2:, 1:-1] + p[2:, 2:]
    ) / 8.0
    return gx, gy


def fv_tenengrad(img, roi=None, l1: bool = False):
    x = _roi(img, roi).astype(np.float64)
    gx, gy = _sobel(x)
    val = np.abs(gx) + np.abs(gy) if l1 else gx * gx + gy * gy
    return float(val.mean())


def fv_laplacian(img, roi=None):
    x = _roi(img, roi).astype(np.float64)
    p = np.pad(x, 1, mode="edge")
    lap = p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:] - 4.0 * x
    return float(lap.var())


def fv_brenner(img, roi=None):
    x = _roi(img, roi).astype(np.float64)
    d = x[:, 2:] - x[:, :-2]
    return float((d * d).mean())


OPERATORS = {
    "Tenengrad": fv_tenengrad,
    "Tenengrad-L1": lambda img, roi=None: fv_tenengrad(img, roi, l1=True),
    "Laplacian": fv_laplacian,
    "Brenner": fv_brenner,
}


def normalize_fv(raw: float, img, roi=None, order: int = 2):
    x = _roi(img, roi).astype(np.float64) / _scale_of(img)
    mean = max(float(x.mean()), 1e-3)
    return raw / (mean**order)


def curve(stack, operator: str, roi=None, normalize: bool = True, order: int = 2):
    vals = []
    for img in stack:
        raw = OPERATORS[operator](img, roi)
        vals.append(normalize_fv(raw, img, roi, order) if normalize else raw)
    return np.asarray(vals, dtype=np.float64)


def curve_metrics(vals, gt: int):
    v = np.asarray(vals, dtype=np.float64)
    best = int(np.argmax(v))
    peaks, props = find_peaks(v, prominence=max(0.10 * (v.max() - v.min()), 1e-12))
    if len(peaks) == 0:
        peaks = np.array([best])
        prominence = np.array([v.max()])
    else:
        prominence = props["prominences"]
    order = np.argsort(prominence)[::-1]
    peaks = peaks[order]
    psr = float(v[peaks[0]] / max(v[peaks[1]], 1e-12)) if len(peaks) > 1 else float("inf")
    lo = v[best - 1] if best > 0 else -np.inf
    hi = v[best + 1] if best < len(v) - 1 else -np.inf
    pn = float(v[best] / max(lo, hi, 1e-12))
    return {
        "best": best,
        "peak_err": abs(best - gt),
        "n_peaks": int(len(peaks)),
        "psr": psr,
        "peak_neighbor": pn,
        "unimodal": int(len(peaks) == 1),
    }


def _parabolic(v, i):
    if i <= 0 or i >= len(v) - 1:
        return float(i)
    den = v[i - 1] - 2 * v[i] + v[i + 1]
    if abs(den) < 1e-12:
        return float(i)
    return float(i + 0.5 * (v[i - 1] - v[i + 1]) / den)


def search_full(vals, gt: int):
    v = np.asarray(vals, dtype=np.float64)
    best = int(np.argmax(v))
    return {"best": best, "subpix": _parabolic(v, best), "n_meas": len(v), "reversals": 0}


def search_coarse_fine(vals, gt: int, coarse=(0, 4, 8), fine=(-1, 1)):
    v = np.asarray(vals, dtype=np.float64)
    measured = {}
    for i in coarse:
        if 0 <= i < len(v):
            measured[i] = v[i]
    best = max(measured, key=measured.get)
    for d in fine:
        i = best + d
        if 0 <= i < len(v):
            measured[i] = v[i]
    best2 = max(measured, key=measured.get)
    return {"best": best2, "subpix": float(best2), "n_meas": len(measured), "reversals": 0}


def search_5plus2(vals, gt: int):
    return search_coarse_fine(vals, gt, coarse=(0, 2, 4, 6, 8), fine=(-1, 1))


def search_hill(vals, gt: int, start: int = 0, step: int = 2, max_meas: int = 12):
    v = np.asarray(vals, dtype=np.float64)
    n = len(v)
    pos = int(np.clip(start, 0, n - 1))
    measured = {pos: v[pos]}
    direction = 1
    reversals = 0
    while len(measured) < max_meas:
        nxt = pos + direction * step
        if not (0 <= nxt < n):
            direction *= -1
            reversals += 1
            nxt = pos + direction * step
            if not (0 <= nxt < n):
                break
        measured[nxt] = v[nxt]
        if v[nxt] > v[pos]:
            pos = nxt
            continue
        # overshoot: reverse and take one fine step to bracket the peak
        direction *= -1
        reversals += 1
        fine = pos + direction
        if 0 <= fine < n and len(measured) < max_meas:
            measured[fine] = v[fine]
            if v[fine] > v[pos]:
                pos = fine
        break
    best = max(measured, key=measured.get)
    return {"best": best, "subpix": float(best), "n_meas": len(measured), "reversals": reversals}


SEARCHES = {
    "full": search_full,
    "coarse3+2": search_coarse_fine,
    "coarse5+2": search_5plus2,
    "hill": search_hill,
}


def evaluate_stack(stack, gt: int, roi=None, operators=None):
    out = []
    for name in operators or OPERATORS:
        v = curve(stack, name, roi)
        cm = curve_metrics(v, gt)
        cm["operator"] = name
        out.append(cm)
        for sname, fn in SEARCHES.items():
            r = fn(v, gt)
            out.append({"operator": name, "search": sname, "best": r["best"],
                        "peak_err": abs(r["best"] - gt), "n_meas": r["n_meas"],
                        "reversals": r["reversals"]})
    return out


# --- RTL lane window (S1-D) -------------------------------------------------
# BPC/NUC output per lane is 511x255 (512x256 sensor minus one row/column).
# win3x3 outputs centres out_x = input x, out_y = input y, so the output grid
# is 510x254 and the largest centred square ROI is 254x254 at (128, 0).
RTL_LANE_WH = (511, 255)
RTL_AF_ROI = (128, 0, 254, 254)


def fv_window(img, roi=RTL_AF_ROI, operator="Tenengrad", normalize=True):
    """FV on the RTL AF window; ROI is in win3x3 output coordinates.

    Hardware output (c, r) is the centre input pixel (c, r) (the 3x3 window
    is left/top clamped at frame edges), so no +1 offset is applied.
    Normalisation is mean(fv)/mean(y)^2, the same as af_norm's
    sum_fv*count/sum_y^2.
    """
    x = _luma(img).astype(np.float64)
    gx, gy = _sobel(x)
    if operator == "Tenengrad":
        fmap = gx * gx + gy * gy
    elif operator == "Tenengrad-L1":
        fmap = np.abs(gx) + np.abs(gy)
    else:
        raise ValueError(operator)
    x0, y0, rw, rh = roi
    w = fmap[y0:y0 + rh, x0:x0 + rw]
    if not normalize:
        return float(w.mean())
    y = x[y0:y0 + rh, x0:x0 + rw]
    return float(w.mean() / max(float(y.mean()) ** 2, 1e-12))


def _lane_scene(kind: str, h: int = 256, w: int = 512):
    if kind == "macbeth":
        s = color.make_patch_scene(patch=32, border=0)
    elif kind == "hue":
        s = color.make_hue_scene(patch=32)
    else:
        raise ValueError(kind)
    th = (h + s.shape[0] - 1) // s.shape[0]
    tw = (w + s.shape[1] - 1) // s.shape[1]
    return np.tile(s, (th, tw, 1))[:h, :w]


def color_focus_stack(kind="hue", temp=4000.0, levels=9, focus=4, smax=3.2,
                      exposure=1.0, size=None):
    """Colour focus stack rendered twice: RGGB mosaic and luma reference."""
    h, w = size if size is not None else (256, 512)
    refl = _lane_scene(kind, h, w)
    illum = color.planckian_linear_rgb(temp)
    k = int(focus)
    denom = max(k, levels - 1 - k, 1)
    bayer, luma = [], []
    for i in range(levels):
        s = smax * abs(i - k) / denom
        r = refl
        if s > 1e-6:
            r = np.stack([gaussian_filter(refl[..., c], sigma=s, mode="reflect")
                          for c in range(3)], axis=-1)
        rgb = np.clip(color.expose(r, illum, exposure), 0.0, 1.0)
        m, _ = color.mosaic_rggb(rgb)
        bayer.append(np.rint(m * 65535.0).astype(np.uint16))
        lum = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
        luma.append(np.rint(lum[:m.shape[0], :m.shape[1]] * 65535.0).astype(np.uint16))
    return bayer, luma


def _down2(img):
    """2x2 box average (models a 2x2 luma prefilter before the FV core)."""
    x = np.asarray(img)
    h, w = x.shape[:2]
    h -= h % 2
    w -= w % 2
    if x.ndim == 2:
        return x[:h, :w].reshape(h // 2, 2, w // 2, 2).mean(axis=(1, 3))
    return x[:h, :w].reshape(h // 2, 2, w // 2, 2, x.shape[2]).mean(axis=(1, 3))


def _down2_rtl(img):
    """Integer 2x2 box average matching py/rtl/af_luma2x2.v bit-exactly."""
    x = np.asarray(img, dtype=np.uint32)
    h, w = x.shape[:2]
    h -= h % 2
    w -= w % 2
    if x.ndim != 2:
        raise ValueError("_down2_rtl expects a 2-D image")
    x = x[:h, :w]
    q = (x[0::2, 0::2] + x[0::2, 1::2] + x[1::2, 0::2] + x[1::2, 1::2] + 2) >> 2
    return q.astype(np.uint16)


# The real AF tap is 511x255 (not 512x256), so a 2x2 prefilter yields 255x127
# and win3x3 centres 254x126; the largest centred square is 126x126 at (64, 0).
RTL_AF_ROI_2X2 = (64, 0, 126, 126)


def window_compare(kind="hue", temp=4000.0, levels=9, focus=4, prefilter=None):
    """Same-window Bayer-FV vs luma-FV curve comparison on an RTL lane."""
    bayer, luma = color_focus_stack(kind, temp, levels, focus)
    if prefilter == "2x2":
        lw, lh = RTL_LANE_WH
        bayer = [_down2(b[:lh, :lw]) for b in bayer]
        luma = [_down2(l[:lh, :lw]) for l in luma]
        roi = RTL_AF_ROI_2X2
    else:
        roi = RTL_AF_ROI
    vb = np.array([fv_window(b, roi=roi) for b in bayer])
    vl = np.array([fv_window(l, roi=roi) for l in luma])
    pb, pl = int(np.argmax(vb)), int(np.argmax(vl))
    ratio = float(vb.max() / max(vl.max(), 1e-12))
    return {
        "scene": kind,
        "temp_K": float(temp),
        "prefilter": prefilter,
        "peak_bayer": pb,
        "peak_luma": pl,
        "same_peak": pb == pl == int(focus),
        "peak_ratio": ratio,
        "curve_bayer": [float(v) for v in vb / max(vb.max(), 1e-12)],
        "curve_luma": [float(v) for v in vl / max(vl.max(), 1e-12)],
        "accept": bool(pb == pl == int(focus) and 0.9 <= ratio <= 1.1),
    }
