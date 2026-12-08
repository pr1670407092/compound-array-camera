import numpy as np

from golden.cases import run_case
from golden.config import Config


def _run(tmp_path, name):
    cfg = Config(height=64, seed=1234)
    return run_case(name, cfg, tmp_path)


def test_c01_bypass_is_exact(tmp_path):
    metrics = _run(tmp_path, "C01")
    out = np.frombuffer((tmp_path / "cases" / "C01" / "out.bin").read_bytes(), dtype="<u2")
    base = np.frombuffer((tmp_path / "cases" / "C01" / "gt_base.bin").read_bytes(), dtype="<u2")
    assert np.array_equal(out, base)
    assert metrics["max_abs"] == 0


def test_c05_integer_shift_exact(tmp_path):
    metrics = _run(tmp_path, "C05")
    assert metrics["max_abs_interior"] == 0


def test_c03_column_nuc_reduces_fpn(tmp_path):
    metrics = _run(tmp_path, "C03")
    assert metrics["col_sigma_ratio"] > 10.0


def test_c06_photometric_residual(tmp_path):
    metrics = _run(tmp_path, "C06")
    assert metrics["max_abs"] <= 2


def test_c07_full_chain_psnr(tmp_path):
    metrics = _run(tmp_path, "C07")
    assert metrics["psnr"] > 40.0
