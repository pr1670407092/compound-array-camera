"""S2-A: 33x33 mesh nodes close the last interval (no min(N-2) clamp)."""

import numpy as np

from golden.hires_ref import mesh_bilinear_lane_rtl


def _identity(n=33):
    idx = np.arange(n)
    sx = np.broadcast_to(16 * idx[None, :] * 256, (n, n)).astype(np.int64)
    sy = np.broadcast_to(8 * idx[:, None] * 256, (n, n)).astype(np.int64)
    return sx, sy


def test_identity_mesh_is_passthrough():
    rng = np.random.default_rng(7)
    img = rng.integers(0, 65536, size=(256, 512), dtype=np.uint16)
    sx, sy = _identity()
    out = mesh_bilinear_lane_rtl(img, sx, sy)
    assert np.array_equal(out, img)


def test_identity_mesh_last_cell():
    img = np.arange(256 * 512, dtype=np.int64).reshape(256, 512) & 0xFFFF
    img = img.astype(np.uint16)
    sx, sy = _identity()
    out = mesh_bilinear_lane_rtl(img, sx, sy)
    # pre-fix 32-node clamp mapped these to the previous node interval
    assert out[0, 496] == img[0, 496]
    assert out[0, 511] == img[0, 511]
    assert out[248, 0] == img[248, 0]
    assert out[255, 511] == img[255, 511]


def test_pre_fix_mapping_values():
    # old formula gx=min(x>>4, n-2=30), 32 nodes at 16 px
    def old_x(x):
        gx = min(x >> 4, 30)
        return 16 * gx + (x & 15)

    def old_y(y):
        gy = min(y >> 3, 30)
        return 8 * gy + (y & 7)

    assert old_x(496) == 480
    assert old_x(511) == 495
    assert old_y(248) == 240
    assert old_y(255) == 247


def test_identity_nodes_keep_legacy_formula():
    from tools.export_mesh_nodes import identity_nodes

    sx, sy = identity_nodes()
    assert sx.shape == (33, 33)
    assert np.array_equal(sx, np.broadcast_to(16 * np.arange(33)[None, :] * 256, (33, 33)))
    assert np.array_equal(sy, np.broadcast_to(8 * np.arange(33)[:, None] * 256, (33, 33)))


def test_identity_affine_nodes_quantizes_phase():
    from tools.export_mesh_nodes import identity_affine_nodes

    sx, sy = identity_affine_nodes(None, (2.9515710163874793, 1.9999281120306733), 512, 256)
    assert sx.shape == sy.shape == (33, 33)
    # Node (j,i) = round((16*i + 2.951571)*256), round((8*j + 1.999928)*256)
    assert sx[3, 5] == round((16 * 5 + 2.9515710163874793) * 256)
    assert sy[3, 5] == round((8 * 3 + 1.9999281120306733) * 256)


def test_lane_1024_512_identity_nodes_scale():
    from tools.export_mesh_nodes import identity_nodes

    sx, sy = identity_nodes(1024, 512)
    assert sx.shape == sy.shape == (33, 33)
    assert np.array_equal(sx[0], 32 * np.arange(33) * 256)
    assert np.array_equal(sy[:, 0], 16 * np.arange(33) * 256)


def test_4096_identity_node_parameters():
    from golden.scaling import lane_scale

    sc = lane_scale(4096, 4096)
    assert (sc.sx, sc.sy, sc.nx, sc.ny) == (64, 64, 65, 65)
    assert (sc.overlap, sc.vover) == (128, 126)
