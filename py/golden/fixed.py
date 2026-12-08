import numpy as np

FS = 65535


def round_shift(v, s: int):
    v = np.asarray(v, dtype=np.int64)
    return (v + (1 << (s - 1))) >> s


def sat_u16(v):
    return np.clip(v, 0, FS).astype(np.uint16)


def q16(gain):
    return np.rint(np.asarray(gain, dtype=np.float64) * 65536).astype(np.int64)


def gain_q16(x, g):
    x = np.asarray(x, dtype=np.int64)
    g = np.asarray(g, dtype=np.int64)
    return sat_u16(round_shift(x * g, 16))


def median3x3(img):
    img = np.asarray(img, dtype=np.uint16)
    p = np.pad(img.astype(np.int64), 1, mode="edge")
    stack = np.stack(
        [p[dy : dy + img.shape[0], dx : dx + img.shape[1]] for dy in range(3) for dx in range(3)],
        axis=0,
    )
    return np.median(stack, axis=0).astype(np.uint16)


def sample_bilinear(img, yy, xx):
    img = np.asarray(img, dtype=np.float64)
    h, w = img.shape
    y0 = np.floor(yy).astype(np.int64)
    x0 = np.floor(xx).astype(np.int64)
    wy = yy - y0
    wx = xx - x0
    y0c = np.clip(y0, 0, h - 1)
    y1c = np.clip(y0 + 1, 0, h - 1)
    x0c = np.clip(x0, 0, w - 1)
    x1c = np.clip(x0 + 1, 0, w - 1)
    val = (
        img[y0c, x0c] * (1 - wy) * (1 - wx)
        + img[y0c, x1c] * (1 - wy) * wx
        + img[y1c, x0c] * wy * (1 - wx)
        + img[y1c, x1c] * wy * wx
    )
    return val


def shift_img(img, dy: float, dx: float):
    yy, xx = np.mgrid[0 : img.shape[0], 0 : img.shape[1]].astype(np.float64)
    val = sample_bilinear(img, yy - dy, xx - dx)
    return np.clip(np.rint(val), 0, FS).astype(np.uint16)
