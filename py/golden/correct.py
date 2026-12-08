import numpy as np

from .fixed import median3x3, q16, round_shift, sat_u16, shift_img


def bad_pixel_correct(img, table):
    if table is None or len(table) == 0:
        return img.astype(np.uint16).copy()
    med = median3x3(img)
    out = img.astype(np.uint16).copy()
    xs = table[:, 0].astype(np.int64)
    ys = table[:, 1].astype(np.int64)
    out[ys, xs] = med[ys, xs]
    return out


def column_nuc(img, bias, gain):
    B = np.rint(np.asarray(bias, dtype=np.float64)).astype(np.int64)
    G = q16(1.0 / np.asarray(gain, dtype=np.float64))
    x = img.astype(np.int64) - B[None, :]
    prod = x * G[None, :]
    return sat_u16(round_shift(prod, 16))


def grid_sample_map(vmap, nodes=64):
    h, w = vmap.shape
    sy, sx = h / nodes, w / nodes
    ys = np.minimum((np.arange(nodes) * sy).astype(np.int64), h - 1)
    xs = np.minimum((np.arange(nodes) * sx).astype(np.int64), w - 1)
    return vmap[np.ix_(ys, xs)]


def grid_interp_q16(grid, h, w):
    nodes = grid.shape[0]
    sy, sx = h / nodes, w / nodes
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    y0 = np.minimum((yy / sy).astype(np.int64), nodes - 1)
    x0 = np.minimum((xx / sx).astype(np.int64), nodes - 1)
    y1 = np.minimum(y0 + 1, nodes - 1)
    x1 = np.minimum(x0 + 1, nodes - 1)
    wy = np.clip(yy / sy - y0, 0.0, 1.0)
    wx = np.clip(xx / sx - x0, 0.0, 1.0)
    g = (
        grid[y0, x0] * (1 - wy) * (1 - wx)
        + grid[y0, x1] * (1 - wy) * wx
        + grid[y1, x0] * wy * (1 - wx)
        + grid[y1, x1] * wy * wx
    )
    return np.rint(g.astype(np.float64) * 65536.0).astype(np.int64)


def vignette_correct(img, vmap, nodes=64):
    inv = 1.0 / np.asarray(vmap, dtype=np.float64)
    grid = grid_sample_map(inv, nodes)
    gq = np.clip(grid_interp_q16(grid, *img.shape), 0, 4 * 65536)
    prod = img.astype(np.int64) * gq
    return sat_u16(round_shift(prod, 16))


def photometric_correct(img, g, o):
    gq = int(round(g * 65536))
    oq = int(round(o * 4096))
    x = img.astype(np.int64) * 4096 - oq
    prod = x * gq
    shift = 16 + 12
    out = (prod + (1 << (shift - 1))) >> shift
    return sat_u16(out)


def feather_blend(left, right, overlap):
    h, wl = left.shape
    wr = right.shape[1]
    out = np.zeros((h, wl + wr - overlap), dtype=np.uint16)
    out[:, :wl] = left
    x0 = wl - overlap
    c = np.arange(overlap, dtype=np.float64)
    alpha = 1.0 - c / max(overlap - 1, 1)
    wq = np.rint(alpha * 65536).astype(np.int64)[None, :]
    lp = left[:, x0:wl].astype(np.int64)
    rp = right[:, :overlap].astype(np.int64)
    blend = (lp * wq + rp * (65536 - wq) + 32768) >> 16
    out[:, x0:wl] = sat_u16(blend)
    out[:, wl:] = right[:, overlap:]
    return out


def correct_lane(img, params, do_dead=True, do_nuc=True, do_vig=True, shift=(0.0, 0.0)):
    out = img.astype(np.uint16)
    if do_dead:
        out = bad_pixel_correct(out, params.get("dead"))
    if do_nuc:
        out = column_nuc(out, params["bias"], params["gain"])
    if do_vig:
        out = vignette_correct(out, params["vmap"])
    if shift != (0.0, 0.0):
        out = shift_img(out, -shift[0], -shift[1])
    return out
