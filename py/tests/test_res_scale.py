"""S2-RES-SCALE: frozen scaling rule, legacy equivalence, 1024x512 proofs."""

import json

import numpy as np
import pytest

from golden.hires_ref import (
    hard_seam_weights,
    mesh_bicubic_lane_rtl,
    mesh_bilinear_lane_rtl,
    mesh_coords_rtl,
)
from golden.scaling import (
    canvas_size,
    lane_scale,
    resource_bits,
    soft_feather_weights,
)


def _legacy_coords(sxq, syq, w=512, h=256):
    """Pre-refactor hardcoded mesh_coords_rtl body (16/8 spacing)."""
    from golden.hires_ref import _signed_arr

    sxq = np.asarray(sxq, dtype=np.int64)
    syq = np.asarray(syq, dtype=np.int64)
    ys, xs = np.mgrid[0:h, 0:w]
    xs = xs.astype(np.int64)
    ys = ys.astype(np.int64)
    gx = xs >> 4
    gy = ys >> 3
    fxv = xs & 15
    fyv = ys & 7
    sx00 = sxq[gy, gx]
    sx01 = sxq[gy, gx + 1]
    sx10 = sxq[gy + 1, gx]
    sx11 = sxq[gy + 1, gx + 1]
    sy00 = syq[gy, gx]
    sy01 = syq[gy, gx + 1]
    sy10 = syq[gy + 1, gx]
    sy11 = syq[gy + 1, gx + 1]
    wxs = 16 - fxv
    wys = 8 - fyv
    sx_top = _signed_arr(sx00 * wxs + sx01 * fxv, 40)
    sx_bot = _signed_arr(sx10 * wxs + sx11 * fxv, 40)
    sx_q = _signed_arr(sx_top * wys + sx_bot * fyv, 40) >> 7
    sy_top = _signed_arr(sy00 * wxs + sy01 * fxv, 40)
    sy_bot = _signed_arr(sy10 * wxs + sy11 * fxv, 40)
    sy_q = _signed_arr(sy_top * wys + sy_bot * fyv, 40) >> 7
    return sx_q, sy_q


@pytest.mark.parametrize(
    "w,h,row",
    [
        (256, 128, dict(sx=16, sy=8, shift_x=4, shift_y=3, nx=17, ny=17,
                        overlap=64, vover=62, xw=9, yw=8, aw=16, wout=448, hout=192)),
        (512, 256, dict(sx=16, sy=8, shift_x=4, shift_y=3, nx=33, ny=33,
                        overlap=64, vover=62, xw=10, yw=9, aw=18, wout=960, hout=448)),
        (1024, 512, dict(sx=32, sy=16, shift_x=5, shift_y=4, nx=33, ny=33,
                         overlap=64, vover=62, xw=11, yw=10, aw=20, wout=1984, hout=960)),
        (4096, 4096, dict(sx=64, sy=64, shift_x=6, shift_y=6, nx=65, ny=65,
                          overlap=128, vover=126, xw=13, yw=13, aw=25, wout=8064, hout=8064)),
    ],
)
def test_lane_scale_rows(w, h, row):
    sc = lane_scale(w, h)
    for k, v in row.items():
        assert getattr(sc, k) == v, f"{w}x{h} {k}"


def test_legacy_mesh_coords_bit_identical():
    rng = np.random.default_rng(20261207)
    sxq = rng.integers(-200_000, 400_000, size=(33, 33), dtype=np.int64)
    syq = rng.integers(-100_000, 300_000, size=(33, 33), dtype=np.int64)
    a = mesh_coords_rtl(sxq, syq, 512, 256, sx=16, sy=8)
    b = _legacy_coords(sxq, syq)
    assert np.array_equal(a[0], b[0])
    assert np.array_equal(a[1], b[1])


def _identity_nodes(w, h, sx, sy):
    nx, ny = w // sx + 1, h // sy + 1
    gx = sx * np.arange(nx)[None, :]
    gy = sy * np.arange(ny)[:, None]
    return (np.broadcast_to(gx * 256, (ny, nx)).astype(np.int64),
            np.broadcast_to(gy * 256, (ny, nx)).astype(np.int64))


def test_identity_1024x512_bilinear_and_bicubic():
    rng = np.random.default_rng(11)
    img = rng.integers(0, 65536, size=(512, 1024), dtype=np.uint16)
    sxq, syq = _identity_nodes(1024, 512, 32, 16)
    assert np.array_equal(mesh_bilinear_lane_rtl(img, sxq, syq, sx=32, sy=16), img)
    assert np.array_equal(mesh_bicubic_lane_rtl(img, sxq, syq, sx=32, sy=16), img)


def test_hard_seam_128_switches_at_half():
    wgt = hard_seam_weights(128)
    assert wgt.shape == (128,)
    assert np.all(wgt[:64] == 65536)
    assert np.all(wgt[64:] == 0)
    # 4096-wide canvas, 128 overlap -> the seam is at 4096-128+64 = 4032.
    assert 4096 - 128 + 64 == 4032
    soft = soft_feather_weights(128)
    assert soft.shape == (128,)
    assert soft[0] == 65536 and soft[-1] == 0


def test_vertical_rule_1024x512():
    sc = lane_scale(1024, 512)
    htop = sc.h - 1
    vstart = htop - sc.vover
    cut = vstart + sc.vover // 2
    hout = 2 * htop - sc.vover
    assert (sc.vover, vstart, cut, hout) == (62, 449, 480, 960)
    # canvas_size uses the same vertical arithmetic for a 2x2 grid.
    assert canvas_size(sc, 2, 2)[1] == hout


def test_4096_resource_arithmetic_guard():
    rb = resource_bits(lane_scale(4096, 4096))
    assert rb["frame_bits"] == 4096 * 4096 * 16 == 268_435_456
    assert rb["frame_ramb36"] == 7282
    assert rb["topbuf_bits"] == 126 * 8064 * 16
    assert rb["topbuf_ramb36"] == 441
    assert rb["node_bits_per_lane"] == 2 * 65 * 65 * 24
    assert rb["node_bits_per_lane_4read"] == 4 * 202_800


def test_checked_in_4096_rule_json():
    from pathlib import Path

    p = Path(__file__).resolve().parents[1] / "data" / "mesh_nodes" / "res_scale_4096.json"
    if not p.exists():
        pytest.skip("res_scale_4096.json not generated")
    d = json.loads(p.read_text(encoding="utf-8"))
    s = d["scale"]
    assert (s["sx"], s["sy"], s["nx"], s["ny"]) == (64, 64, 65, 65)
    assert (s["overlap"], s["vover"], s["xw"], s["yw"], s["aw"]) == (128, 126, 13, 13, 25)
    assert (s["wout"], s["hout"]) == (8064, 8064)
    assert d["p99_px"] <= d["gates"]["p99_px"]
    assert d["max_px"] <= d["gates"]["max_px"]
