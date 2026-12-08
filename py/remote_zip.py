"""Inspect a remote ZIP archive's central directory without downloading it.

Usage: python -I remote_zip.py URL [--max-names N]

Uses HTTP Range requests to read the zip end-of-central-directory record and
central directory only (typically well under 1 MB for these datasets). Prints
file count, uncompressed size, top-level layout, and per-directory counts.
"""
import argparse
import collections
import io
import sys
import urllib.request
import zipfile


class HTTPRangeFile(io.RawIOBase):
    def __init__(self, url: str):
        self.url = url
        self.pos = 0
        req = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=60) as r:
            self.size = int(r.headers["Content-Length"])
        self._cache = {}

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=io.SEEK_SET):
        if whence == io.SEEK_SET:
            self.pos = offset
        elif whence == io.SEEK_CUR:
            self.pos += offset
        elif whence == io.SEEK_END:
            self.pos = self.size + offset
        if self.pos < 0:
            raise ValueError("negative seek")
        return self.pos

    def readinto(self, b):
        if self.pos >= self.size:
            return 0
        n = min(len(b), self.size - self.pos)
        end = self.pos + n - 1
        key = (self.pos, end)
        data = self._cache.get(key)
        if data is None:
            req = urllib.request.Request(
                self.url, headers={"Range": f"bytes={self.pos}-{end}"}
            )
            with urllib.request.urlopen(req, timeout=120) as r:
                data = r.read()
            self._cache[key] = data
        b[: len(data)] = data
        self.pos += len(data)
        return len(data)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--max-names", type=int, default=25)
    ap.add_argument("--cat", default=None, help="print one member's text content")
    ap.add_argument("--extract", default=None, help="write one member to --out")
    ap.add_argument("--out", default=None)
    ap.add_argument("--max-bytes", type=int, default=None)
    args = ap.parse_args()

    f = io.BufferedReader(HTTPRangeFile(args.url), buffer_size=64 * 1024)
    z = zipfile.ZipFile(f)

    if args.cat:
        print(z.read(args.cat).decode("utf-8", errors="replace"))
        return 0
    if args.extract:
        if not args.out:
            ap.error("--extract requires --out")
        with z.open(args.extract) as src, open(args.out, "wb") as dst:
            remaining = args.max_bytes
            while True:
                n = 1 << 20 if remaining is None else min(1 << 20, remaining)
                if n <= 0:
                    break
                b = src.read(n)
                if not b:
                    break
                dst.write(b)
                if remaining is not None:
                    remaining -= len(b)
        print(f"wrote {args.out}")
        return 0

    infos = z.infolist()
    total = sum(i.file_size for i in infos)
    print(f"entries: {len(infos)}")
    print(f"uncompressed_bytes: {total}")
    print(f"compressed_bytes: {sum(i.compress_size for i in infos)}")

    dirs = collections.Counter()
    for i in infos:
        parts = i.filename.replace("\\", "/").split("/")
        if len(parts) >= 2 and not i.is_dir():
            dirs[parts[0]] += 1
    print("top_level_counts:")
    for k, v in sorted(dirs.items()):
        print(f"  {k}: {v}")

    exts = collections.Counter()
    for i in infos:
        if not i.is_dir():
            name = i.filename.lower()
            exts[name.rsplit(".", 1)[-1] if "." in name else "<none>"] += 1
    print("extensions:", dict(sorted(exts.items())))

    scenes = collections.Counter()
    for i in infos:
        parts = i.filename.replace("\\", "/").split("/")
        if len(parts) >= 3 and not i.is_dir():
            scenes["/".join(parts[:-1])] += 1
    if len(scenes) <= 120:
        print(f"leaf_dirs ({len(scenes)}):")
        for k, v in sorted(scenes.items()):
            print(f"  {k}: {v}")

    print("first_names:")
    for i in infos[: args.max_names]:
        print(f"  {i.filename}  {i.file_size}")
    print("last_names:")
    for i in infos[-min(args.max_names, len(infos)):]:
        print(f"  {i.filename}  {i.file_size}")


if __name__ == "__main__":
    sys.exit(main())
