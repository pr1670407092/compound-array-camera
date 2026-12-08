import argparse
from pathlib import Path

from .cases import run_all
from .config import Config


def main():
    default_out = Path(__file__).resolve().parent.parent / "data"
    ap = argparse.ArgumentParser(description="Generate golden-model cases for the DaVinci Pro experiment")
    ap.add_argument("--out", default=str(default_out))
    ap.add_argument("--height", type=int, default=256)
    ap.add_argument("--seed", type=int, default=20261203)
    ap.add_argument("--cases", default="all", help="all or comma-separated list, e.g. C01,C05,C07")
    ap.add_argument("--coe", action="store_true", help="also write .coe files for BRAM init")
    args = ap.parse_args()

    cfg = Config(height=args.height, seed=args.seed)
    names = None if args.cases.lower() == "all" else [c.strip().upper() for c in args.cases.split(",")]
    rows = run_all(cfg, args.out, names=names, write_coe=args.coe)
    print(f"\n{len(rows)} cases written to {Path(args.out) / 'cases'}")
    print(f"metrics: {Path(args.out) / 'reports' / 'metrics.csv'}")


if __name__ == "__main__":
    main()
