import argparse
import sys
from pathlib import Path


def emit(pkt: bytes):
    if pkt[1] == 0x5A and len(pkt) >= 14:
        frame = (pkt[2] << 8) | pkt[3]
        chk = int.from_bytes(pkt[4:8], "big")
        gain = (pkt[8] << 8) | pkt[9]
        ae_sum = int.from_bytes(pkt[10:14], "big")
        print(f"A55A frame={frame:5d}  chk=0x{chk:08X}  gain=0x{gain:04X} ({gain / 4096.0:.3f})  ae_sum={ae_sum}")
    elif pkt[1] == 0x5B and len(pkt) >= 24:
        frame = (pkt[2] << 8) | pkt[3]
        g_r = (pkt[4] << 8) | pkt[5]
        g_b = (pkt[6] << 8) | pkt[7]
        ae_g = (pkt[8] << 8) | pkt[9]
        ae_sum = int.from_bytes(pkt[10:14], "big")
        p50 = (pkt[14] << 8) | pkt[15]
        p99 = (pkt[16] << 8) | pkt[17]
        clip = (pkt[18] << 8) | pkt[19]
        chk = int.from_bytes(pkt[20:24], "big")
        print(
            f"A55B frame={frame:5d} gR={g_r / 4096.0:.3f} gB={g_b / 4096.0:.3f} "
            f"ae={ae_g / 4096.0:.3f} sum={ae_sum} p50={p50 / 65535.0:.3f} "
            f"p99={p99 / 65535.0:.3f} clip={clip} chk=0x{chk:08X}"
        )
    elif pkt[1] == 0x5D and len(pkt) >= 138:
        # 16x16 / top-8 board packet: 6 header + 8*12 record + 8*4 chk + 4 crc.
        frame = (pkt[2] << 8) | pkt[3]
        raw_count = (pkt[4] << 8) | pkt[5]
        overflow = (raw_count >> 15) & 1
        count = raw_count & 0x7FFF
        rois = []
        for i in range(8):
            off = 6 + 12 * i
            x = (pkt[off] << 8) | pkt[off + 1]
            y = (pkt[off + 2] << 8) | pkt[off + 3]
            score = int.from_bytes(pkt[off + 4 : off + 8], "big", signed=True)
            w = pkt[off + 8]
            h = pkt[off + 9]
            area = (pkt[off + 10] << 8) | pkt[off + 11]
            rois.append((x, y, score, w, h, area))
        chks = [int.from_bytes(pkt[102 + 4 * i : 106 + 4 * i], "big") for i in range(8)]
        crc = int.from_bytes(pkt[134:138], "big")
        print(
            f"A55D frame={frame:5d} count={count} ov={overflow} "
            f"rois={rois} chk={[hex(c) for c in chks]} crc=0x{crc:08X}"
        )
    elif pkt[1] == 0x5D and len(pkt) >= 74:
        # Legacy top-4 packet (kept for archived captures).
        frame = (pkt[2] << 8) | pkt[3]
        raw_count = (pkt[4] << 8) | pkt[5]
        overflow = (raw_count >> 15) & 1
        count = raw_count & 0x7FFF
        rois = []
        for i in range(4):
            off = 6 + 12 * i
            x = (pkt[off] << 8) | pkt[off + 1]
            y = (pkt[off + 2] << 8) | pkt[off + 3]
            score = int.from_bytes(pkt[off + 4 : off + 8], "big", signed=True)
            w = pkt[off + 8]
            h = pkt[off + 9]
            area = (pkt[off + 10] << 8) | pkt[off + 11]
            rois.append((x, y, score, w, h, area))
        chks = [int.from_bytes(pkt[54 + 4 * i : 58 + 4 * i], "big") for i in range(4)]
        crc = int.from_bytes(pkt[70:74], "big")
        print(
            f"A55D(frame-4) frame={frame:5d} count={count} ov={overflow} "
            f"rois={rois} chk={[hex(c) for c in chks]} crc=0x{crc:08X}"
        )
    elif pkt[1] == 0x5C and len(pkt) >= 14:
        frame = (pkt[2] << 8) | pkt[3]
        g_r = (pkt[4] << 8) | pkt[5]
        g_b = (pkt[6] << 8) | pkt[7]
        ae_g = (pkt[8] << 8) | pkt[9]
        chk = int.from_bytes(pkt[10:14], "big")
        print(
            f"A55C frame={frame:5d} gR={g_r / 4096.0:.3f} gB={g_b / 4096.0:.3f} "
            f"ae={ae_g / 4096.0:.3f} chk=0x{chk:08X}"
        )


def parse_stream(read_chunk):
    buf = bytearray()
    count = 0
    try:
        while True:
            chunk = read_chunk()
            if not chunk:
                break
            buf += chunk
            while True:
                idx = buf.find(b"\xA5")
                if idx < 0:
                    if len(buf) > 4096:
                        buf = buf[-1:]
                    break
                if len(buf) < idx + 2:
                    break
                kind = buf[idx + 1]
                need = 14 if kind in (0x5A, 0x5C) else (24 if kind == 0x5B else (138 if kind == 0x5D else 0))
                if need == 0:
                    del buf[: idx + 1]
                    continue
                if len(buf) < idx + need:
                    break
                pkt = bytes(buf[idx : idx + need])
                del buf[: idx + need]
                emit(pkt)
                count += 1
    except KeyboardInterrupt:
        pass
    print(f"packets={count}", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(description="Parse board UART telemetry packets (A5 5A / 5B / 5C / 5D)")
    ap.add_argument("--port", help="serial port, e.g. COM3")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--file", help="read captured bytes from a file instead of serial")
    args = ap.parse_args()

    if args.port:
        import serial

        ser = serial.Serial(args.port, args.baud, timeout=1)
        parse_stream(lambda: ser.read(256))
    elif args.file:
        data = Path(args.file).read_bytes()
        pos = 0

        def reader():
            nonlocal pos
            if pos >= len(data):
                return b""
            chunk = data[pos : pos + 256]
            pos += len(chunk)
            return chunk

        parse_stream(reader)
    else:
        parse_stream(lambda: sys.stdin.buffer.read(256))


if __name__ == "__main__":
    main()
