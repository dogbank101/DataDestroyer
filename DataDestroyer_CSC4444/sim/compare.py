import argparse
import csv
import os
import statistics

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(label, style):
    rows = {}
    with open(os.path.join(PROJECT, "results", "matches.csv"), newline="") as f:
        for r in csv.DictReader(f):
            if r["label"] == label and r["style"] == style:
                rows[(r["seed"], r["match"])] = int(r["final_stack"])
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("a")
    parser.add_argument("b")
    parser.add_argument("--style", default="ours")
    args = parser.parse_args()
    a, b = load(args.a, args.style), load(args.b, args.style)
    keys = sorted(set(a) & set(b))
    if len(keys) < 2:
        raise SystemExit(f"only {len(keys)} matching matches; use the same --seed and --matches for both runs")
    diffs = [b[k] - a[k] for k in keys]
    mean = statistics.mean(diffs)
    se = statistics.stdev(diffs) / len(diffs) ** 0.5
    plain_se = (statistics.pvariance([a[k] for k in keys]) / len(keys)
                + statistics.pvariance([b[k] for k in keys]) / len(keys)) ** 0.5
    print(f"{len(keys)} paired matches, style={args.style}")
    print(f"  {args.a}: {statistics.mean(a[k] for k in keys):.0f} avg chips")
    print(f"  {args.b}: {statistics.mean(b[k] for k in keys):.0f} avg chips")
    print(f"  difference (B - A): {mean:+.0f} chips per match, +/- {se:.0f} (paired SE; unpaired would be +/- {plain_se:.0f})")
    print("  verdict:", "B is better" if mean > 2 * se else "A is better" if mean < -2 * se else "no clear difference")


if __name__ == "__main__":
    main()
