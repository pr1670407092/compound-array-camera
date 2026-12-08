"""AE scene sequences, meters and controllers (digital-gain L1 loop)."""

from __future__ import annotations

import numpy as np

from . import color

TARGET = 0x7333 / 65535.0  # 0.4500 FS, matches the current RTL demo target
GAIN_MIN = 0x0400 / 4096.0
GAIN_MAX = 0x8000 / 4096.0
CLIP_DN = 0xF000
UNDER_DN = 0x0400


def make_scene(kind: str, size: int = 160, seed: int = 0) -> np.ndarray:
    """Scene radiance in [0,1]; no sensor gain applied."""
    rng = np.random.default_rng(seed)
    h = w = size
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    tex = rng.normal(0.0, 1.0, size=(h // 8 + 2, w // 8 + 2))
    tex = np.kron(tex, np.ones((8, 8)))[:h, :w]
    tex = 0.02 * tex

    if kind == "bright_sky":
        sky = 0.80 - 0.55 * (yy / (h - 1))
        img = sky + 0.04 * np.sin(xx / 13.0) + tex
    elif kind == "backlit":
        img = np.full((h, w), 0.06) + tex
        y0, y1 = int(0.20 * h), int(0.75 * h)
        x0, x1 = int(0.55 * w), int(0.95 * w)
        img[y0:y1, x0:x1] = 0.90
        img[int(0.35 * h) : int(0.55 * h), int(0.62 * w) : int(0.80 * w)] = 0.98
    elif kind == "lowlight":
        img = 0.03 + 0.01 * np.sin(xx / 7.0 + yy / 11.0) + 0.004 * tex
    elif kind == "highlight":
        img = np.full((h, w), 0.24) + 0.03 * tex
        idx = rng.choice(h * w, size=int(0.05 * h * w), replace=False)
        img.ravel()[idx] = 0.95
    elif kind == "flat":
        img = np.full((h, w), 0.35) + tex
    elif kind == "texture":
        img = 0.30 + 0.06 * np.sin(xx / 17.0) * np.cos(yy / 23.0) + 0.08 * tex
    elif kind == "hdr":
        img = 10.0 ** (-2.3 + 2.1 * (1.0 - yy / (h - 1))) + tex
    else:
        raise ValueError(kind)
    return np.clip(img, 1e-4, 1.0)


def exposure_profile(kind: str, frames: int, fps: float = 30.0) -> np.ndarray:
    """Relative scene illumination over time (6x step, ramp, flicker, scene cut)."""
    t = np.arange(frames)
    if kind in ("step", "step_updown"):
        e = np.ones(frames)
        # L1 is digital gain only (0.25..8.0); a 6x step would need g=1/6 < 0.25.
        # Use 4x so the actuator can actually reach the target; 6x is an L2 case.
        e[30:80] = 4.0
        e[80:] = 1.0 / 4.0
        return e
    if kind == "step2":
        e = np.ones(frames)
        e[30:80] = 2.0
        e[80:] = 0.5
        return e
    if kind == "ramp":
        e = np.ones(frames)
        e[30:80] = np.logspace(0.0, np.log10(4.0), 50)
        e[80:] = np.logspace(np.log10(4.0), np.log10(1 / 4.0), frames - 80)
        return e
    if kind == "flicker":
        return 1.0 + 0.12 * np.sin(2 * np.pi * 10.0 * t / fps) + 0.03 * np.sin(2 * np.pi * 3.0 * t / fps)
    if kind == "cut":
        e = np.ones(frames)
        e[60:] = 0.35
        return e
    return np.ones(frames)


def capture(scene, rel_exposure, gain, exposure_ref, rng, shot_gain=2e-5, read_sigma=8e-4):
    x = np.clip(scene * rel_exposure * gain * exposure_ref, 0.0, None)
    sigma = np.sqrt(np.maximum(x, 0.0) * shot_gain) + read_sigma
    y = x + rng.normal(0.0, 1.0, size=x.shape) * sigma
    y = np.clip(y, 0.0, 1.0)
    return np.rint(y * 65535.0).astype(np.uint16)


def meter_stats(img: np.ndarray) -> dict:
    x = img.astype(np.float64) / 65535.0
    hist, _ = np.histogram(img, bins=256, range=(0, 65536))
    cdf = np.cumsum(hist)
    total = max(int(cdf[-1]), 1)
    p50 = float(np.searchsorted(cdf, 0.50 * total) / 255.0)
    p95 = float(np.searchsorted(cdf, 0.95 * total) / 255.0)
    p99 = float(np.searchsorted(cdf, 0.99 * total) / 255.0)
    return {
        "mean": float(x.mean()),
        "p50": p50,
        "p95": p95,
        "p99": p99,
        "clip": float((img >= CLIP_DN).mean()),
        "under": float((img <= UNDER_DN).mean()),
        "sum": float(img.sum()),
        "count": int(img.size),
    }


class Fixed:
    name = "M0-Fixed"

    def __init__(self, gain: float = 1.0):
        self.g = float(np.clip(gain, GAIN_MIN, GAIN_MAX))

    def update(self, st):
        return self.g


class StepM1:
    """Bit-faithful model of ae_ctrl.v (step, then clamp to [0x0400,0x8000])."""

    name = "M1-Step(现状)"
    target_dn = 0x7333

    def __init__(self, gain: float = 1.0):
        self.g = int(round(np.clip(gain, GAIN_MIN, GAIN_MAX) * 4096))
        self.target = self.target_dn

    def update(self, st):
        total = self.target * st["count"]
        band = total >> 6
        s = int(round(st["sum"]))
        if s > total + band:
            if s > total + (total >> 2):
                self.g -= self.g >> 2
            else:
                self.g -= self.g >> 4
        elif s + band < total:
            if s + (total >> 2) < total:
                self.g += self.g >> 2
            else:
                self.g += self.g >> 4
        self.g = int(np.clip(self.g, 0x0400, 0x8000))
        return self.g / 4096.0


class StepM1Float:
    """Float (research) M1 step law, same meter and [0.25,8] limits."""

    name = "M1-Float"
    target_dn = 0x7333

    def __init__(self, gain: float = 1.0):
        self.g = float(np.clip(gain, GAIN_MIN, GAIN_MAX))
        self.target = self.target_dn

    def update(self, st):
        total = self.target * st["count"]
        band = total / 64.0
        s = float(st["sum"])
        if s > total + band:
            self.g *= 0.75 if s > total * 1.25 else 0.9375
        elif s + band < total:
            self.g *= 1.25 if s + total / 4.0 < total else 1.0625
        self.g = float(np.clip(self.g, GAIN_MIN, GAIN_MAX))
        return self.g


class LogP:
    name = "R1-LogP"

    def __init__(self, kp: float = 0.5, deadband: float = 0.03, slew: float = 0.32,
                 target: float = TARGET, meter: str = "mean", gain: float = 1.0):
        self.kp = kp
        self.deadband = deadband
        self.slew = slew
        self.target = target
        self.meter = meter
        self.log_g = float(np.log2(gain))

    def update(self, st):
        y = max(st[self.meter], 1e-6)
        e = np.log2(self.target / y)
        if abs(e) <= self.deadband:
            delta = 0.0
        else:
            delta = self.kp * e
        delta = float(np.clip(delta, -self.slew, self.slew))
        self.log_g = float(np.clip(self.log_g + delta, np.log2(GAIN_MIN), np.log2(GAIN_MAX)))
        return 2.0**self.log_g


class LogPI(LogP):
    name = "R1-LogPI"

    def __init__(self, kp: float = 0.5, ki: float = 0.08, *args, **kwargs):
        super().__init__(kp=kp, *args, **kwargs)
        self.ki = ki
        self.integral = 0.0
        self.prev_y = None

    def update(self, st):
        y = max(st[self.meter], 1e-6)
        # A scene step is a disturbance, not controller error: drop the old
        # integral so it cannot wind up and overshoot on the way back.
        if self.prev_y is not None and abs(np.log2(y / max(self.prev_y, 1e-6))) > 0.5:
            self.integral = 0.0
        self.prev_y = y
        e = np.log2(self.target / y)
        if self.deadband < abs(e) <= 0.5:
            self.integral = float(np.clip(self.integral + self.ki * e, -0.4, 0.4))
        delta = self.kp * e + self.integral
        delta = float(np.clip(delta, -self.slew, self.slew))
        new_log = float(np.clip(self.log_g + delta, np.log2(GAIN_MIN), np.log2(GAIN_MAX)))
        # conditional integration: do not wind up against the actuator limit
        if new_log >= np.log2(GAIN_MAX) - 1e-6 and self.integral > 0:
            self.integral *= 0.5
        if new_log <= np.log2(GAIN_MIN) + 1e-6 and self.integral < 0:
            self.integral *= 0.5
        self.log_g = new_log
        return 2.0**self.log_g


class PercentilePI(LogPI):
    name = "R2-P50PI"

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("meter", "p50")
        kwargs.setdefault("kp", 0.45)
        kwargs.setdefault("ki", 0.06)
        super().__init__(*args, **kwargs)

    def update(self, st):
        g = super().update(st)
        # highlight guard: p99 above 95% FS or >1% clipped forces an extra stop-down
        if st["p99"] > 0.95 or st["clip"] > 0.01:
            self.log_g = float(np.clip(self.log_g - 0.15, np.log2(GAIN_MIN), np.log2(GAIN_MAX)))
            g = 2.0**self.log_g
        return g


class FeedforwardPI(LogPI):
    name = "R1-FF+PI"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.prev_mean = None
        self.ff_gain = 0.8

    def update(self, st):
        y = max(st["mean"], 1e-6)
        if self.prev_mean is not None and self.prev_mean > 1e-5:
            jump = np.log2(y / self.prev_mean)
            if abs(jump) > 0.5:
                self.log_g = float(np.clip(self.log_g - self.ff_gain * jump, np.log2(GAIN_MIN), np.log2(GAIN_MAX)))
        self.prev_mean = y
        return super().update(st)


CONTROLLERS = {
    "M0": Fixed,
    "M1": StepM1,
    "R1-P": LogP,
    "R1-PI": LogPI,
    "R1-FFPI": FeedforwardPI,
    "R2-P50PI": PercentilePI,
}


def run_sequence(scene_kind: str, prof_kind: str, ctrl_name: str, frames: int = 150,
                 seed: int = 0, size: int = 160, target: float = TARGET,
                 ctrl_kwargs: dict | None = None):
    rng = np.random.default_rng(seed)
    scene = make_scene(scene_kind, size=size, seed=seed)
    rel = exposure_profile(prof_kind, frames)
    exposure_ref = target / max(scene.mean(), 1e-6)
    if ctrl_name in ("M0", "M1"):
        ctrl = CONTROLLERS[ctrl_name](**(ctrl_kwargs or {}))
    else:
        ctrl = CONTROLLERS[ctrl_name](target=target, **(ctrl_kwargs or {}))
    ctrl_gain = 1.0
    rows = []
    for t in range(frames):
        img = capture(scene, rel[t], ctrl_gain if t else 1.0, exposure_ref, rng)
        st = meter_stats(img)
        g_next = ctrl.update(st)
        rows.append(
            {
                "frame": t,
                "rel": float(rel[t]),
                "gain": float(ctrl_gain if t else 1.0),
                "next_gain": float(g_next),
                **st,
            }
        )
        ctrl_gain = g_next
    return rows


def _color_scene(kind: str, size: int):
    if kind == "macbeth":
        refl = color.make_patch_scene(patch=32, border=0)
    elif kind == "hue":
        refl = color.make_hue_scene(patch=32)
    else:
        raise ValueError(kind)
    return np.asarray(refl, dtype=np.float64)[:size, :size]


def run_bayer_sequence(scene_kind="macbeth", prof_kind="step2", ctrl_name="M1",
                       frames=60, seed=0, temp=4000.0, size=128, meter="bayer",
                       shot_gain=0.0, read_sigma=0.0):
    """AE sequence on a colour scene, metered on Bayer raw or luma.

    The Bayer meter is the RTL ae_hist contract: equal phase weights, straight
    sum/count over the mosaic.  Luma is a research reference only.
    """
    rng = np.random.default_rng(seed)
    refl = _color_scene(scene_kind, size)
    illum = color.planckian_linear_rgb(temp)
    rel = exposure_profile(prof_kind, frames)
    exposure_ref = TARGET / max(float((refl * illum).mean()), 1e-6)
    if ctrl_name == "M1":
        ctrl = StepM1()
    elif ctrl_name == "M1-Float":
        ctrl = StepM1Float()
    else:
        raise ValueError(ctrl_name)
    gain = 1.0
    rows = []
    for t in range(frames):
        rgb = color.expose(refl, illum, exposure_ref * rel[t] * (gain if t else 1.0))
        u16, _ = color.capture_u16(rgb, shot_gain=shot_gain, read_sigma=read_sigma,
                                   rng=rng, clip=1.0)
        if meter == "bayer":
            m, _ = color.mosaic_rggb(u16.astype(np.float64) / 65535.0)
            meter_img = np.rint(m * 65535.0).astype(np.uint16)
        elif meter == "luma":
            y = 0.299 * u16[..., 0] + 0.587 * u16[..., 1] + 0.114 * u16[..., 2]
            meter_img = np.rint(y).astype(np.uint16)
        else:
            raise ValueError(meter)
        st = meter_stats(meter_img)
        g_next = ctrl.update(st)
        rows.append({"frame": t, "rel": float(rel[t]),
                     "gain": float(gain if t else 1.0),
                     "next_gain": float(g_next), **st})
        gain = g_next
    return rows


def steady_gain(rows, last: int = 10):
    return float(np.mean([max(r["next_gain"], 1e-9) for r in rows[-last:]]))


def _settle(series, target: float, tol: float = 0.05, hold: int = 10, start: int = 0):
    ok = np.abs(np.log2(np.maximum(series, 1e-9) / target)) <= tol
    entry = None
    for i in range(start, len(ok) - hold + 1):
        if np.all(ok[i : i + hold]):
            entry = i
            break
    return (entry, None if entry is None else entry + hold - 1)


def sequence_metrics(rows, step_frame: int = 30, second_step: int | None = 80,
                     target: float = TARGET, meter: str = "mean"):
    arr = {k: np.asarray([r[k] for r in rows], dtype=np.float64) for k in rows[0]}
    meter_series = arr[meter]
    entry, conf = _settle(meter_series, target, start=step_frame)
    mean_entry, mean_conf = _settle(arr["mean"], target, start=step_frame)

    def _overshoot(seg):
        if len(seg) < 2:
            return 0.0
        err = np.log2(np.maximum(seg, 1e-9) / target)
        s0 = 1.0 if err[0] >= 0 else -1.0
        cross = np.where(np.sign(err) == -s0)[0]
        if cross.size == 0:
            return 0.0
        after = err[cross[0] :]
        return float(max(0.0, -np.min(after)) if s0 > 0 else max(0.0, np.max(after)))

    y1 = meter_series[step_frame + 1 : second_step] if second_step else meter_series[step_frame + 1 :]
    os1 = _overshoot(y1)
    os2 = _overshoot(meter_series[second_step + 1 :]) if second_step and second_step < len(meter_series) else 0.0
    os_first = float(abs(np.log2(max(meter_series[step_frame], 1e-9) / target)))
    y = meter_series[step_frame + 1 :]
    post = slice(max(len(y) - 30, 0), len(y))
    sse = float(np.mean(np.abs(y[post] - target) / target))
    sse_mean = float(np.mean(np.abs(arr["mean"][-30:] - target) / target))
    dg = np.diff(np.log2(np.maximum(arr["gain"], 1e-9)))
    flips = int(np.sum(np.sign(dg[1:]) * np.sign(dg[:-1]) < 0)) if len(dg) > 2 else 0
    ripple = float(np.std(arr["mean"][-30:]) / max(np.mean(arr["mean"][-30:]), 1e-9))
    return {
        "settle": float(entry - step_frame) if entry is not None else float("nan"),
        "settle_conf": float(conf - step_frame) if conf is not None else float("nan"),
        "settle_mean": float(mean_entry - step_frame) if mean_entry is not None else float("nan"),
        "os_first_ev": os_first,
        "os": float(max(os1, os2)),
        "sse": sse,
        "sse_mean": sse_mean,
        "clip_peak": float(np.max(arr["clip"][step_frame + 5 :])),
        "clip_max": float(np.mean(arr["clip"][-30:])),
        "clip_mean": float(np.mean(arr["clip"][-30:])),
        "under_mean": float(np.mean(arr["under"][-30:])),
        "gain_std": float(np.std(np.log2(np.maximum(arr["gain"][-30:], 1e-9)))),
        "flips": flips,
        "ripple": ripple,
        "mean_final": float(np.mean(arr["mean"][-30:])),
    }
