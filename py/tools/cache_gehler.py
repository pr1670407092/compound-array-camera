"""Build a downsample=4 uint16 cache for the full Gehler-Shi 568 set."""

import concurrent.futures
import json
from pathlib import Path

import numpy as np

from a3bench import color, datasets

ROOT = datasets.RAW / "gehler_shi"
CACHE = ROOT / "cache4"


def build_one(item):
    name, path, black, cam, row = item
    out = CACHE / f"{Path(name).stem}.npy"
    if out.exists():
        return f"skip {name}"
    raw, _ = color.load_png_u16(str(path))
    small = np.ascontiguousarray(raw[::4, ::4, :])
    np.save(out, small)
    return f"ok {name} {small.shape}"


def main():
    CACHE.mkdir(parents=True, exist_ok=True)
    manifest = datasets._gehler_manifest(ROOT)
    one, five = datasets._gehler_image_groups(ROOT)
    items = []
    for p in one:
        items.append((p.name, p, 0.0, "Canon-1D", manifest["rows"][p.name]))
    for p in five:
        items.append((p.name, p, 129.0, "Canon-5D", manifest["rows"][p.name]))
    meta = [{"name": n, "camera": c, "gt_row": r, "black": b} for n, _, b, c, r in items]
    (CACHE / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    with concurrent.futures.ProcessPoolExecutor(max_workers=16) as ex:
        for msg in ex.map(build_one, items):
            print(msg, flush=True)


if __name__ == "__main__":
    main()
