"""Export module-level stage-1 stimuli and bit-exact reference maps."""

import json
from pathlib import Path

import numpy as np

from .inject import vignette_map
from .rtl_ref import (
    photometric_rtl,
    vignette_grid_q16,
    vignette_rtl_current,
    vignette_rtl_fixed,
)

ROOT = Path(__file__).resolve().parent.parent
CASES = ROOT / "data" / "cases"
OUT = ROOT / "data" / "stage1"
W = 512
H = 256
NODES = 64

# Photometric regression point, matching the C06 correction inverse.
PHOTO_GAIN_Q12 = 4452
PHOTO_OFFSET = -130


def _hex(path, values, digits):
    with open(path, "w", encoding="ascii") as f:
        for v in np.asarray(values).reshape(-1):
            f.write(f"{int(v):0{digits}x}\n")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    lane = np.frombuffer((CASES / "C04" / "laneL.bin").read_bytes(), dtype="<u2")
    lane = lane.reshape(H, W).copy()

    vmap = vignette_map(H, W, corner=0.60)
    grid = vignette_grid_q16(vmap, NODES)

    ref_cur = vignette_rtl_current(lane, grid, NODES)
    ref_fix = vignette_rtl_fixed(lane, grid, NODES)
    ref_photo = photometric_rtl(lane, PHOTO_GAIN_Q12, PHOTO_OFFSET)

    _hex(OUT / "lane.mem", lane, 4)
    _hex(OUT / "vmap_grid.mem", grid, 5)
    _hex(OUT / "ref_vig_cur.mem", ref_cur, 4)
    _hex(OUT / "ref_vig_fix.mem", ref_fix, 4)
    _hex(OUT / "ref_photo.mem", ref_photo, 4)

    diff = np.abs(ref_cur.astype(np.int32) - ref_fix.astype(np.int32))
    manifest = {
        "shape": [H, W],
        "nodes": NODES,
        "photo_gain_q12": PHOTO_GAIN_Q12,
        "photo_offset": PHOTO_OFFSET,
        "vignette_current_vs_fixed": {
            "mismatch_pixels": int((diff != 0).sum()),
            "max_abs": int(diff.max()),
            "first_row_diff": int(np.argmax(diff.any(axis=1))),
        },
    }
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
