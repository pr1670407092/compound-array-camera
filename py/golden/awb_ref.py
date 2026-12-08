"""Bit-exact models of awb_stats / awb_ctrl (WP-P99, method 2)."""

import numpy as np

MASK40 = (1 << 40) - 1
MASK24 = (1 << 24) - 1
MASK16 = (1 << 16) - 1
MASK64 = (1 << 64) - 1


def read_mem(path):
    with open(path, "r", encoding="ascii") as f:
        return [int(line.strip(), 16) for line in f if line.strip()]


def awb_stats_rtl(img, pow_lut):
    img = np.asarray(img, dtype=np.uint16)
    h, w = img.shape
    phases = [img[0::2, 0::2], img[0::2, 1::2], img[1::2, 0::2], img[1::2, 1::2]]
    names = ("r", "gr", "gb", "b")
    out = {}
    for name, p in zip(names, phases):
        clip = int((p >= 0xFAE1).sum())
        valid = (p < 0xFAE1) & (p > 0x0083)
        vals = p[valid]
        s = int(vals.astype(np.int64).sum()) & MASK40
        cnt = int(vals.size) & MASK24
        hist = np.bincount((vals >> 8).astype(np.int64), minlength=256)[:256]
        hist = (hist & MASK16).astype(np.int64)

        acc = 0
        cc = 0
        wp = 0
        hit = False
        for b in range(256):
            q = int(hist[b])
            acc = (acc + q * int(pow_lut[b])) & MASK64
            if (not hit) and ((cc + q) * 100 >= cnt * 99):
                wp = b * 257
                hit = True
            cc = (cc + q) & MASK24
        out[f"sum_{name}"] = s
        out[f"cnt_{name}"] = cnt
        out[f"clip_{name}"] = clip & MASK24
        out[f"sog_sum_{name}"] = acc
        out[f"sog_cnt_{name}"] = cc
        out[f"wp_{name}"] = wp
    return out


def log2_u64(x, lut):
    x = int(x) & ((1 << 64) - 1)
    if x == 0:
        return -32768
    k = x.bit_length() - 1
    norm = (x << (63 - k)) & ((1 << 64) - 1)
    idx = (norm >> 55) & 0xFF
    frac = (norm >> 47) & 0xFF
    d = int(lut[idx + 1]) - int(lut[idx])
    return k * 256 + int(lut[idx]) + ((d * frac) >> 8)


def exp2_q16(x, lut):
    x = int(x) & 0xFFFFF
    if x & 0x80000:
        x -= 1 << 20
    frac = x & 0xFF
    base = int(lut[frac])
    sh = x >> 8
    if sh >= 16:
        return 0xFFFFFFFF
    if sh >= 0:
        return (base << sh) & 0xFFFFFFFF
    if sh > -24:
        return base >> (-sh)
    return 0


def _clamp_gain(g):
    if g < 1024:
        return 1024
    if g > 16384:
        return 16384
    return int(g) & 0xFFFF


def _awb_finish(prev_r, prev_b, target_r, target_b):
    next_r = prev_r + ((target_r - prev_r) >> 3)
    next_b = prev_b + ((target_b - prev_b) >> 3)
    lim_r = prev_r >> 3
    lim_b = prev_b >> 3
    if next_r > prev_r + lim_r:
        next_r = prev_r + lim_r
    if next_r < prev_r - lim_r:
        next_r = prev_r - lim_r
    if next_b > prev_b + lim_b:
        next_b = prev_b + lim_b
    if next_b < prev_b - lim_b:
        next_b = prev_b - lim_b
    db_r = prev_r >> 7
    db_b = prev_b >> 7
    if (target_r > prev_r - db_r) and (target_r < prev_r + db_r):
        next_r = prev_r
    if (target_b > prev_b - db_b) and (target_b < prev_b + db_b):
        next_b = prev_b
    return next_r & 0xFFFF, next_b & 0xFFFF


def _stats_ok(method, stats):
    if method == 2:
        return all(stats[f"wp_{n}"] != 0 for n in ("r", "gr", "gb", "b"))
    sp, cp = ("sog_sum", "sog_cnt") if method == 1 else ("sum", "cnt")
    return all(stats[f"{cp}_{n}"] != 0 for n in ("r", "gr", "gb", "b"))


def awb_ctrl_log(method, stats, prev_r, prev_b, log_lut, exp_lut):
    """method 0 = GW, 1 = SoG p=6, 2 = WP-P99.

    Returns (gain_r, gain_b, target_r, target_b, zero_eff).  A zero row/phase
    holds the previous gain and raises zero_eff.
    """
    if method == 2:
        lm = [log2_u64(stats[f"wp_{n}"], log_lut) for n in ("r", "gr", "gb", "b")]
    else:
        sp, cp = ("sog_sum", "sog_cnt") if method == 1 else ("sum", "cnt")
        lsum = [log2_u64(stats[f"{sp}_{n}"], log_lut) for n in ("r", "gr", "gb", "b")]
        lcnt = [log2_u64(stats[f"{cp}_{n}"], log_lut) for n in ("r", "gr", "gb", "b")]
        if method == 1:
            lm = [((lsum[i] - lcnt[i]) * 10923) >> 16 for i in range(4)]
        else:
            lm = [lsum[i] - lcnt[i] for i in range(4)]
    dr = ((lm[1] + lm[2]) >> 1) - lm[0]
    db = ((lm[1] + lm[2]) >> 1) - lm[3]
    target_r = _clamp_gain(exp2_q16(dr & 0xFFFFF, exp_lut) >> 4)
    target_b = _clamp_gain(exp2_q16(db & 0xFFFFF, exp_lut) >> 4)
    if not _stats_ok(method, stats):
        return prev_r, prev_b, target_r, target_b, 1
    next_r, next_b = _awb_finish(prev_r, prev_b, target_r, target_b)
    return next_r, next_b, target_r, target_b, 0


def awb_ctrl_wp(stats, prev_r, prev_b, log_lut, exp_lut):
    return awb_ctrl_log(2, stats, prev_r, prev_b, log_lut, exp_lut)


def awb_sequence(img, pow_lut, log_lut, exp_lut, frames=24, method=2):
    stats = awb_stats_rtl(img, pow_lut)
    prev_r = prev_b = 0x1000
    rows = []
    for k in range(frames):
        prev_r, prev_b, tr, tb, ze = awb_ctrl_log(method, stats, prev_r, prev_b, log_lut, exp_lut)
        rows.append({"frame": k, "gain_r": prev_r, "gain_b": prev_b,
                     "target_r": tr, "target_b": tb, "zero_eff": ze, **stats})
    return rows
