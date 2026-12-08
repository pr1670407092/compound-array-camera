"""Bit-exact Python models of the downstream detection RTL.

Chain: ds_downsample2 -> ds_bg_iir -> ds_matched5 -> ds_ccl -> ds_roi_pack.
The models mirror the Verilog arithmetic (integer shifts, clamps, signed
two's-complement slices) and the CCL run/union-find order, so xsim can be
compared value for value.
"""

import numpy as np


def downsample2_rtl(img):
    """2x2 block average with the RTL's two shifted averages (17-bit sums)."""
    img = np.asarray(img, dtype=np.int64)
    h, w = img.shape
    a = img[0::2, 0::2]
    b = img[0::2, 1::2]
    c = img[1::2, 0::2]
    d = img[1::2, 1::2]
    top = (a + b) >> 1
    bot = (c + d) >> 1
    return ((top + bot) >> 1).astype(np.uint16)


def bg_iir_rtl(frames, warmup=8, alpha_num=13, alpha_shift=8,
               first_score_frame=9):
    """Causal IIR background, frame by frame; returns the score maps.

    This mirrors ``ds_bg_iir`` and tools/downstream_parity.iir_warm8_float
    exactly: ``bg`` starts at zero, frames t < warmup write the frame straight
    through, the IIR update still runs on frame t == warmup (the t=8 update),
    and the first emitted score is frame t == first_score_frame (=9):

        score[t] = frame[t] - bg[t-1],   t >= first_score_frame

    Later frames update as frame - ((alpha_num * (frame - bg_old)) >> shift)
    with alpha = alpha_num / 2^alpha_shift = 13/256 = 0.05078125.

    Note the two distinct Python baselines:
      * this function (and iir_warm8_float) zero-initialise and write through
        8 frames -- the RTL-mirror float baseline;
      * downstreambench/bg.py iir_score_maps initialises bg=f[0] and updates
        from t=1 -- the research half_ref baseline.
    """
    frames = np.asarray(frames, dtype=np.int64)
    n = frames.shape[0]
    bg = np.zeros(frames.shape[1:], dtype=np.int64)
    scores = np.zeros(frames.shape, dtype=np.int64)
    for f in range(n):
        cur = frames[f]
        diff = cur - bg
        if f >= first_score_frame:
            scores[f] = diff
        adj = (diff * alpha_num) >> alpha_shift
        new = cur - adj
        np.clip(new, 0, 65535, out=new)
        bg = cur.copy() if f < warmup else new
    return scores


def matched5_rtl(score):
    """5x5 zero-mean matched filter on a half-res score map.

    Q6 kernel approximating a Gaussian with sigma=0.5:
    centre 56, axial 5, diagonal -3, all other taps -4 (sum 0).
    Implemented as K = -4*sum25 + 60*centre + 9*plus4 + diag4 and scaled
    by 2^-6, matching ds_matched5.v.  Border pixels (x < 4 or y < 4) are zero.
    """
    s = np.asarray(score, dtype=np.int64)
    h, w = s.shape
    if h < 5 or w < 5:
        return np.zeros_like(s)
    win = np.lib.stride_tricks.sliding_window_view(s, (5, 5))
    total = win.sum(axis=(2, 3))
    centre = win[:, :, 2, 2]
    plus4 = win[:, :, 2, 1] + win[:, :, 2, 3] + win[:, :, 1, 2] + win[:, :, 3, 2]
    diag4 = win[:, :, 1, 1] + win[:, :, 1, 3] + win[:, :, 3, 1] + win[:, :, 3, 3]
    ksum = -4 * total + 60 * centre + 9 * plus4 + diag4
    out = np.zeros_like(s)
    out[4:, 4:] = ksum >> 6
    return out


def _find(parent, x):
    while parent[x] != x:
        x = parent[x]
    return x


def _union(parent, rank, stats, a, b):
    ra = _find(parent, a)
    rb = _find(parent, b)
    if ra == rb:
        return ra
    if rank[ra] >= rank[rb]:
        hi, lo = ra, rb
        if rank[ra] == rank[rb]:
            rank[ra] += 1
    else:
        hi, lo = rb, ra
    parent[lo] = hi
    stats[hi] = _merge_stats(stats[hi], stats[lo])
    return hi


def _merge_stats(a, b):
    return (
        max(a[0], b[0]),
        min(a[1], b[1]),
        max(a[2], b[2]),
        min(a[3], b[3]),
        max(a[4], b[4]),
        a[5] + b[5],
        a[6] + b[6],
        a[7] + b[7],
        a[8] + b[8],
    )


def _run_stats(peak, x0, x1, y, sw, sx):
    return (peak, x0, x1, y, y, x1 - x0 + 1, sw, sx, y * sw)


def _pack_record(st):
    """Pack a component into the RTL's 104-bit word.

    cx/cy are Q4 weighted centroids: value/16 is the subpixel centre, matching
    ``ds_ccl``'s 13-step binary division plus round-half-up.
    """
    peak, xmin, xmax, ymin, ymax, area, sw, sx, sy = (int(v) for v in st)
    if sw > 0:
        cx_q4 = (32 * sx + sw) // (2 * sw)
        cy_q4 = (32 * sy + sw) // (2 * sw)
    else:
        cx_q4 = cy_q4 = 0
    v = peak & ((1 << 27) - 1)
    v |= (xmin & 0x1FF) << 27
    v |= (xmax & 0x1FF) << 36
    v |= (ymin & 0xFF) << 45
    v |= (ymax & 0xFF) << 53
    v |= (area & 0x3FFFF) << 61
    v |= (cx_q4 & 0x1FFF) << 79
    v |= (cy_q4 & 0xFFF) << 92
    return v


def _better(a, b):
    return (a[0] > b[0]) or (a[0] == b[0] and a[5] > b[5])


def ccl_rtl(score, thresh=450, max_runs=256, max_labels=256, n_roi=4):
    """Run-based 8-connected CCL with the RTL's union order and top-N rule.

    Returns (count, packed[n_roi], overflow).  Components are roots of the
    union-find forest; ties in (peak, area) keep the smaller label.  The
    deployment default is n_roi=8 (top-8); n_roi=4 reproduces the original
    top-4 chain, whose sorted output is a prefix of the top-8 list.
    """
    s = np.asarray(score, dtype=np.int64)
    h, w = s.shape
    binmap = s > thresh

    def row_runs(y):
        runs = []
        x = 0
        while x < w:
            if not binmap[y, x]:
                x += 1
                continue
            start = x
            peak = s[y, x]
            sw = 0
            sx = 0
            while x < w and binmap[y, x]:
                if s[y, x] > peak:
                    peak = s[y, x]
                weight = s[y, x] - thresh
                sw += weight
                sx += x * weight
                x += 1
            runs.append((start, x - 1, peak, sw, sx))
        return runs

    parent = list(range(max_labels))
    rank = [0] * max_labels
    stats = [(0, 0, 0, 0, 0, 0, 0, 0, 0)] * max_labels
    label_count = 0
    overflow = 0
    prev = []

    for y in range(h):
        cur = []
        for start, end, peak, sw, sx in row_runs(y):
            overlaps = [
                pr for pr in prev
                if pr[2] != 0 and pr[0] <= end + 1 and pr[1] + 1 >= start
            ]
            chosen = 0
            for pr in overlaps:
                if pr[2] == 0:
                    continue
                if chosen == 0:
                    chosen = pr[2]
                elif pr[2] != chosen:
                    _union(parent, rank, stats, chosen, pr[2])
            run = _run_stats(peak, start, end, y, sw, sx)
            if chosen != 0:
                root = _find(parent, chosen)
                stats[root] = _merge_stats(stats[root], run)
                label = root
            elif label_count < max_labels - 1:
                label_count += 1
                label = label_count
                parent[label] = label
                rank[label] = 0
                stats[label] = run
            else:
                overflow = 1
                label = 0
            if label != 0:
                if len(cur) < max_runs:
                    cur.append((start, end, label))
                else:
                    overflow = 1
        prev = cur

    comps = []
    for lab in range(1, label_count + 1):
        if parent[lab] == lab and stats[lab][5] != 0:
            comps.append(stats[lab])
    top = []
    for st in comps:
        for i, cur in enumerate(top):
            if _better(st, cur):
                top.insert(i, st)
                if len(top) > n_roi:
                    top.pop()
                break
        else:
            if len(top) < n_roi:
                top.append(st)
    packed = [_pack_record(st) for st in top]
    while len(packed) < n_roi:
        packed.append(0)
    return len(comps), packed, overflow


def _clamp(v, lo, hi):
    return lo if v < lo else (hi if v > hi else v)


def detect_components_np(score, thresh, top_k=None, integer_centroid=False,
                         centroid_frac_bits=None):
    """Vectorised 8-connected detection with the RTL's component statistics.

    Returns ``[(cx, cy, peak, area, label), ...]`` sorted by the CCL's
    candidate rule (peak desc, area desc, label asc).  ``centroid_frac_bits``
    reproduces ``_pack_record``'s Q-n rounded centroid:
    ``((2*F*s + sw) // (2*sw)) / F`` with ``F = 2**n``.  ``integer_centroid``
    is the legacy n=0 form (round to the nearest pixel); the float path
    (neither argument) returns the exact weighted mean.  This is used for the
    full-sequence L2/L3 evaluation; the bit-exact run/union model above
    remains the L1 reference.
    """
    import numpy as np
    from scipy import ndimage as ndi

    s = np.asarray(score)
    mask = s > thresh
    if not mask.any():
        return []
    lab, n = ndi.label(mask, structure=np.ones((3, 3), dtype=np.int8))
    if n == 0:
        return []
    flat = lab.ravel()
    w = np.where(mask, s - thresh, 0)
    if centroid_frac_bits is None:
        q = 0 if integer_centroid else None
    else:
        q = int(centroid_frac_bits)
    if q is not None:
        wf = np.asarray(w, dtype=np.int64).ravel()
    else:
        wf = np.asarray(w, dtype=np.float64).ravel()
    area = np.bincount(flat, minlength=n + 1)[1:]
    sw = np.bincount(flat, weights=wf, minlength=n + 1)[1:]
    yy, xx = np.indices(s.shape)
    sx = np.bincount(flat, weights=wf * xx.ravel(), minlength=n + 1)[1:]
    sy = np.bincount(flat, weights=wf * yy.ravel(), minlength=n + 1)[1:]
    peak = ndi.maximum(s, lab, index=np.arange(1, n + 1))
    comps = []
    for k in range(n):
        if area[k] <= 0:
            continue
        if sw[k] > 0:
            if q is not None:
                f = 1 << q
                sq = int(sw[k])
                cx = float((2 * f * int(sx[k]) + sq) // (2 * sq)) / f
                cy = float((2 * f * int(sy[k]) + sq) // (2 * sq)) / f
            else:
                cx = float(sx[k] / sw[k])
                cy = float(sy[k] / sw[k])
        else:
            cy, cx = ndi.center_of_mass(mask, lab, k + 1)
            cx, cy = float(cx), float(cy)
        comps.append((cx, cy, float(peak[k]), int(area[k]), k + 1))
    comps.sort(key=lambda c: (-c[2], -c[3], c[4]))
    if top_k is not None:
        comps = comps[:top_k]
    return comps



def roi_pack_rtl(cand, cand_count, capture, frame_id, roi_w=32, roi_h=32,
                 dw=96, dh=48, n_roi=4):
    """Model ds_roi_pack for one capture.

    ``cand`` is n_roi (cx, cy, score) slots (unused slots zero), ``cand_count``
    is the component count (the RTL captures min(count, n_roi) windows), and
    ``capture`` is the half-res frame being cropped.  Returns
    (n, chk[n_roi], crc, meta, words) where words is the emitted 16-bit stream.
    """
    cap = np.asarray(capture, dtype=np.int64)
    n = min(int(cand_count), n_roi)
    xs = [_clamp(int(c[0]) - roi_w // 2, 0, dw - roi_w) for c in cand]
    ys = [_clamp(int(c[1]) - roi_h // 2, 0, dh - roi_h) for c in cand]
    scores = [int(c[2]) for c in cand]

    chk = [0] * n_roi
    words = []
    crc = 0
    for i in range(n):
        x0, y0 = xs[i], ys[i]
        win = cap[y0:y0 + roi_h, x0:x0 + roi_w]
        chk[i] = int(win.sum()) & 0xFFFFFFFF
        sel_s = scores[i]
        hdr = [
            0xA55A,
            x0 & 0x1FF,
            y0 & 0xFF,
            sel_s & 0xFFFF,
            (sel_s >> 16) & 0x7FF,
            int(frame_id) & 0xFFFF,
            i,
            0x5AA5,
        ]
        words.extend(hdr)
        words.extend(int(v) & 0xFFFF for v in win.reshape(-1))
    for v in words:
        crc = (crc + v) & 0xFFFFFFFF
    meta = (xs, ys, scores)
    return n, chk, crc, meta, words
