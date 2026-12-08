import numpy as np


def psnr(a, b, mask=None):
    a = a.astype(np.float64)
    b = b.astype(np.float64)
    if mask is not None:
        a = a[mask]
        b = b[mask]
    mse = np.mean((a - b) ** 2)
    if mse <= 0:
        return float("inf")
    return 10.0 * np.log10((65535.0**2) / mse)


def max_abs(a, b, mask=None):
    d = np.abs(a.astype(np.int64) - b.astype(np.int64))
    if mask is not None:
        d = d[mask]
    return int(d.max()) if d.size else 0


def column_sigma(img):
    means = img.astype(np.float64).mean(axis=0)
    return float(np.std(means))


def corner_ratio(img):
    h, w = img.shape
    c = img[h // 2 - 16 : h // 2 + 16, w // 2 - 16 : w // 2 + 16].mean()
    corners = np.concatenate(
        [img[:16, :16].ravel(), img[:16, -16:].ravel(), img[-16:, :16].ravel(), img[-16:, -16:].ravel()]
    )
    return float(c / max(corners.mean(), 1e-9))


def seam_step(img, x0, x1):
    means = img.astype(np.float64).mean(axis=0)
    band = means[max(0, x0 - 1) : min(len(means), x1 + 1)]
    if len(band) < 2:
        return 0.0
    return float(np.max(np.abs(np.diff(band))))


def seam_error_step(out, base, x0, x1, col_mask=None):
    err = out.astype(np.float64) - base.astype(np.float64)
    means = err.mean(axis=0)
    lo = max(0, x0 - 1)
    hi = min(len(means), x1 + 1)
    band = means[lo:hi]
    if col_mask is not None:
        band = band[col_mask[lo:hi]]
    if len(band) < 2:
        return 0.0
    return float(np.max(np.abs(np.diff(band))))


def dead_hit_rate(before, after, base, table, factor=0.1, floor=10.0):
    if table is None or len(table) == 0:
        return 1.0
    xs = table[:, 0].astype(np.int64)
    ys = table[:, 1].astype(np.int64)
    e0 = np.abs(before[ys, xs].astype(np.int64) - base[ys, xs].astype(np.int64))
    e1 = np.abs(after[ys, xs].astype(np.int64) - base[ys, xs].astype(np.int64))
    return float(np.mean(e1 <= np.maximum(floor, factor * e0)))


def peak_preservation(out, base, positions, r=7, ring=15):
    h, w = out.shape
    ratios = []
    for x, y, _ in positions:
        x0, x1 = max(0, x - r), min(w, x + r + 1)
        y0, y1 = max(0, y - r), min(h, y + r + 1)
        rx0, rx1 = max(0, x - ring), min(w, x + ring + 1)
        ry0, ry1 = max(0, y - ring), min(h, y + ring + 1)
        o_roi = out[y0:y1, x0:x1].astype(np.float64)
        b_roi = base[y0:y1, x0:x1].astype(np.float64)
        o_ring = out[ry0:ry1, rx0:rx1].astype(np.float64)
        b_ring = base[ry0:ry1, rx0:rx1].astype(np.float64)
        if o_roi.size == 0 or b_roi.size == 0:
            continue
        o_peak = o_roi.max() - np.median(o_ring)
        b_peak = b_roi.max() - np.median(b_ring)
        if b_peak > 1e-6:
            ratios.append(o_peak / b_peak)
    return float(np.mean(ratios)) if ratios else float("nan")


def dead_pixel_error(img, base, table):
    if table is None or len(table) == 0:
        return 0.0
    xs = table[:, 0].astype(np.int64)
    ys = table[:, 1].astype(np.int64)
    err = np.abs(img[ys, xs].astype(np.int64) - base[ys, xs].astype(np.int64))
    return float(np.mean(err))
