"""Synthetic linear colour scenes and Bayer mosaics with known illuminant GT.

The sensor model is the standard von Kries diagonal model: linear camera RGB
``I = R * L`` with reflectance ``R`` (canonical equal-energy white) and
illuminant ``L`` (G=1).  This is the same assumption every white-balance
estimator makes, so it is a fair testbed and it keeps the GT exact.
"""

from __future__ import annotations

import numpy as np

FS = 65535

# X-Rite ColorChecker sRGB (D65, 8-bit) - public reference values.
MACBETH_SRGB = np.array(
    [
        [115, 82, 68], [194, 150, 130], [98, 122, 157], [87, 108, 67],
        [133, 128, 177], [103, 189, 170], [214, 126, 44], [80, 91, 166],
        [193, 90, 99], [94, 60, 108], [157, 188, 64], [224, 163, 46],
        [56, 61, 150], [70, 148, 73], [175, 54, 60], [231, 199, 31],
        [187, 86, 149], [8, 133, 161], [243, 243, 242], [200, 200, 200],
        [160, 160, 160], [122, 122, 121], [85, 85, 85], [52, 52, 52],
    ],
    dtype=np.float64,
)


def srgb_to_linear(x):
    x = np.clip(np.asarray(x, dtype=np.float64), 0.0, 1.0)
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def linear_to_srgb(x):
    x = np.clip(np.asarray(x, dtype=np.float64), 0.0, 1.0)
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * x ** (1 / 2.4) - 0.055)


def planckian_xy(temp_k: float) -> tuple[float, float]:
    """CIE 1960 uv -> xy via Krystek's rational approximation (1000-15000 K)."""
    t = float(np.clip(temp_k, 1000.0, 15000.0))
    u = (0.860117757 + 1.54118254e-4 * t + 1.28641212e-7 * t * t) / (
        1.0 + 8.42420235e-4 * t + 7.08145163e-7 * t * t
    )
    v = (0.317398726 + 4.22806245e-5 * t + 4.20481691e-8 * t * t) / (
        1.0 - 2.89741816e-5 * t + 1.61456053e-7 * t * t
    )
    den = 2.0 * u - 8.0 * v + 4.0
    return 3.0 * u / den, 2.0 * v / den


_RGB2XYZ = np.array(
    [
        [0.4124564, 0.3575761, 0.1804375],
        [0.2126729, 0.7151522, 0.0721750],
        [0.0193339, 0.1191920, 0.9503041],
    ]
)
_XYZ2RGB = np.linalg.inv(_RGB2XYZ)


def planckian_linear_rgb(temp_k: float, normalize_g: bool = True) -> np.ndarray:
    """Black-body illuminant as linear sRGB, optionally scaled to G=1."""
    x, y = planckian_xy(temp_k)
    xyz = np.array([x / y, 1.0, (1.0 - x - y) / y])
    rgb = _XYZ2RGB @ xyz
    rgb = np.clip(rgb, 0.0, None)
    if normalize_g:
        rgb = rgb / max(rgb[1], 1e-9)
    return rgb


def macbeth_linear():
    return srgb_to_linear(MACBETH_SRGB / 255.0)


def hsv_to_rgb(h, s, v):
    h = np.asarray(h, dtype=np.float64) % 1.0
    s = np.clip(np.asarray(s, dtype=np.float64), 0.0, 1.0)
    v = np.clip(np.asarray(v, dtype=np.float64), 0.0, 1.0)
    hh = h * 6.0
    i = np.floor(hh).astype(int) % 6
    f = hh - np.floor(hh)
    p = v * (1.0 - s)
    q = v * (1.0 - f * s)
    t = v * (1.0 - (1.0 - f) * s)
    r = np.select([i == 0, i == 1, i == 2, i == 3, i == 4], [v, q, p, p, t], default=v)
    g = np.select([i == 0, i == 1, i == 2, i == 3, i == 4], [t, v, v, q, p], default=p)
    b = np.select([i == 0, i == 1, i == 2, i == 3, i == 4], [p, p, t, v, v], default=q)
    return np.stack([r, g, b], axis=-1)


def _shading(h: int, w: int, strength: float = 0.25):
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    gx = xx / max(w - 1, 1)
    gy = yy / max(h - 1, 1)
    return 1.0 - strength * (0.6 * gx + 0.4 * gy)


def make_patch_scene(patch: int = 32, border: int = 2, shading: float = 0.0):
    """6x4 Macbeth patches as linear reflectance, with optional shading."""
    refl = macbeth_linear().reshape(4, 6, 3)
    refl = np.repeat(np.repeat(refl, patch, axis=0), patch, axis=1)
    if border:
        refl = np.pad(refl, ((border, border), (border, border), (0, 0)), mode="edge")
    if shading:
        refl = refl * _shading(refl.shape[0], refl.shape[1], shading)[..., None]
    return refl


def make_hue_scene(patch: int = 32, n_hues: int = 12, shading: float = 0.0):
    """12 saturated hues + white/greys; linear reflectance."""
    blocks = []
    vals = [0.85, 0.55, 0.30, 0.12]
    for row, v in enumerate(vals[:3]):
        row_blocks = []
        for col in range(6):
            idx = row * 6 + col
            if idx < n_hues:
                rgb = hsv_to_rgb(np.array(idx / n_hues), 0.75, v)
            else:
                rgb = np.full(3, v)
            row_blocks.append(np.broadcast_to(rgb, (patch, patch, 3)))
        blocks.append(np.concatenate(row_blocks, axis=1))
    # grey row: white to black
    grey = np.concatenate(
        [np.full((patch, patch, 3), float(g)) for g in np.linspace(0.9, 0.04, 6)],
        axis=1,
    )
    blocks.append(grey)
    refl = np.concatenate(blocks, axis=0)
    refl = srgb_to_linear(refl)
    if shading:
        refl = refl * _shading(refl.shape[0], refl.shape[1], shading)[..., None]
    return refl


def make_mono_scene(hue: float, size: int = 128, texture: float = 0.08, rng=None):
    """Large single-colour area: the classic gray-world failure case."""
    rng = np.random.default_rng(0) if rng is None else rng
    base = srgb_to_linear(hsv_to_rgb(np.array(hue), 0.75, 0.55))
    refl = np.broadcast_to(base, (size, size, 3)).copy()
    if texture:
        n = rng.normal(size=(size // 8 + 2, size // 8 + 2, 3))
        n = np.kron(n, np.ones((8, 8, 1)))[:size, :size, :]
        refl = np.clip(refl * (1.0 + texture * n), 0.0, 1.0)
    return refl


def make_random_scene(h: int = 128, w: int = 128, rng=None, colorfulness: float = 0.35):
    """Smooth random reflectance field, mean near 0.28."""
    rng = np.random.default_rng(1) if rng is None else rng
    gh, gw = h // 16 + 2, w // 16 + 2
    small = rng.normal(0.0, 1.0, size=(gh, gw, 3))
    ys = np.linspace(0, gh - 1, h)
    xs = np.linspace(0, gw - 1, w)
    y0 = np.floor(ys).astype(int)
    x0 = np.floor(xs).astype(int)
    y1 = np.minimum(y0 + 1, gh - 1)
    x1 = np.minimum(x0 + 1, gw - 1)
    wy = (ys - y0)[:, None, None]
    wx = (xs - x0)[None, :, None]
    field = (
        small[np.ix_(y0, x0)] * (1 - wy) * (1 - wx)
        + small[np.ix_(y0, x1)] * (1 - wy) * wx
        + small[np.ix_(y1, x0)] * wy * (1 - wx)
        + small[np.ix_(y1, x1)] * wy * wx
    )
    lum = 0.30 + 0.16 * field.mean(axis=2, keepdims=True)
    chroma = colorfulness * field
    refl = np.clip(lum + chroma, 0.01, 0.95)
    return refl


def expose(reflectance, illum, exposure: float = 1.0):
    """Linear camera RGB before clipping: R * L * exposure."""
    return np.asarray(reflectance, dtype=np.float64) * np.asarray(illum, dtype=np.float64) * exposure


def capture_u16(rgb, shot_gain: float = 2e-5, read_sigma: float = 5e-4, rng=None, clip: float = 0.98):
    """Add shot+read noise, clip, quantize to U16. Returns (u16, valid mask)."""
    rng = np.random.default_rng(0) if rng is None else rng
    x = np.clip(np.asarray(rgb, dtype=np.float64), 0.0, None)
    sigma = np.sqrt(np.maximum(x, 0.0) * shot_gain) + read_sigma
    y = x + rng.normal(0.0, 1.0, size=x.shape) * sigma
    valid = np.all((y < clip) & (y > 0.002), axis=2)
    y = np.clip(y, 0.0, clip)
    return np.rint(y * FS).astype(np.uint16), valid


def mosaic_rggb(rgb, gr_gain: float = 1.0, gb_gain: float = 1.0):
    """Sample linear RGB into an RGGB mosaic, with independent Gr/Gb gains."""
    rgb = np.asarray(rgb, dtype=np.float64)
    h, w = rgb.shape[:2]
    h -= h % 2
    w -= w % 2
    rgb = rgb[:h, :w]
    m = np.empty((h, w), dtype=np.float64)
    m[0::2, 0::2] = rgb[0::2, 0::2, 0]  # R
    m[0::2, 1::2] = rgb[0::2, 1::2, 1] * gr_gain
    m[1::2, 0::2] = rgb[1::2, 0::2, 1] * gb_gain
    m[1::2, 1::2] = rgb[1::2, 1::2, 2]  # B
    return m, rgb


def bayer_planes(mosaic):
    """Return R, Gr, Gb, B planes (each H/2 x W/2)."""
    return (
        mosaic[0::2, 0::2],
        mosaic[0::2, 1::2],
        mosaic[1::2, 0::2],
        mosaic[1::2, 1::2],
    )


def bayer_phase_means(mosaic, mask=None):
    r, gr, gb, b = bayer_planes(mosaic)
    if mask is not None:
        vr, vgr, vgb, vb = bayer_planes(mask)
    else:
        vr = vgr = vgb = vb = None
    mr = r.mean() if vr is None else (r[vr].mean() if vr.any() else 1.0)
    mgr = gr.mean() if vgr is None else (gr[vgr].mean() if vgr.any() else 1.0)
    mgb = gb.mean() if vgb is None else (gb[vgb].mean() if vgb.any() else 1.0)
    mb = b.mean() if vb is None else (b[vb].mean() if vb.any() else 1.0)
    return np.array([mr, 0.5 * (mgr + mgb), mb])


def bayer_phase_sog(mosaic, p: float = 6.0, mask=None):
    r, gr, gb, b = (np.clip(x, 0.0, 1.0) for x in bayer_planes(mosaic))
    if mask is not None:
        vr, vgr, vgb, vb = bayer_planes(mask)
    else:
        vr = vgr = vgb = vb = None
    er = np.mean(r**p) if vr is None else (np.mean(r[vr] ** p) if vr.any() else 1.0)
    egr = np.mean(gr**p) if vgr is None else (np.mean(gr[vgr] ** p) if vgr.any() else 1.0)
    egb = np.mean(gb**p) if vgb is None else (np.mean(gb[vgb] ** p) if vgb.any() else 1.0)
    eb = np.mean(b**p) if vb is None else (np.mean(b[vb] ** p) if vb.any() else 1.0)
    return np.array([er ** (1.0 / p), (0.5 * (egr + egb)) ** (1.0 / p), eb ** (1.0 / p)])


def to_u16(x):
    return np.rint(np.clip(x, 0.0, 1.0) * FS).astype(np.uint16)


def load_png_u16(path: str):
    """Read a PNG as raw integer counts (H,W,C) plus bit depth, no scaling."""
    try:
        import cv2

        arr = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
        if arr is not None:
            if arr.ndim == 2:
                arr = np.repeat(arr[:, :, None], 3, axis=2)
            elif arr.ndim == 3 and arr.shape[2] == 4:
                arr = arr[:, :, :3]
            if arr.ndim == 3 and arr.shape[2] == 3:
                arr = np.ascontiguousarray(arr[:, :, ::-1])  # BGR -> RGB
            bits = 16 if arr.dtype == np.uint16 else 8
            return arr, bits
    except Exception:
        pass

    import png

    w, h, rows, info = png.Reader(filename=str(path)).read()
    arr = np.vstack([np.asarray(row, dtype=np.uint16) for row in rows]).reshape(h, w, -1)
    if arr.shape[2] == 1:
        arr = np.repeat(arr, 3, axis=2)
    elif arr.shape[2] > 3:
        arr = arr[:, :, :3]
    return arr, int(info.get("bitdepth", 16))


def load_png_linear(path: str, black: float = 0.0, white: float | None = None):
    """Read a (possibly 16-bit) PNG into linear [0,1] float, preserving depth."""
    arr, bits = load_png_u16(path)
    arr = arr.astype(np.float64)
    if white is None:
        white = float((1 << bits) - 1)
    return np.clip((arr - black) / max(white - black, 1.0), 0.0, 1.0)
