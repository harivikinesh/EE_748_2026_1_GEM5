#!/usr/bin/env python3
"""Plot and export O3 IPC, L3 MPKI/MPKA, and cache hit rates."""

import argparse
import csv
import math
import sys
from pathlib import Path

# Set this to the directory containing baseline and other experiment folders.
RESULTS_ROOT = Path(__file__).resolve().parents[3] / "gem5_out"
IPC_STAT = "board.processor.o3.core.ipc"
INST_STAT = "board.processor.o3.core.commitStats0.numInsts"
L3_STAT = "board.cache_hierarchy.l3-cache-0"
REQUESTORS = ("processor.o3.core.inst", "processor.o3.core.data")
CACHE_STATS = {
    level: f"board.cache_hierarchy.{level}-cache-0"
    for level in ("l1i", "l1d", "l2", "l3")
}
OUTPUT_DIR = Path(__file__).resolve().parent / "results"


def read_stats(stats_file):
    values = {}
    in_dump = False
    saw_dump = False
    with stats_file.open() as stats:
        for line in stats:
            if "Begin Simulation Statistics" in line:
                values = {}
                in_dump = True
                saw_dump = True
                continue
            if "End Simulation Statistics" in line:
                in_dump = False
                continue
            fields = line.split()
            if fields and (not saw_dump or in_dump):
                values[fields[0]] = fields[1] if len(fields) > 1 else ""
    if in_dump:
        raise ValueError("final statistics dump is incomplete")
    return values


def stat_value(stats, name):
    if name not in stats:
        raise ValueError(f"{name} not found")
    try:
        value = float(stats[name])
    except ValueError as exc:
        raise ValueError(f"invalid value for {name}: {stats[name]!r}") from exc
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"invalid value for {name}: {value}")
    return value


def l3_counts(stats):
    misses = [f"{L3_STAT}.demandMisses::{name}" for name in REQUESTORS]
    accesses = [f"{L3_STAT}.demandAccesses::{name}" for name in REQUESTORS]
    if not any(name in stats for name in misses + accesses):
        raise ValueError("no O3 instruction or data L3 statistics found")

    # gem5 omits zero-valued requestor entries for these statistics.
    miss_count = sum(
        stat_value(stats, name) for name in misses if name in stats
    )
    access_count = sum(
        stat_value(stats, name) for name in accesses if name in stats
    )
    if miss_count > access_count:
        raise ValueError("L3 misses exceed L3 accesses")
    return miss_count, access_count


def cache_hit_rate(stats, level):
    cache = CACHE_STATS[level]
    hits = [f"{cache}.overallHits::{name}" for name in REQUESTORS]
    accesses = [f"{cache}.overallAccesses::{name}" for name in REQUESTORS]
    if not any(name in stats for name in accesses):
        raise ValueError(f"no O3 {level.upper()} access statistics found")
    hit_count = sum(stat_value(stats, name) for name in hits if name in stats)
    access_count = sum(
        stat_value(stats, name) for name in accesses if name in stats
    )
    if access_count == 0:
        raise ValueError(f"O3 {level.upper()} access count is zero")
    if hit_count > access_count:
        raise ValueError(f"{level.upper()} hits exceed accesses")
    return 100 * hit_count / access_count


def calculate_metric(stats, metric):
    if metric == "ipc":
        return stat_value(stats, IPC_STAT)
    if metric.endswith("_hit_rate"):
        return cache_hit_rate(stats, metric.removesuffix("_hit_rate"))
    misses, accesses = l3_counts(stats)
    if metric == "mpki":
        instructions = stat_value(stats, INST_STAT)
        if instructions == 0:
            raise ValueError("committed instruction count is zero")
        return 1000 * misses / instructions
    if accesses == 0:
        raise ValueError("O3 L3 access count is zero")
    return 1000 * misses / accesses


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--results",
        required=True,
        help="experiment folder under RESULTS_ROOT, e.g. baseline",
    )
    args = parser.parse_args()
    if (
        args.results in ("", ".", "..")
        or Path(args.results).name != args.results
    ):
        parser.error("--results must be a single folder name")

    experiment = RESULTS_ROOT / args.results
    if not experiment.is_dir():
        parser.error(f"experiment directory not found: {experiment}")

    metrics = {
        metric: {}
        for metric in (
            "ipc",
            "mpki",
            "mpka",
            "l1i_hit_rate",
            "l1d_hit_rate",
            "l2_hit_rate",
            "l3_hit_rate",
        )
    }
    for benchmark in sorted(experiment.iterdir()):
        if not benchmark.is_dir():
            continue
        stats_file = benchmark / "stats.log"
        try:
            stats = read_stats(stats_file)
        except (OSError, ValueError) as exc:
            print(f"Warning: {stats_file}: {exc}", file=sys.stderr)
            continue
        for metric, values in metrics.items():
            try:
                values[benchmark.name] = calculate_metric(stats, metric)
            except ValueError as exc:
                print(
                    f"Warning: {stats_file}: {metric.upper()}: {exc}",
                    file=sys.stderr,
                )

    if not any(metrics.values()):
        parser.exit(1, f"No valid metrics found in {experiment}\n")

    try:
        import matplotlib
    except ImportError:
        parser.exit(
            1, "Install matplotlib with: python3 -m pip install matplotlib\n"
        )
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    labels = {
        "ipc": "O3 core IPC",
        "mpki": "L3 misses per 1,000 committed instructions",
        "mpka": "L3 misses per 1,000 O3 L3 accesses",
        "l1i_hit_rate": "L1I overall hit rate for O3 requests (%)",
        "l1d_hit_rate": "L1D overall hit rate for O3 requests (%)",
        "l2_hit_rate": "L2 overall hit rate for O3 requests (%)",
        "l3_hit_rate": "L3 overall hit rate for O3 requests (%)",
    }
    for metric, values in metrics.items():
        if not values:
            print(
                f"Warning: no valid {metric.upper()} values", file=sys.stderr
            )
            continue
        fig, ax = plt.subplots(figsize=(max(8, len(values)), 5))
        ax.bar(list(values), list(values.values()))
        ax.set_xlabel("Benchmark")
        ax.set_ylabel(labels[metric])
        if metric.endswith("_hit_rate"):
            ax.set_ylim(0, 100)
        ax.set_title(f"{labels[metric]}: {args.results}")
        ax.tick_params(axis="x", labelrotation=45)
        fig.tight_layout()
        output = OUTPUT_DIR / f"{args.results}_{metric}.png"
        fig.savefig(output, dpi=150)
        plt.close(fig)
        print(f"Saved plot to {output}")

    csv_output = OUTPUT_DIR / f"{args.results}_metrics.csv"
    benchmarks = sorted(
        set().union(*(values.keys() for values in metrics.values()))
    )
    with csv_output.open("w", newline="") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(["benchmark", *metrics])
        for benchmark in benchmarks:
            writer.writerow(
                [
                    benchmark,
                    *(
                        values.get(benchmark, "")
                        for values in metrics.values()
                    ),
                ]
            )
    print(f"Saved metrics to {csv_output}")

    if not all(metrics.values()):
        parser.exit(
            1, "Some plots could not be generated; see warnings above\n"
        )


if __name__ == "__main__":
    main()
