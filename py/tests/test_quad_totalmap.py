"""S2-G-lite: 4-lane frame-replay total-map composition checks."""

import numpy as np

from golden.hires_export import make_mesh
from golden.hires_ref import hard_seam_weights, quad_totalmap_rtl

W, H = 512, 256
OV = 64


def _lanes(seed=20261211):
    rng = np.random.default_rng(seed)
    return [rng.integers(0, 65536, size=(H, W), dtype=np.uint16) for _ in range(4)]


def _nodes():
    sx, sy = make_mesh()
    return (sx, sy, sx + 3 * 256, sy + 2 * 256,
            sx - 4 * 256, sy + 5 * 256, sx + 6 * 256, sy - 3 * 256)


def test_quad_composition_matches_hard_seam():
    l0, l1, l2, l3 = _lanes()
    sx0, sy0, sx1, sy1, sx2, sy2, sx3, sy3 = _nodes()
    wgt = hard_seam_weights(OV)
    quad, top, bot = quad_totalmap_rtl(
        l0, l1, l2, l3, wgt, sx0, sy0, sx1, sy1, sx2, sy2, sx3, sy3)

    assert quad.shape == (448, 2 * W - OV)
    assert top.shape == bot.shape == (255, 2 * W - OV)
    # Rows 0..223 come from the top pair; rows 224..447 are bottom rows 31..254.
    assert np.array_equal(quad[:224], top[:224])
    assert np.array_equal(quad[224:], bot[31:])
    assert np.array_equal(quad[223], top[223])
    assert np.array_equal(quad[224], bot[31])


def test_quad_bottom_nodes_only_affect_bottom_half():
    l0, l1, l2, l3 = _lanes()
    sx0, sy0, sx1, sy1, sx2, sy2, sx3, sy3 = _nodes()
    wgt = hard_seam_weights(OV)
    base, top_a, bot_a = quad_totalmap_rtl(
        l0, l1, l2, l3, wgt, sx0, sy0, sx1, sy1, sx2, sy2, sx3, sy3)

    # Shift only the bottom-right node table by one pixel.
    sx3b = sx3 + 256
    moved, top_b, bot_b = quad_totalmap_rtl(
        l0, l1, l2, l3, wgt, sx0, sy0, sx1, sy1, sx2, sy2, sx3b, sy3)

    assert np.array_equal(top_a, top_b)
    assert not np.array_equal(bot_a, bot_b)
    assert np.array_equal(base[:224], moved[:224])
    assert not np.array_equal(base[224:], moved[224:])
