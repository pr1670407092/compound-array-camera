from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from a3bench import color, datasets


def test_8bit_png_is_not_scaled_by_4095(tmp_path):
    p = tmp_path / "gray8.png"
    Image.fromarray(np.full((8, 8, 3), 128, dtype=np.uint8), "RGB").save(p)
    rgb = color.load_png_linear(str(p))
    assert 0.48 < rgb.mean() < 0.52


def test_gehler_5d_row_and_black():
    root = datasets.RAW / "gehler_shi"
    if len(list(root.rglob("IMG_*.png"))) < 482:
        pytest.skip("full Gehler 568 not extracted")
    items = datasets.load_gehler(camera="5D", limit=1, downsample=16)
    assert items[0]["camera"] == "Canon-5D"
    assert items[0]["gt_row"] == 86
    assert items[0]["rgb"].shape[2] == 3


def test_gehler_step_keeps_row_mapping():
    root = datasets.RAW / "gehler_shi"
    if len(list(root.rglob("*.png"))) < 568:
        pytest.skip("full Gehler 568 not extracted")
    a = datasets.load_gehler(limit=3, step=1, downsample=16)
    b = datasets.load_gehler(limit=2, step=2, downsample=16)
    assert a[0]["name"] == b[0]["name"]
    assert a[2]["name"] == b[1]["name"]
    assert a[0]["gt_row"] == b[0]["gt_row"]
    assert a[2]["gt_row"] == b[1]["gt_row"]


def test_cube_plus_loader():
    root = datasets.RAW / "cube_plus"
    if len(list(root.rglob("*.[pP][nN][gG]"))) < 200:
        pytest.skip("Cube+ 200 not extracted")
    items = datasets.load_cube_plus(limit=1, downsample=16)
    assert items[0]["camera"] == "Cube+"
    assert items[0]["gt_row"] == 0
    assert items[0]["valid"].any()


def test_nus8_loader():
    root = datasets.RAW / "nus8"
    if len(list((root / "images").glob("*.PNG"))) < 60:
        pytest.skip("NUS-8 subset not downloaded")
    items = datasets.load_nus8(per_camera=1, downsample=16)
    assert len(items) == 8
    assert {it["camera"] for it in items} == {
        "Canon1DsMkIII", "Canon600D", "FujifilmXM1", "NikonD5200",
        "OlympusEPL6", "PanasonicGX1", "SamsungNX2000", "SonyA57",
    }
