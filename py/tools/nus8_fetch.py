import concurrent.futures
import sys
import urllib.request
from pathlib import Path

ROOT = Path("G:/python-G/phd/photo/datasets/raw/nus8")
LIST = ROOT / "download.txt"


def fetch(pair):
    url, out = pair
    out = Path(out)
    if out.exists() and out.stat().st_size > 0:
        return f"skip {out.name}"
    out.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(4):
        try:
            with urllib.request.urlopen(url, timeout=180) as r, open(out, "wb") as f:
                while True:
                    b = r.read(1 << 20)
                    if not b:
                        break
                    f.write(b)
            return f"ok {out.name} {out.stat().st_size}"
        except Exception as exc:
            if attempt == 3:
                return f"FAIL {out.name} {exc!r}"
    return f"FAIL {out.name}"


def main():
    pairs = []
    for line in LIST.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        url, out = line.split(" ", 1)
        pairs.append((url, out))
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        for msg in ex.map(fetch, pairs):
            print(msg, flush=True)


if __name__ == "__main__":
    main()
