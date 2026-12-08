"""Export LUTs, Bayer/AE/AF stimuli and expected values for xsim."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from . import ae, af, color

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "a3bench" / "rtl"


def _hex(path: Path, values, digits: int):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="ascii") as f:
        for v in values:
            f.write(f"{int(v):0{digits}x}\n")


def make_math():
    log_lut = [int(round(np.log2(1.0 + i / 256.0) * 256.0)) for i in range(257)]
    exp_lut = [int(round(2.0 ** (i / 256.0) * 65536.0)) for i in range(256)]
    pow_lut = [int(round((i / 255.0) ** 6 * (1 << 32))) for i in range(256)]
    _hex(OUT / "math" / "log2_lut.mem", log_lut, 4)
    _hex(OUT / "math" / "exp2_lut.mem", exp_lut, 5)
    _hex(OUT / "math" / "pow6_lut.mem", pow_lut, 12)
    return {"log2_lut": len(log_lut), "exp2_lut": len(exp_lut), "pow6_lut": len(pow_lut)}


def make_awb(temp: float = 4000.0, size: int = 128, seed: int = 0):
    refl = color.make_hue_scene(patch=32)  # 128x192
    refl = refl[:size, :size]
    illum = color.planckian_linear_rgb(temp)
    exposure = 0.35 / max(float((refl * illum).mean()), 1e-6)
    rng = np.random.default_rng(seed)
    u16, _ = color.capture_u16(color.expose(refl, illum, exposure), shot_gain=2e-5,
                               read_sigma=8e-4, rng=rng)
    mosaic, _ = color.mosaic_rggb(u16.astype(np.float64) / 65535.0)
    mosaic_u16 = np.rint(mosaic * 65535.0).astype(np.uint16)
    d = OUT / "awb"
    d.mkdir(parents=True, exist_ok=True)
    _hex(d / "bayer.mem", mosaic_u16.reshape(-1), 4)

    clip_dn, dark_dn = 0xFAE1, 0x0083
    phases = {
        "R": mosaic_u16[0::2, 0::2],
        "Gr": mosaic_u16[0::2, 1::2],
        "Gb": mosaic_u16[1::2, 0::2],
        "B": mosaic_u16[1::2, 1::2],
    }
    sums, cnts, hists = {}, {}, {}
    for name, p in phases.items():
        valid = (p < clip_dn) & (p > dark_dn)
        sums[name] = int(p[valid].astype(np.int64).sum())
        cnts[name] = int(valid.sum())
        hist = np.bincount((p[valid] >> 8).astype(np.int64), minlength=256)
        hists[name] = hist
    means = {k: (sums[k] / max(cnts[k], 1)) for k in sums}
    gw = np.array([means["R"], 0.5 * (means["Gr"] + means["Gb"]), means["B"]])
    pow_lut = np.array([(i / 255.0) ** 6 * (1 << 32) for i in range(256)])
    sog = {}
    for name, h in hists.items():
        sog[name] = float((h * pow_lut).sum() / max(cnts[name], 1)) ** (1.0 / 6.0)
    sog_v = np.array([sog["R"], 0.5 * (sog["Gr"] + sog["Gb"]), sog["B"]])
    wp = {}
    for name, h in hists.items():
        cum = np.cumsum(h)
        bin99 = int(np.searchsorted(cum, 0.99 * max(int(h.sum()), 1)))
        wp[name] = bin99 * 257.0 / 65536.0
    wp_v = np.array([wp["R"], 0.5 * (wp["Gr"] + wp["Gb"]), wp["B"]])
    exp = {
        "temp_K": temp,
        "exposure": exposure,
        "sums": sums,
        "counts": cnts,
        "means": means,
        "gw_illum": gw.tolist(),
        "sog_illum": sog_v.tolist(),
        "wp_illum": wp_v.tolist(),
        "gw_gain_rb": [float(gw[1] / gw[0]), float(gw[1] / gw[2])],
        "sog_gain_rb": [float(sog_v[1] / sog_v[0]), float(sog_v[1] / sog_v[2])],
        "wp_gain_rb": [float(wp_v[1] / wp_v[0]), float(wp_v[1] / wp_v[2])],
    }
    (d / "expected.json").write_text(json.dumps(exp, indent=2), encoding="utf-8")
    return exp


def make_ae(frames: int = 60, size: int = 64):
    rows = ae.run_sequence("bright_sky", "step", "R1-P", frames=frames, seed=0, size=size)
    d = OUT / "ae"
    d.mkdir(parents=True, exist_ok=True)
    lines = []
    for r in rows:
        lines.append(
            f"{int(round(r['sum'])):010x} {int(r['count']):06x} "
            f"{int(round(r['p50'] * 65535)):05x} {int(round(r['p99'] * 65535)):05x} "
            f"{int(round(r['clip'] * r['count'])):06x}"
        )
    (d / "frames.mem").write_text("\n".join(lines) + "\n", encoding="ascii")
    gains = [r["next_gain"] for r in rows]
    (d / "expected_gain.mem").write_text(
        "\n".join(f"{int(round(g * 4096)):04x}" for g in gains) + "\n", encoding="ascii"
    )
    (d / "expected.json").write_text(
        json.dumps({"controller": "R1-P", "frames": frames, "gains": gains}, indent=2),
        encoding="utf-8",
    )

    img = af.make_texture("natural", size=128, seed=0)
    _hex(d / "img.mem", img.reshape(-1), 4)
    hist = np.bincount((img.reshape(-1) >> 8).astype(np.int64), minlength=256)
    total = int(hist.sum())
    cum = np.cumsum(hist)
    p50_bin = int(np.searchsorted(cum, 0.50 * total))
    p99_bin = int(np.searchsorted(cum, 0.99 * total))
    exp_hist = {
        "sum": int(img.astype(np.int64).sum()),
        "count": total,
        "clip": int((img >= 0xF000).sum()),
        "under": int((img <= 0x0400).sum()),
        "p50_bin": p50_bin,
        "p99_bin": p99_bin,
        "p50_q16": p50_bin * 257,
        "p99_q16": p99_bin * 257,
    }
    (d / "expected_hist.json").write_text(json.dumps(exp_hist, indent=2), encoding="utf-8")
    return gains


def make_af(size: int = 128, levels: int = 9):
    base = af.make_texture("natural", size=size, seed=0)
    stack, sigmas = af.focus_stack(base, levels=levels, focus=4, smax=3.2, noise_sigma=0, seed=0)
    d = OUT / "af"
    d.mkdir(parents=True, exist_ok=True)
    for i, img in enumerate(stack):
        _hex(d / f"level{i}.mem", img.reshape(-1), 4)
    curves = {op: af.curve(stack, op).tolist() for op in af.OPERATORS}
    (d / "expected.json").write_text(
        json.dumps({"levels": levels, "gt": 4, "sigmas": sigmas, "curves": curves}, indent=2),
        encoding="utf-8",
    )
    return curves


def main():
    print(make_math())
    print(make_awb())
    print(make_ae())
    print(make_af())
    print("rtl stimuli ->", OUT)


if __name__ == "__main__":
    main()
