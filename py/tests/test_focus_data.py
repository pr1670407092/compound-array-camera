import numpy as np
import pytest
from scipy.ndimage import shift

from a3bench import af, focus_data


def test_hci_refocus_aligns_known_shift():
    h = w = 64
    yy, xx = np.mgrid[0:h, 0:w]
    base = 0.5 + 0.5 * np.cos(2 * np.pi * (xx / 8 + yy / 11))
    disp = 2.0
    views = [
        shift(base, (-(i // 9 - 4) * disp, -(i % 9 - 4) * disp), order=3, mode="nearest")
        for i in range(81)
    ]
    sharp = focus_data.hci_refocus(views, disp, downsample=1)
    blur = focus_data.hci_refocus(views, 0.0, downsample=1)
    assert af.fv_tenengrad(sharp) > 3 * af.fv_tenengrad(blur)


def test_af_accepts_rgb_8bit():
    img = np.zeros((32, 32, 3), dtype=np.uint8)
    img[8:24, 8:24, 1] = 200
    assert af.fv_tenengrad(img) > 0
    assert af.fv_laplacian(img) > 0
    assert af.fv_brenner(img) > 0


def test_hci_views_and_pfm():
    if not (focus_data.HCI / "stripes").exists():
        pytest.skip("HCI stripes not downloaded")
    views, disp = focus_data.load_hci_views("stripes", downsample=8)
    assert len(views) == 81
    assert views[0].ndim == 2
    assert disp.shape == views[0].shape
    assert float(disp.min()) < float(disp.max())


def test_real_mff_sets():
    if not focus_data.REAL_MFF.exists():
        pytest.skip("Real-MFF not extracted")
    sets = focus_data.real_mff_sets(3)
    assert len(sets) == 3
    for a, b, f in sets:
        assert a.exists() and b.exists() and f.exists()
