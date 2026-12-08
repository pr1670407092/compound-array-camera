import json
import zlib
from pathlib import Path

import numpy as np
from PIL import Image


def ensure_dir(path):
    Path(path).mkdir(parents=True, exist_ok=True)


def save_bin(path, arr: np.ndarray, dtype="<u2"):
    Path(path).write_bytes(np.ascontiguousarray(arr.astype(dtype)).tobytes())


def load_bin(path, shape, dtype="<u2"):
    arr = np.frombuffer(Path(path).read_bytes(), dtype=dtype)
    return arr.reshape(shape)


def crc32(arr: np.ndarray) -> int:
    return zlib.crc32(np.ascontiguousarray(arr).tobytes()) & 0xFFFFFFFF


def sha256_file(path) -> str:
    import hashlib

    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def save_png(path, arr: np.ndarray):
    img = (arr.astype(np.uint16) >> 8).astype(np.uint8)
    Image.fromarray(img).save(path)


def save_json(path, obj):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def save_coe(path, arr: np.ndarray, width: int = 4):
    flat = arr.reshape(-1)
    lines = ["memory_initialization_radix=16;", "memory_initialization_vector="]
    vals = [format(int(v), f"0{width}x") for v in flat]
    body = ",".join(vals) + ";"
    lines.append(body)
    Path(path).write_text("\n".join(lines) + "\n", encoding="ascii")


def save_params(path_prefix, params: dict):
    prefix = Path(path_prefix)
    np.save(str(prefix) + "_bias.npy", params["bias"])
    np.save(str(prefix) + "_gain.npy", params["gain"])
    save_bin(str(prefix) + "_bias.bin", np.rint(params["bias"]).astype(np.int16), dtype="<i2")
    save_bin(str(prefix) + "_gainq16.bin", np.rint(params["gain"] * 65536).astype(np.uint32), dtype="<u4")
