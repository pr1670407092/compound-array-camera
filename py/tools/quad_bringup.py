"""4-lane (2x2, 960x448) board bring-up preflight and UART acceptance.

No RTL changes.  Two modes:

  uv run python py/tools/quad_bringup.py --preflight
  uv run python py/tools/quad_bringup.py --port COM3 --frames 2

The expected first two UART packets (A5 5C, 14 bytes) come from
py/tb/tb_quad_board.v (S1-C AE M1 + S2-D hard seam):
  frame=1 gR=1.000 gB=1.000 ae=1.000 chk=f7c9dea1
  frame=2 gR=1.000 gB=1.000 ae=1.000 chk=f7c9dea1
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BIT = ROOT / "fpga" / "quad" / "proj_board" / "quad_board.runs" / "impl_1" / "board_quad_top.bit"
BIT_SHA = "ad7e44f77e767991a480e738889f7f1b502ec910988729b4736ee0af13196e51"  # AF luma2x2 rebuild (2026-12-07)
PROGRAM = ROOT / "fpga" / "quad" / "program.tcl"
MEM_DIR = ROOT / "py" / "data" / "board" / "C05"
EXPECTED = [
    {"frame": 1, "g_r": 4096, "g_b": 4096, "ae": 4096, "chk": 0xF7C9DEA1},
    {"frame": 2, "g_r": 4096, "g_b": 4096, "ae": 4096, "chk": 0xF7C9DEA1},
]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_packet(pkt: bytes) -> dict:
    if len(pkt) != 14 or pkt[0] != 0xA5 or pkt[1] != 0x5C:
        raise ValueError("not an A5 5C 14-byte packet")
    return {
        "frame": (pkt[2] << 8) | pkt[3],
        "g_r": (pkt[4] << 8) | pkt[5],
        "g_b": (pkt[6] << 8) | pkt[7],
        "ae": (pkt[8] << 8) | pkt[9],
        "chk": int.from_bytes(pkt[10:14], "big"),
    }


def fmt(p: dict) -> str:
    return (
        f"frame={p['frame']:5d} gR={p['g_r'] / 4096.0:.3f} "
        f"gB={p['g_b'] / 4096.0:.3f} ae={p['ae'] / 4096.0:.3f} "
        f"chk=0x{p['chk']:08X}"
    )


def check_packet(p: dict, index: int) -> list[str]:
    errs = []
    if p["chk"] == 0:
        errs.append("checksum is zero (data path or frame_end missing)")
    if p["g_r"] != 4096 or p["g_b"] != 4096:
        errs.append(f"gR/gB not 1.000 (0x{p['g_r']:04X}/0x{p['g_b']:04X})")
    if index < len(EXPECTED):
        e = EXPECTED[index]
        if p["frame"] != e["frame"]:
            errs.append(f"frame={p['frame']} expected {e['frame']} (reset board before capture)")
        if p["ae"] != e["ae"]:
            errs.append(f"ae=0x{p['ae']:04X} expected 0x{e['ae']:04X}")
        if p["chk"] != e["chk"]:
            errs.append(f"chk=0x{p['chk']:08X} expected 0x{e['chk']:08X}")
    return errs


def preflight() -> int:
    ok = True
    print("== 4-lane bring-up preflight ==")
    print("bitstream:", BIT)
    if not BIT.exists():
        print("  FAIL: bitstream missing")
        ok = False
    else:
        actual = sha256(BIT)
        print(f"  size={BIT.stat().st_size} bytes  sha256={actual}")
        if actual != BIT_SHA:
            print(f"  FAIL: SHA256 != {BIT_SHA}")
            ok = False
        else:
            print("  OK: SHA256 matches the implemented bitstream")
    if not PROGRAM.exists():
        print("  FAIL: program.tcl missing")
        ok = False
    else:
        print("  OK: program.tcl present")
    mems = sorted(MEM_DIR.glob("*.mem"))
    print(f"  mem files: {len(mems)} under {MEM_DIR}")
    if len(mems) < 13:
        print("  FAIL: expected at least 13 .mem files")
        ok = False
    try:
        import serial  # noqa: F401
        print("  OK: pyserial available")
    except Exception as exc:
        print(f"  FAIL: pyserial not importable: {exc}")
        ok = False
    # Self-test the packet parser with the two simulated packets.
    raw = bytes.fromhex(
        "A5 5C 00 01 10 00 10 00 10 00 F7 C9 DE A1 "
        "A5 5C 00 02 10 00 10 00 10 00 F7 C9 DE A1"
    )
    try:
        for i in range(2):
            p = parse_packet(raw[i * 14 : (i + 1) * 14])
            errs = check_packet(p, i)
            print(f"  self-test {i + 1}: {fmt(p)}  {'PASS' if not errs else 'FAIL: ' + '; '.join(errs)}")
            if errs:
                ok = False
    except Exception as exc:
        print(f"  FAIL: packet self-test: {exc}")
        ok = False
    print("PREFLIGHT", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def packet_iter(read_chunk, frames: int, timeout_s: float = 10.0):
    import time

    buf = bytearray()
    deadline = time.time() + timeout_s
    got = 0
    while got < frames and time.time() < deadline:
        chunk = read_chunk()
        if chunk:
            buf += chunk
        while True:
            idx = buf.find(b"\xA5\x5C")
            if idx < 0:
                if len(buf) > 4096:
                    buf = buf[-1:]
                break
            if len(buf) < idx + 14:
                break
            pkt = bytes(buf[idx : idx + 14])
            del buf[: idx + 14]
            yield parse_packet(pkt)
            got += 1
            if got >= frames:
                break


def main() -> int:
    ap = argparse.ArgumentParser(description="4-lane 960x448 bring-up preflight / UART acceptance")
    ap.add_argument("--preflight", action="store_true", help="check bitstream SHA, mem files, pyserial, parser")
    ap.add_argument("--port", help="CH340 serial port, e.g. COM3")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--file", help="read captured UART bytes from a file")
    ap.add_argument("--frames", type=int, default=2)
    ap.add_argument("--timeout", type=float, default=10.0)
    args = ap.parse_args()

    if args.preflight:
        return preflight()

    if args.port:
        import serial

        ser = serial.Serial(args.port, args.baud, timeout=0.5)
        read_chunk = lambda: ser.read(256)  # noqa: E731
    elif args.file:
        data = Path(args.file).read_bytes()
        pos = 0

        def read_chunk():
            nonlocal pos
            if pos >= len(data):
                return b""
            chunk = data[pos : pos + 256]
            pos += len(chunk)
            return chunk

    else:
        ap.error("use --preflight, --port COMx, or --file capture.bin")

    ok = True
    for i, p in enumerate(packet_iter(read_chunk, args.frames, args.timeout)):
        errs = check_packet(p, i)
        print(f"{i + 1}: {fmt(p)}  {'PASS' if not errs else 'FAIL: ' + '; '.join(errs)}")
        if errs:
            ok = False
    print("UART", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
