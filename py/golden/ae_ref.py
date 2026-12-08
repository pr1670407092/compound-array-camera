"""Bit-exact models of the stage-1 AE statistics and controllers."""

import numpy as np

from .awb_ref import exp2_q16, log2_u64

MASK24 = (1 << 24) - 1
MASK40 = (1 << 40) - 1

TARGET_LOG = -295


def ae_hist_rtl(img, hist_mask=MASK24):
    flat = np.asarray(img, dtype=np.uint16).reshape(-1)
    total = int(flat.size)
    hist = np.bincount((flat >> 8).astype(np.int64), minlength=256)[:256]
    hist = (hist & hist_mask).astype(np.int64)
    p50 = p99 = 0
    hit50 = hit99 = False
    cum = 0
    for b in range(256):
        q = int(hist[b])
        if (not hit50) and ((cum + q) * 100 >= total * 50):
            p50 = b * 257
            hit50 = True
        if (not hit99) and ((cum + q) * 100 >= total * 99):
            p99 = b * 257
            hit99 = True
        cum = (cum + q) & MASK24
    return {
        "sum": int(flat.astype(np.int64).sum()) & MASK40,
        "count": total & MASK24,
        "clip": int((flat >= 0xF000).sum()) & MASK24,
        "under": int((flat <= 0x0400).sum()) & MASK24,
        "p50": p50,
        "p99": p99,
    }


def ae_ctrl_simple(sum_v, count, gain, target=0x7333):
    total = (int(target) * int(count)) & ((1 << 56) - 1)
    band = total >> 6
    if sum_v > total + band:
        if sum_v > total + (total >> 2):
            g = gain - (gain >> 2)
        else:
            g = gain - (gain >> 4)
    elif (sum_v + band) < total:
        if (sum_v + (total >> 2)) < total:
            g = gain + (gain >> 2)
        else:
            g = gain + (gain >> 4)
    else:
        g = gain
    g = max(0x400, min(0x8000, g))
    return g & 0xFFFF


def ae_ctrl_v2_update(sum_v, count, p50, p99, clip, gain, integral, conv_cnt,
                      mode=2, target=0x7333, enable=True, log_lut=None, exp_lut=None):
    if log_lut is None or exp_lut is None:
        raise ValueError("log_lut/exp_lut required")
    ls = log2_u64(sum_v, log_lut)
    lc = log2_u64(count, log_lut)
    log_meter = ls - lc - 4096
    err = TARGET_LOG - log_meter
    d = err >> 1
    if mode != 1:
        d = d + integral  # RTL adds the pre-update integral (non-blocking update)
        if abs(err) > 256:
            integral = 0
        elif 8 < abs(err) <= 128:
            integ = integral + ((err * 20) >> 8)
            integ = max(-102, min(102, integ))
            integral = integ
    if (p99 > 62000) or (clip * 100 > count):
        d -= 38
    d = max(-82, min(82, d))
    exp_out = exp2_q16(d, exp_lut)
    prod = (gain * exp_out) & ((1 << 48) - 1)
    gnext = (prod >> 16) & 0xFFFF
    gnext = max(0x400, min(0x8000, gnext))
    if enable:
        gain = gnext
    else:
        gain = 0x1000
    if abs(err) < 8:
        if conv_cnt != 7:
            conv_cnt += 1
    else:
        conv_cnt = 0
    return gain, integral, conv_cnt, err


def ae_ctrl_v2_sequence(frames, mode, log_lut, exp_lut, enable=True):
    gain = 0x1000
    integral = 0
    conv_cnt = 0
    out = []
    for (sum_v, count, p50, p99, clip) in frames:
        gain, integral, conv_cnt, err = ae_ctrl_v2_update(
            sum_v, count, p50, p99, clip, gain, integral, conv_cnt,
            mode=mode, enable=enable, log_lut=log_lut, exp_lut=exp_lut)
        out.append(gain)  # tb_ae_v2 waits for done, so it sees the updated gain
    return out
