"""Synthetic 12-bit faint-target sequences built on real Gehler-Shi backgrounds.

The benchmark deliberately separates the background (real sensor imagery) from
the targets and the sensor noise model, so that every method sees exactly the
same paired data.

Observed data note
------------------
In this checkout the Gehler-Shi PNGs under
``datasets/raw/gehler_shi/png`` are 8-bit RGB files that store the top 8 bits
of the original 12-bit linear signal.  Comparing ``8D5U5524.png`` with the
matching ``cache4/8D5U5524.npy`` gives a correlation of 0.96 and a value ratio
of ~256, i.e. ``x8 = x12 >> 8``.  The PNGs are therefore converted with
``x12 = x8 * 256``, the 8-bit analogue of the requested
``x12 = x16 * 4095 / 65535`` transform.  If a true 16-bit PNG is encountered
the 16-bit scaling is used instead.  The chosen conversion is recorded per
background and written into the report.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage as ndi

# py/trackbench/synth.py -> py -> photo
PROJECT = Path(__file__).resolve().parents[2]
RAW_ROOT = PROJECT / "datasets" / "raw" / "gehler_shi" / "png"

SIZE = 512
N_FRAMES = 32
N_TARGETS = 10
SNRS = (2.0, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0)
SEEDS = (0, 1, 2)
EVAL_START = 9  # first frame with a full causal history for every method
SHIFT_X = 0.2   # background translation, px/frame
SHIFT_Y = 0.0
CAL_SEED = 20240517


# ---------------------------------------------------------------------------
# backgrounds


@dataclass
class Background:
    name: str
    image: np.ndarray  # float32, 12-bit 0..4095
    source_mode: str
    path: str
    scale: float
    native_max: int = 0


def _to_12bit(im: Image.Image) -> tuple[np.ndarray, str, float, int]:
    """Convert a PIL image to a float32 12-bit luminance image."""
    if im.mode in ("I;16", "I;16B", "I;16L", "I"):
        a = np.asarray(im, dtype=np.float64)
        if a.ndim == 3:
            a = 0.2126 * a[..., 0] + 0.7152 * a[..., 1] + 0.0722 * a[..., 2]
        scale = 4095.0 / 65535.0
        kind = "16-bit"
    elif im.mode in ("RGB", "RGBA"):
        a = np.asarray(im.convert("RGB"), dtype=np.float64)
        a = 0.2126 * a[..., 0] + 0.7152 * a[..., 1] + 0.0722 * a[..., 2]
        scale = 256.0  # 8-bit file stores x12 >> 8
        kind = "8-bit RGB (top 8 bits of 12-bit)"
    elif im.mode in ("L", "LA"):
        a = np.asarray(im.convert("L"), dtype=np.float64)
        scale = 256.0
        kind = "8-bit grey (top 8 bits of 12-bit)"
    else:
        a = np.asarray(im.convert("RGB"), dtype=np.float64)
        a = 0.2126 * a[..., 0] + 0.7152 * a[..., 1] + 0.0722 * a[..., 2]
        scale = 256.0
        kind = f"{im.mode} converted to RGB (top 8 bits of 12-bit)"
    native_max = int(np.nanmax(a)) if a.size else 0
    return (a * scale).astype(np.float32), kind, scale, native_max


def _center_crop(a: np.ndarray, size: int) -> np.ndarray:
    if a.ndim != 2:
        raise ValueError(f"expected 2-D luminance, got {a.shape}")
    if a.shape[0] < size or a.shape[1] < size:
        raise ValueError(f"image {a.shape} smaller than crop {size}")
    y0 = (a.shape[0] - size) // 2
    x0 = (a.shape[1] - size) // 2
    return np.ascontiguousarray(a[y0:y0 + size, x0:x0 + size])


def _candidate_paths(root: Path) -> list[Path]:
    return sorted(
        p for p in root.rglob("*") if p.is_file() and p.suffix.lower() == ".png"
    )


def load_backgrounds(
    root: Path | str = RAW_ROOT,
    n: int = 4,
    size: int = SIZE,
    stretch: bool = True,
) -> list[Background]:
    """Load ``n`` 512x512 12-bit backgrounds from a deterministic sorted walk.

    The sorted list is sampled at evenly spaced indices so the four backgrounds
    come from different scenes rather than four near-identical exposures.
    Unreadable/small images are skipped and the next candidate is tried.

    The Gehler-Shi PNGs are 16-bit RGB; Pillow silently decodes them as 8-bit,
    which is not a faithful 12-bit input.  OpenCV is used first to read the true
    16-bit data.  With ``stretch=True`` the center crop is affinely normalized
    to 1-99% of its range for a display-like contrast (documented in the report);
    ``stretch=False`` keeps the true linear levels.
    """
    root = Path(root)
    paths = _candidate_paths(root)
    if not paths:
        raise FileNotFoundError(f"no PNGs under {root}")
    if n >= len(paths):
        idxs = list(range(len(paths)))
    elif n == 1:
        idxs = [0]
    else:
        idxs = [round(k * (len(paths) - 1) / (n - 1)) for k in range(n)]
    out: list[Background] = []
    tried: set[int] = set()
    cursor = 0
    while len(out) < n and len(tried) < len(paths):
        # proceed through the deterministic list, starting at the sampled
        # indices and then falling back to the next readable file
        i = idxs[len(out)] if len(out) < len(idxs) else (cursor % len(paths))
        while i in tried:
            i = (i + 1) % len(paths)
        tried.add(i)
        cursor = i + 1
        p = paths[i]
        try:
            import cv2

            raw = cv2.imread(str(p), cv2.IMREAD_UNCHANGED)
            if raw is None:
                raise ValueError("cv2 could not read")
            if raw.ndim == 2:
                raw = np.repeat(raw[:, :, None], 3, axis=2)
            elif raw.ndim == 3 and raw.shape[2] == 4:
                raw = raw[:, :, :3]
            if raw.ndim == 3 and raw.shape[2] == 3:
                raw = raw[:, :, ::-1]  # BGR -> RGB
            bits = 16 if raw.dtype == np.uint16 else 8
            a = (
                0.2126 * raw[..., 0]
                + 0.7152 * raw[..., 1]
                + 0.0722 * raw[..., 2]
            ).astype(np.float64)
            scale = 4095.0 / ((1 << bits) - 1)
            a *= scale
            kind = f"{bits}-bit RGB (cv2)"
            native_max = int(raw.max())
            crop = _center_crop(a, size)
            if stretch:
                lo, hi = np.percentile(crop, [1.0, 99.0])
                crop = (crop - lo) / max(hi - lo, 1.0) * 4095.0
                kind += ", 1-99% stretch"
        except Exception:
            try:
                with Image.open(p) as im:
                    im.load()
                    a, kind, scale, native_max = _to_12bit(im)
                crop = _center_crop(a, size)
            except Exception:
                continue
        out.append(
            Background(
                name=p.stem,
                image=np.clip(crop, 0.0, 4095.0).astype(np.float32),
                source_mode=kind,
                path=str(p),
                scale=scale,
                native_max=native_max,
            )
        )
    if len(out) < n:
        raise RuntimeError(f"only {len(out)} readable {size}x{size} backgrounds under {root}")
    return out


# ---------------------------------------------------------------------------
# sensor model


@dataclass
class SensorParams:
    read_sigma: float = 4.0          # LSB
    fpn_gain: float = 0.01           # 1% column gain
    fpn_offset: float = 2.0          # LSB column offset
    bad_fraction: float = 0.001      # 0.1% bad pixels
    seed: int = 12345


@dataclass
class SensorPattern:
    gain_col: np.ndarray  # (W,)
    offset_col: np.ndarray  # (W,)
    bad_mask: np.ndarray  # (H,W) bool
    bad_value: np.ndarray  # (H,W) float32


def make_sensor_pattern(h: int, w: int, rng: np.random.Generator, params: SensorParams) -> SensorPattern:
    gain_col = (1.0 + params.fpn_gain * rng.standard_normal(w)).astype(np.float32)
    offset_col = (params.fpn_offset * rng.standard_normal(w)).astype(np.float32)
    bad_mask = rng.random((h, w)) < params.bad_fraction
    # Dead (stuck-at-zero) pixels.  Hot pixels would require the stage-1
    # bad-pixel correction that is outside this detection-method benchmark;
    # dead pixels are the conservative choice that does not manufacture
    # positive outliers for every method.
    bad_value = np.zeros((h, w), dtype=np.float32)
    return SensorPattern(gain_col, offset_col, bad_mask, bad_value)


def apply_sensor(
    scene: np.ndarray,
    rng: np.random.Generator,
    pattern: SensorPattern,
    params: SensorParams,
) -> np.ndarray:
    """Poisson shot noise -> column FPN -> bad pixels -> read noise -> 12-bit."""
    lam = np.clip(scene, 0.0, None)
    y = rng.poisson(lam).astype(np.float32)
    y *= pattern.gain_col[None, :]
    y += pattern.offset_col[None, :]
    if pattern.bad_mask.any():
        y[pattern.bad_mask] = pattern.bad_value[pattern.bad_mask]
    y += rng.standard_normal(y.shape, dtype=np.float32) * params.read_sigma
    return np.clip(np.rint(y), 0.0, 4095.0).astype(np.uint16)


def shifted_background(bg: Background, t: int) -> np.ndarray:
    """Subpixel background translation for frame ``t`` (order=3 spline)."""
    if t == 0:
        return bg.image.copy()
    out = ndi.shift(
        bg.image,
        shift=(SHIFT_Y * t, SHIFT_X * t),
        order=3,
        mode="reflect",
        prefilter=True,
    )
    return np.clip(out, 0.0, 4095.0).astype(np.float32)


def _seed_sequence(*values: int) -> np.random.SeedSequence:
    return np.random.SeedSequence([int(v) & 0x7FFFFFFF for v in values])


_SENSOR_PATTERN_CACHE: dict[tuple, SensorPattern] = {}


def sensor_pattern_for(bg: Background, params: SensorParams | None = None) -> SensorPattern:
    """Fixed-pattern noise/bad-pixel map shared by calibration and sequences.

    A real camera has one fixed pattern; using a different FPN/bad-pixel map
    for the noise-only calibration frames and the target frames would bias the
    per-pixel threshold.  The pattern is therefore keyed by background, not by
    sequence seed.
    """
    params = params or SensorParams()
    key = (
        bg.name,
        float(params.read_sigma),
        float(params.fpn_gain),
        float(params.fpn_offset),
        float(params.bad_fraction),
    )
    if key not in _SENSOR_PATTERN_CACHE:
        bg_tag = sum(ord(c) for c in bg.name)
        rng = np.random.default_rng(_seed_sequence(CAL_SEED, bg_tag, 4242))
        _SENSOR_PATTERN_CACHE[key] = make_sensor_pattern(
            bg.image.shape[0], bg.image.shape[1], rng, params
        )
    return _SENSOR_PATTERN_CACHE[key]


def make_noise_frames(
    bg: Background,
    n_frames: int = 20,
    seed: int = CAL_SEED,
    params: SensorParams | None = None,
) -> tuple[np.ndarray, SensorPattern]:
    """Noise-only sequence with the same background motion and sensor model."""
    params = params or SensorParams()
    bg_tag = sum(ord(c) for c in bg.name)  # stable across processes
    rng = np.random.default_rng(_seed_sequence(seed, bg_tag, 991))
    pattern = sensor_pattern_for(bg, params)
    frames = np.empty((n_frames, *bg.image.shape), dtype=np.uint16)
    for t in range(n_frames):
        frames[t] = apply_sensor(shifted_background(bg, t), rng, pattern, params)
    return frames, pattern


# ---------------------------------------------------------------------------
# targets


@dataclass
class TargetTraj:
    tid: int
    kind: str  # inside | enter | exit
    x0: float
    y0: float
    vx: float
    vy: float
    ax: float
    ay: float
    psf_sigma: float

    def position(self, t: float) -> tuple[float, float]:
        return (
            self.x0 + self.vx * t + 0.5 * self.ax * t * t,
            self.y0 + self.vy * t + 0.5 * self.ay * t * t,
        )


@dataclass
class Sequence:
    frames: np.ndarray  # (T,H,W) uint16 0..4095
    truth: list[list[tuple[float, float, int]]]  # per frame (x, y, target id)
    snr: float
    seed: int
    background: str
    noise_sigma: float
    psf_sigma: np.ndarray
    target_kinds: list[str]
    meta: dict = field(default_factory=dict)


def _make_trajectories(
    rng: np.random.Generator,
    h: int,
    w: int,
    n_targets: int,
    n_frames: int,
) -> list[TargetTraj]:
    """7 always-inside, 2 entering, 1 exiting target (documented mix)."""
    margin = 24.0
    kinds = ["inside"] * 7 + ["enter", "enter", "exit"]
    if n_targets != len(kinds):
        # generic fallback for tests / reduced runs
        kinds = (["inside"] * n_targets)
    trajs: list[TargetTraj] = []
    for tid, kind in enumerate(kinds[:n_targets]):
        sigma = float(rng.uniform(0.8, 1.2))
        if kind == "inside":
            x0 = float(rng.uniform(margin, w - margin))
            y0 = float(rng.uniform(margin, h - margin))
            speed = float(rng.uniform(0.3, 1.5))
            ang = float(rng.uniform(0.0, 2.0 * np.pi))
            vx, vy = speed * np.cos(ang), speed * np.sin(ang)
            acc = float(rng.uniform(0.0, 0.02))
            aang = float(rng.uniform(0.0, 2.0 * np.pi))
            ax, ay = acc * np.cos(aang), acc * np.sin(aang)
        elif kind == "enter":
            edge = int(rng.integers(0, 4))
            entry = int(rng.integers(4, 13))  # enters at this frame
            speed = float(rng.uniform(0.6, 1.4))
            if edge == 0:  # left
                x0, y0 = -speed * entry, float(rng.uniform(margin, h - margin))
                vx, vy = speed, 0.0
            elif edge == 1:  # right
                x0, y0 = w + speed * entry, float(rng.uniform(margin, h - margin))
                vx, vy = -speed, 0.0
            elif edge == 2:  # top
                x0, y0 = float(rng.uniform(margin, w - margin)), -speed * entry
                vx, vy = 0.0, speed
            else:  # bottom
                x0, y0 = float(rng.uniform(margin, w - margin)), h + speed * entry
                vx, vy = 0.0, -speed
            ax = ay = 0.0
        else:  # exit
            edge = int(rng.integers(0, 4))
            exit_t = int(rng.integers(18, max(19, n_frames - 1)))
            speed = float(rng.uniform(1.0, 1.5))
            if edge == 0:  # left
                x0 = speed * exit_t
                y0 = float(rng.uniform(margin, h - margin))
                vx, vy = -speed, 0.0
            elif edge == 1:  # right
                x0 = w - speed * exit_t
                y0 = float(rng.uniform(margin, h - margin))
                vx, vy = speed, 0.0
            elif edge == 2:  # top
                x0 = float(rng.uniform(margin, w - margin))
                y0 = speed * exit_t
                vx, vy = 0.0, -speed
            else:  # bottom
                x0 = float(rng.uniform(margin, w - margin))
                y0 = h - speed * exit_t
                vx, vy = 0.0, speed
            # keep the launch point inside the 24 px margin
            x0 = float(np.clip(x0, margin, w - margin))
            y0 = float(np.clip(y0, margin, h - margin))
            ax = ay = 0.0
        trajs.append(TargetTraj(tid, kind, x0, y0, vx, vy, ax, ay, sigma))
    return trajs


def render_gaussian_patch(
    image: np.ndarray,
    x: float,
    y: float,
    sigma: float,
    amplitude: float,
) -> None:
    """Add a subpixel Gaussian PSF with the given peak amplitude, in place."""
    h, w = image.shape
    rad = int(np.ceil(4.0 * sigma)) + 1
    x0 = max(0, int(np.floor(x)) - rad)
    x1 = min(w, int(np.ceil(x)) + rad + 1)
    y0 = max(0, int(np.floor(y)) - rad)
    y1 = min(h, int(np.ceil(y)) + rad + 1)
    if x0 >= x1 or y0 >= y1:
        return
    yy, xx = np.mgrid[y0:y1, x0:x1]
    patch = amplitude * np.exp(
        -((xx.astype(np.float32) - x) ** 2 + (yy.astype(np.float32) - y) ** 2)
        / (2.0 * sigma * sigma)
    )
    image[y0:y1, x0:x1] += patch.astype(np.float32)


_NOISE_SIGMA_CACHE: dict[tuple[str, float], float] = {}


def estimate_noise_sigma(
    bg: Background,
    params: SensorParams | None = None,
    n_frames: int = 20,
) -> float:
    """Clutter-referenced noise sigma: spatial std of a noise-only frame, LSB.

    A temporal std would be dominated by the dark majority of pixels (~3-4 LSB)
    and would make every target far below the real background clutter.  The
    spatial std of a sensor-noise-only frame includes both the background
    structure and the sensor noise, so ``SNR * noise_sigma`` is a peak SNR
    referenced to what a detector actually has to reject.  This definition is
    stated in the report; read noise itself is still 4 LSB in the sensor model.
    """
    params = params or SensorParams()
    key = (bg.name, float(params.read_sigma), float(params.fpn_gain))
    if key in _NOISE_SIGMA_CACHE:
        return _NOISE_SIGMA_CACHE[key]
    frames, _ = make_noise_frames(bg, n_frames=n_frames, seed=CAL_SEED + 17, params=params)
    spatial = [float(np.std(f.astype(np.float32))) for f in frames]
    sigma = float(np.median(spatial))
    sigma = max(sigma, 1.0)
    _NOISE_SIGMA_CACHE[key] = sigma
    return sigma


def make_sequence(
    bg: Background,
    snr: float,
    seed: int,
    n_frames: int = N_FRAMES,
    n_targets: int = N_TARGETS,
    params: SensorParams | None = None,
    noise_sigma: float | None = None,
) -> Sequence:
    """Generate a paired synthetic sequence at a requested peak SNR."""
    params = params or SensorParams()
    h, w = bg.image.shape
    if noise_sigma is None:
        noise_sigma = estimate_noise_sigma(bg, params)
    # unique, deterministic stream per (background, seed, snr)
    bg_tag = sum(ord(c) for c in bg.name)
    rng = np.random.default_rng(
        _seed_sequence(seed, int(round(snr * 10)), bg_tag, 4097)
    )
    pattern = sensor_pattern_for(bg, params)
    trajs = _make_trajectories(rng, h, w, n_targets, n_frames)
    amplitude = float(snr) * noise_sigma

    frames = np.empty((n_frames, h, w), dtype=np.uint16)
    truth: list[list[tuple[float, float, int]]] = []
    for t in range(n_frames):
        scene = shifted_background(bg, t)
        present: list[tuple[float, float, int]] = []
        for tr in trajs:
            x, y = tr.position(t)
            # render if any part of the PSF can touch the image
            if -4 * tr.psf_sigma <= x < w + 4 * tr.psf_sigma and -4 * tr.psf_sigma <= y < h + 4 * tr.psf_sigma:
                render_gaussian_patch(scene, x, y, tr.psf_sigma, amplitude)
            if 0.0 <= x < w and 0.0 <= y < h:
                present.append((float(x), float(y), tr.tid))
        truth.append(present)
        frames[t] = apply_sensor(scene, rng, pattern, params)

    return Sequence(
        frames=frames,
        truth=truth,
        snr=float(snr),
        seed=int(seed),
        background=bg.name,
        noise_sigma=float(noise_sigma),
        psf_sigma=np.array([tr.psf_sigma for tr in trajs], dtype=np.float32),
        target_kinds=[tr.kind for tr in trajs],
        meta={
            "n_frames": n_frames,
            "n_targets": n_targets,
            "shift_x": SHIFT_X,
            "shift_y": SHIFT_Y,
            "amplitude_lsb": amplitude,
            "sensor": params.__dict__.copy(),
        },
    )


def truth_count(seq: Sequence, eval_start: int = EVAL_START) -> int:
    return sum(len(seq.truth[t]) for t in range(eval_start, len(seq.frames)))
