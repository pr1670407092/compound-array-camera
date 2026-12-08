import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "sim" / "regress" / "cal_dual_stats" / "xsim.log"


def test_dual_stats_log():
    if not LOG.exists():
        pytest.skip("run stage1_regress.py --no-export cal_dual_stats first")
    p = subprocess.run(
        [sys.executable, "-m", "tools.check_dual_stats"],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert p.returncode == 0, p.stdout + p.stderr
    assert "DUAL_STATS_CHECK PASS" in p.stdout
