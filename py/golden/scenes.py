import numpy as np

from .config import Config


def smooth_noise(h: int, w: int, rng, scale: int = 16):
    gh, gw = h // scale + 2, w // scale + 2
    small = rng.normal(size=(gh, gw))
    ys = np.linspace(0, gh - 1, h)
    xs = np.linspace(0, gw - 1, w)
    y0 = np.floor(ys).astype(np.int64)
    x0 = np.floor(xs).astype(np.int64)
    y1 = np.minimum(y0 + 1, gh - 1)
    x1 = np.minimum(x0 + 1, gw - 1)
    wy = (ys - y0)[:, None]
    wx = (xs - x0)[None, :]
    return (
        small[np.ix_(y0, x0)] * (1 - wy) * (1 - wx)
        + small[np.ix_(y0, x1)] * (1 - wy) * wx
        + small[np.ix_(y1, x0)] * wy * (1 - wx)
        + small[np.ix_(y1, x1)] * wy * wx
    )


def make_scene(cfg: Config, kind: str, rng):
    h, w = cfg.height, cfg.width
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    base = cfg.bg_level * 65535.0

    if kind == "flat":
        img = np.full((h, w), base)
    elif kind == "dark":
        img = np.full((h, w), 0.10 * 65535.0)
    elif kind == "texture":
        img = base + 4000.0 * smooth_noise(h, w, rng)
        img += 1500.0 * np.sin(xx / 17.0) * np.cos(yy / 23.0)
    else:  # structured
        img = base + (xx / max(w - 1, 1) - 0.5) * 6000.0
        img += 2500.0 * np.sin(xx / 41.0 + yy / 29.0)
        img += 1200.0 * smooth_noise(h, w, rng)
        img[40:80, 60:180] += 5000.0
        img[h // 2 : h // 2 + 50, w // 2 : w // 2 + 120] -= 4000.0

    return np.clip(img, 0, 65535)


def add_targets(img, positions, peak: float = 80.0):
    h, w = img.shape
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    out = img.astype(np.float64).copy()
    for x, y, sigma in positions:
        out += peak * np.exp(-((xx - x) ** 2 + (yy - y) ** 2) / (2.0 * sigma * sigma))
    return out


def default_targets(cfg: Config):
    h, w = cfg.height, cfg.width
    x0 = cfg.lane_width - cfg.overlap  # seam start
    return [
        (int(0.12 * w), int(0.25 * h), 0.7),
        (int(0.30 * w), int(0.55 * h), 0.9),
        (int(x0 - 8), int(0.40 * h), 1.2),
        (int(x0 + 10), int(0.70 * h), 0.9),
        (int(x0 + 32), int(0.30 * h), 0.7),
        (int(0.72 * w), int(0.45 * h), 1.0),
        (int(0.86 * w), int(0.20 * h), 0.8),
        (int(0.55 * w), int(0.80 * h), 1.1),
    ]
