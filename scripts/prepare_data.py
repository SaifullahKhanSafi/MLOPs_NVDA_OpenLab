
import argparse
import hashlib
from pathlib import Path

from nvda.data import read_csv, write_csv


def main():
    parser = argparse.ArgumentParser(description="Extract NVDA without adjusting supplied prices.")
    parser.add_argument("source", type=Path)
    parser.add_argument("--omit-tail", type=int, default=0)
    parser.add_argument("--output", type=Path, default=Path("data/nvda.csv"))
    args = parser.parse_args()
    bars = read_csv(args.source)
    if not 0 <= args.omit_tail < len(bars):
        parser.error("--omit-tail must leave at least one row")
    bars = bars[:len(bars) - args.omit_tail]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    write_csv(args.output, bars)
    print(f"{len(bars)} NVDA rows, {bars[0]['date']} through {bars[-1]['date']}")
    print(f"Input SHA-256 {hashlib.sha256(args.source.read_bytes()).hexdigest()}")
    print(f"CSV SHA-256 {hashlib.sha256(args.output.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
