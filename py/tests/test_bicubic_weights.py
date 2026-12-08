"""S2-C: Keys cubic a=-0.75 weights and OpenCV INTER_CUBIC agreement."""

import numpy as np

from golden.hires_ref import bicubic_shift_rtl, cubic_w_rtl


def _float_w(f, k):
    x = f / 65536.0
    a = -0.75
    if k == 0:
        return a * (1 + x) ** 3 - 5 * a * (1 + x) ** 2 + 8 * a * (1 + x) - 4 * a
    if k == 1:
        return (a + 2) * x**3 - (a + 3) * x**2 + 1
    if k == 2:
        return (a + 2) * (1 - x) ** 3 - (a + 3) * (1 - x) ** 2 + 1
    return a * (2 - x) ** 3 - 5 * a * (2 - x) ** 2 + 8 * a * (2 - x) - 4 * a


def test_weights_match_float_and_sum():
    f = np.arange(65536)
    w = np.array([[cubic_w_rtl(int(v), k) for k in range(4)] for v in f], dtype=np.float64)
    wf = np.array([[_float_w(int(v), k) * 65536 for k in range(4)] for v in f])
    assert np.max(np.abs(w - wf)) <= 1.0
    assert np.max(np.abs(w.sum(axis=1) - 65536)) <= 2


def test_matches_opencv_inter_cubic():
    import cv2

    rng = np.random.default_rng(3)
    img = rng.integers(0, 65536, size=(64, 64), dtype=np.uint16)
    fx = 32768
    out = bicubic_shift_rtl(img, 0, 0, fx, 0).astype(np.float64)
    ys, xs = np.mgrid[0:64, 0:64].astype(np.float32)
    map_x = xs + fx / 65536.0
    ref = cv2.remap(img, map_x, ys, interpolation=cv2.INTER_CUBIC,
                    borderMode=cv2.BORDER_REPLICATE)
    sl = (slice(2, -2), slice(2, -2))
    d = out[sl] - ref[sl].astype(np.float64)
    mse = float(np.mean(d * d))
    psnr = 10 * np.log10(65535.0**2 / mse)
    assert psnr >= 50.0
    assert np.percentile(np.abs(d), 99.9) <= 8.0
