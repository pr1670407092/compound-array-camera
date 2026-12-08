"""S2-REG-REPLAY: estimator -> RTL parameter chain for the C05 lane pair."""

import json
import math
from pathlib import Path

import numpy as np

from hiresbench.register import estimate_affine_pair, estimate_translation_pair
from tools.export_registration import (
    DEFAULT_LANES,
    _parse_vh,
    export,
    float_gate,
    load_lane,
    mesh_gate,
    split_translation_rtl,
)

ROOT = Path(__file__).resolve().parents[1]
C05 = ROOT / "data" / "cases" / "C05" / "manifest.json"


def _lanes():
    return load_lane(DEFAULT_LANES[0]), load_lane(DEFAULT_LANES[1])


def test_c05_exact_content_and_estimate():
    L, R = _lanes()
    # True physical displacement is (3, 2): exact content, no interpolation.
    assert np.array_equal(R[2:, 3:64], L[:-2, -64:-3])
    M, resp, (dx, dy) = estimate_translation_pair(L, R, 64, "x")
    assert resp >= 0.9
    assert abs(dx - 3.0) < 0.1 and abs(dy - 2.0) < 0.1
    # Sign contract: hardware offset S = -M[:, 2].
    S = -np.asarray(M)[:, 2]
    assert np.allclose(S, (dx, dy))
    assert abs(S[0] - 3.0) < 0.1 and abs(S[1] - 2.0) < 0.1


def test_ecc_refines_within_gate():
    L, R = _lanes()
    M, cc = estimate_affine_pair(L, R, 64, "x")
    assert cc >= 0.99
    S = -np.asarray(M)[:, 2]
    assert abs(S[0] - 3.0) <= 0.05 and abs(S[1] - 2.0) <= 0.05


def test_split_translation_roundtrip():
    rng = np.random.default_rng(5)
    vals = np.concatenate([rng.uniform(-40, 40, 200), [-3.0, -0.51, -0.49, 0.0, 2.999999, 3.000001]])
    for s in vals:
        r = split_translation_rtl(float(s), float(-s / 2), snap_tol=0.0)
        assert 0 <= r["FX"] < 65536 and 0 <= r["FY"] < 65536
        assert abs(r["IX"] + r["FX"] / 65536.0 - s) <= 1.0 / 65536.0 + 1e-12
        assert abs(r["IY"] + r["FY"] / 65536.0 - (-s / 2)) <= 1.0 / 65536.0 + 1e-12


def test_snap_thresholds_on_phase_and_ecc():
    L, R = _lanes()
    M_phase, _, _ = estimate_translation_pair(L, R, 64, "x")
    M_ecc, _ = estimate_affine_pair(L, R, 64, "x")
    for M in (M_phase, M_ecc):
        Sx, Sy = -M[0, 2], -M[1, 2]
        snapped = split_translation_rtl(Sx, Sy, snap_tol=0.10)
        assert (snapped["IX"], snapped["IY"], snapped["FX"], snapped["FY"]) == (3, 2, 0, 0)
        keep = split_translation_rtl(Sx, Sy, snap_tol=0.0)
        assert 0 <= keep["FX"] < 65536 and 0 <= keep["FY"] < 65536
    # Pin the documented fractional keep set for the phase estimate.
    keep = split_translation_rtl(-M_phase[0, 2], -M_phase[1, 2], snap_tol=0.0)
    assert (keep["IX"], keep["IY"], keep["FX"], keep["FY"]) == (2, 1, 62362, 65531)


def test_golden_gates_against_float_cubic():
    L, R = _lanes()
    snapped = float_gate(R, 3, 2, 0, 0)
    raw = float_gate(R, 2, 1, 62362, 65531)
    for g in (snapped, raw):
        assert g["psnr_db"] >= 50.0
        assert g["p99_9_dn"] <= 8.0

    from tools.export_mesh_nodes import identity_affine_nodes
    sx, sy = identity_affine_nodes(None, (2.9515710163874793, 1.9999281120306733), 512, 256)
    mesh = mesh_gate(R, sx, sy)
    assert mesh["psnr_db"] >= 50.0
    assert mesh["p99_9_dn"] <= 8.0


def test_exporter_vh_matches_json_and_reproducible(tmp_path):
    reg_path = tmp_path / "reg"
    reg, _ = export(DEFAULT_LANES[0], DEFAULT_LANES[1], 512, 256, 64, "phase",
                    0.05, reg_path, check=False)
    vh = _parse_vh(reg_path / "reg_params.vh")
    s, f = reg["snapped"], reg["floor"]
    assert vh["REG_IX_R"] == s["IX"] == 3
    assert vh["REG_IY_R"] == s["IY"] == 2
    assert vh["REG_FX_R"] == s["FX"] == 0
    assert vh["REG_FY_R"] == s["FY"] == 0
    assert (vh["REG_IX_R_RAW"], vh["REG_IY_R_RAW"], vh["REG_FX_R_RAW"],
            vh["REG_FY_R_RAW"]) == (2, 1, 62362, 65531)
    assert (vh["REG_OFF_RX"], vh["REG_OFF_RY"]) == (3, 2)
    json_reg = json.loads((reg_path / "registration.json").read_text(encoding="utf-8"))
    assert json_reg["snapped"] == s

    reg2, _ = export(DEFAULT_LANES[0], DEFAULT_LANES[1], 512, 256, 64, "phase",
                     0.05, tmp_path / "reg2", check=False)
    assert reg["sha256"] == reg2["sha256"]


def test_manifest_cross_check():
    if not C05.exists():
        return
    m = json.loads(C05.read_text(encoding="utf-8"))
    assert abs(float(m["injections"]["integer_shift"][0]) - 2.0) <= 0.1  # dy
    assert abs(float(m["injections"]["integer_shift"][1]) - 3.0) <= 0.1  # dx
