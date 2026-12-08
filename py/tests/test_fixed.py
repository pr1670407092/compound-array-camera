import numpy as np

from golden.fixed import median3x3, round_shift, sat_u16, shift_img


def test_round_shift_basic():
    v = np.array([0, 1, 32768, 65536, 131072, 163840], dtype=np.int64)
    out = round_shift(v, 16)
    assert out.tolist() == [0, 0, 1, 1, 2, 3]


def test_sat_u16():
    v = np.array([-5, 0, 100, 65535, 70000])
    out = sat_u16(v)
    assert out.dtype == np.uint16
    assert out.tolist() == [0, 0, 100, 65535, 65535]


def test_median_removes_single_dead_pixel():
    img = np.zeros((8, 8), dtype=np.uint16)
    img[4, 4] = 65535
    med = median3x3(img)
    assert med[4, 4] == 0


def test_integer_shift_exact():
    rng = np.random.default_rng(7)
    img = rng.integers(0, 65536, size=(16, 16), dtype=np.uint16)
    out = shift_img(img, 2, 3)
    assert np.array_equal(out[2:, 3:], img[:-2, :-3])
