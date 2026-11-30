#!/usr/bin/env python3
"""Report O3 cache metrics or committed branch prediction statistics."""

import argparse
import configparser
import csv
import json
import math
import re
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
BRANCH_STAT = "board.processor.o3.core.branchPred"
BRANCH_TYPES = (
    "NoBranch",
    "Return",
    "CallDirect",
    "CallIndirect",
    "DirectCond",
    "DirectUncond",
    "IndirectCond",
    "IndirectUncond",
)
BRANCH_GROUPS = {
    "Conditional": ("DirectCond", "IndirectCond"),
    "Unconditional": ("DirectUncond", "IndirectUncond"),
    "Calls": ("CallDirect", "CallIndirect"),
    "All": BRANCH_TYPES,
}


def read_stats(stats_file, first_dump=False):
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
                if first_dump:
                    return values
                continue
            fields = line.split()
            if fields and (not saw_dump or in_dump):
                values[fields[0]] = fields[1] if len(fields) > 1 else ""
    if in_dump:
        raise ValueError("final statistics dump is incomplete")
    if first_dump:
        raise ValueError("measurement statistics dump is missing")
    return values


def uses_first_dump(experiment):
    timing_file = experiment / "batch-timing.json"
    if not timing_file.exists():
        return False
    data = json.loads(timing_file.read_text())
    return data.get("oracle_mode") == "record"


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


def branch_counts(stats):
    counts = {}
    for branch_type in BRANCH_TYPES:
        values = []
        for stat in ("committed", "mispredicted"):
            name = f"{BRANCH_STAT}.{stat}_0::{branch_type}"
            value = stat_value(stats, name)
            if not value.is_integer():
                raise ValueError(f"{name} is not an integer: {value}")
            values.append(int(value))
        if values[1] > values[0]:
            raise ValueError(f"{branch_type}: mispredictions exceed branches")
        counts[branch_type] = tuple(values)

    for group, members in BRANCH_GROUPS.items():
        counts[group] = tuple(
            sum(counts[member][index] for member in members)
            for index in (0, 1)
        )

    for index, stat in enumerate(("committed", "mispredicted")):
        name = f"{BRANCH_STAT}.{stat}_0::total"
        if stat_value(stats, name) != counts["All"][index]:
            raise ValueError(f"{name} does not match the branch type counts")
    return counts


def benchmark_directories(experiment):
    timing_file = experiment / "batch-timing.json"
    if timing_file.exists():
        try:
            batch = json.loads(timing_file.read_text())
            names = batch["benchmarks"]
            if (
                batch["status"] != "finished"
                or not isinstance(names, list)
                or not names
                or any(
                    not isinstance(name, str)
                    or name in ("", ".", "..")
                    or Path(name).name != name
                    for name in names
                )
                or len(set(names)) != len(names)
            ):
                raise ValueError("invalid or unfinished batch")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ValueError(f"{timing_file}: {exc}") from exc
        return [experiment / name for name in sorted(names)]
    return sorted(path for path in experiment.iterdir() if path.is_dir())


def benchmark_stats(experiment, benchmark):
    exit_code = (benchmark / "exit-code.txt").read_text().strip()
    if exit_code != "0":
        raise ValueError(f"simulation exit code is {exit_code!r}")
    log = (benchmark / "run.log").read_text()
    if not re.search(r"Simulated .* instructions on .+ \(detailed\)", log):
        raise ValueError("detailed phase completion not found in run.log")
    return read_stats(
        benchmark / "stats.log", first_dump=uses_first_dump(experiment)
    )


def report_branches(experiment, experiment_name):
    rows = []
    failed = False
    for benchmark in benchmark_directories(experiment):
        try:
            counts = branch_counts(benchmark_stats(experiment, benchmark))
        except (OSError, ValueError) as exc:
            print(f"Warning: {benchmark}: {exc}", file=sys.stderr)
            failed = True
            continue

        print(f"\n{benchmark.name}: committed branch predictions")
        print(f"{'Type':<16} {'Branches':>12} {'Misses':>12} {'Miss %':>10}")
        for branch_type, (total, missed) in counts.items():
            rate = 100 * missed / total if total else None
            rate_text = f"{rate:.2f}" if rate is not None else "N/A"
            print(
                f"{branch_type:<16} {total:>12} {missed:>12} {rate_text:>10}"
            )
            rows.append(
                (
                    benchmark.name,
                    branch_type,
                    total,
                    missed,
                    rate if rate is not None else "",
                )
            )

    if not rows:
        raise ValueError(f"No valid branch statistics found in {experiment}")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output = OUTPUT_DIR / f"{experiment_name}_branch_stats.csv"
    with output.open("w", newline="") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(
            (
                "benchmark",
                "branch_type",
                "committed",
                "mispredicted",
                "misprediction_percent",
            )
        )
        writer.writerows(rows)
    print(f"\nSaved branch statistics to {output}")
    return failed


def motivation_metrics(stats):
    counts = branch_counts(stats)
    instructions = stat_value(stats, INST_STAT)
    if not instructions or not instructions.is_integer():
        raise ValueError("invalid committed instruction count")
    direction = []
    for name in (
        "condCorrectBasePred",
        "condCorrectOverridden",
        "condWrongBasePred",
        "condWrongOverridden",
    ):
        value = stat_value(stats, f"{BRANCH_STAT}.{name}")
        if not value.is_integer():
            raise ValueError(f"{name} is not an integer")
        direction.append(int(value))
    direction_total = sum(direction)
    direction_misses = sum(direction[2:])
    conditional, conditional_misses = counts["Conditional"]
    all_branches, all_misses = counts["All"]
    return {
        "committed_instructions": int(instructions),
        "ipc": stat_value(stats, IPC_STAT),
        "committed_branches": all_branches,
        "committed_conditional_branches": conditional,
        "conditional_branches_per_1000_instructions": (
            1000 * conditional / instructions
        ),
        "conditional_predictor_decisions": direction_total,
        "conditional_direction_misses": direction_misses,
        "conditional_direction_miss_percent": (
            100 * direction_misses / direction_total
            if direction_total
            else None
        ),
        "conditional_direction_mpki": 1000 * direction_misses / instructions,
        "conditional_next_pc_misses": conditional_misses,
        "conditional_next_pc_miss_percent": (
            100 * conditional_misses / conditional if conditional else None
        ),
        "conditional_next_pc_mpki": 1000 * conditional_misses / instructions,
        "all_next_pc_misses": all_misses,
        "all_next_pc_mpki": 1000 * all_misses / instructions,
        "conditional_share_of_next_pc_misses_percent": (
            100 * conditional_misses / all_misses if all_misses else None
        ),
    }


def report_motivation(experiment, experiment_name):
    timing_file = experiment / "batch-timing.json"
    if timing_file.exists():
        batch = json.loads(timing_file.read_text())
        if batch.get("oracle_mode") == "replay":
            raise ValueError(
                "Motivation report requires a baseline, not replay"
            )

    rows = []
    failed = False
    for benchmark in benchmark_directories(experiment):
        try:
            metrics = motivation_metrics(
                benchmark_stats(experiment, benchmark)
            )
        except (OSError, ValueError) as exc:
            print(f"Warning: {benchmark}: {exc}", file=sys.stderr)
            failed = True
            continue
        rows.append({"benchmark": benchmark.name, **metrics})
        rate = metrics["conditional_direction_miss_percent"]
        rate_text = f"{rate:.2f}%" if rate is not None else "N/A"
        print(
            f"{benchmark.name}: conditional direction misses "
            f"{metrics['conditional_direction_misses']} "
            f"({rate_text}, "
            f"{metrics['conditional_direction_mpki']:.3f} MPKI); "
            f"conditional next-PC misses "
            f"{metrics['conditional_next_pc_misses']}"
        )
    if not rows:
        raise ValueError(
            f"No valid motivation statistics found in {experiment}"
        )

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output = OUTPUT_DIR / f"{experiment_name}_motivation.csv"
    with output.open("w", newline="") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    print(f"Saved motivation statistics to {output}")

    plt = get_pyplot()
    for key, label, suffix in (
        (
            "conditional_direction_mpki",
            "Conditional direction misses per 1,000 committed instructions",
            "conditional_direction_mpki",
        ),
        (
            "conditional_next_pc_mpki",
            "Conditional next-PC misses per 1,000 committed instructions",
            "conditional_next_pc_mpki",
        ),
    ):
        fig, ax = plt.subplots(figsize=(max(8, len(rows)), 5))
        ax.bar([row["benchmark"] for row in rows], [row[key] for row in rows])
        ax.set_xlabel("Benchmark")
        ax.set_ylabel(label)
        ax.set_title(f"{label}: {experiment_name}")
        ax.tick_params(axis="x", labelrotation=45)
        fig.tight_layout()
        output = OUTPUT_DIR / f"{experiment_name}_{suffix}.png"
        try:
            fig.savefig(output, dpi=150)
        finally:
            plt.close(fig)
        print(f"Saved plot to {output}")
    return failed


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


def get_pyplot():
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    return plt


def report_speedup(baseline, experiment, experiment_name):
    def batch(root):
        data = json.loads((root / "batch-timing.json").read_text())
        if data["status"] != "finished":
            raise ValueError(f"{root}: batch did not finish")
        return data

    reference = batch(baseline)
    replay = batch(experiment)
    if (
        reference["oracle_mode"] != "record"
        or replay["oracle_mode"] != "replay"
    ):
        raise ValueError(
            "Expected a trace-recording baseline and an oracle replay"
        )
    if reference["configuration"] != replay["configuration"]:
        raise ValueError("Baseline and oracle configurations differ")
    if (
        not isinstance(reference["benchmarks"], list)
        or not isinstance(replay["benchmarks"], list)
        or not replay["benchmarks"]
        or len(set(reference["benchmarks"])) != len(reference["benchmarks"])
        or len(set(replay["benchmarks"])) != len(replay["benchmarks"])
        or set(reference["benchmarks"]) != set(replay["benchmarks"])
    ):
        raise ValueError("Baseline and oracle benchmark sets differ")

    rows = []
    for name in sorted(replay["benchmarks"]):
        if (
            not isinstance(name, str)
            or name in ("", ".", "..")
            or (Path(name).name != name)
        ):
            raise ValueError("Invalid benchmark name in batch metadata")
        failed_runs = [
            str(root)
            for root, data in ((baseline, reference), (experiment, replay))
            if data["exit_codes"].get(name) != 0
        ]
        if failed_runs:
            print(
                f"Warning: {name}: skipping unsuccessful run(s): "
                f"{', '.join(failed_runs)}",
                file=sys.stderr,
            )
            continue
        trace_paths = []
        for root, parameter in (
            (baseline, "oracleRecord"),
            (experiment, "oracleReplay"),
        ):
            config = configparser.ConfigParser(interpolation=None)
            with (root / name / "config.ini").open() as config_file:
                config.read_file(config_file)
            trace_paths.append(config[BRANCH_STAT][parameter])
        expected = (
            Path(replay["oracle_trace_root"]) / name / "branch-trace.txt"
        )
        if (
            not trace_paths[0]
            or trace_paths[0] != trace_paths[1]
            or Path(trace_paths[0]) != expected
        ):
            raise ValueError(
                f"{name}: replay did not use this baseline's trace"
            )

        results = []
        for root, data in ((baseline, reference), (experiment, replay)):
            path = root / name
            if (
                data["exit_codes"].get(name) != 0
                or (path / "exit-code.txt").read_text().strip() != "0"
            ):
                raise ValueError(f"{path}: simulation did not succeed")
            log = (path / "run.log").read_text()
            if not re.search(
                r"Simulated .* instructions on .+ \(detailed\)", log
            ):
                raise ValueError(f"{path}: detailed phase did not complete")
            stats = read_stats(path / "stats.log", first_dump=root == baseline)
            results.append(stats)
        base_stats, oracle_stats = results
        if "Replayed " not in log:
            raise ValueError(f"{experiment / name}: oracle did not finalize")
        base_branches = branch_counts(base_stats)["All"][0]
        oracle_branches, oracle_misses = branch_counts(oracle_stats)["All"]
        if oracle_misses != 0:
            raise ValueError(f"{name}: oracle has committed branch misses")
        corrections = stat_value(
            oracle_stats, f"{BRANCH_STAT}.corrected_0::total"
        )
        if not corrections.is_integer():
            raise ValueError(f"{name}: invalid branch correction count")
        corrections = int(corrections)
        base_insts = stat_value(base_stats, INST_STAT)
        if base_insts == 0 or base_insts != stat_value(
            oracle_stats, INST_STAT
        ):
            raise ValueError(f"{name}: committed instruction counts differ")
        base_ipc = stat_value(base_stats, IPC_STAT)
        oracle_ipc = stat_value(oracle_stats, IPC_STAT)
        if base_ipc == 0:
            raise ValueError(f"{name}: baseline IPC is zero")
        rows.append(
            (
                name,
                base_ipc,
                oracle_ipc,
                oracle_ipc / base_ipc,
                (oracle_ipc / base_ipc - 1) * 100,
                corrections,
                base_branches,
                oracle_branches,
            )
        )

    if not rows:
        raise ValueError("No successful benchmark pairs to compare")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    csv_output = OUTPUT_DIR / f"{experiment_name}_speedup.csv"
    with csv_output.open("w", newline="") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(
            (
                "benchmark",
                "baseline_ipc",
                "oracle_ipc",
                "oracle_normalized_ipc",
                "speedup_percent",
                "branch_corrections",
                "baseline_committed_branches",
                "oracle_committed_branches",
            )
        )
        writer.writerows(rows)
    for (
        name,
        base_ipc,
        oracle_ipc,
        normalized_ipc,
        speedup_percent,
        corrections,
        base_branches,
        oracle_branches,
    ) in rows:
        print(
            f"{name}: {base_ipc:.4f} -> {oracle_ipc:.4f} IPC, "
            f"{normalized_ipc:.4f} normalized, {speedup_percent:+.2f}%; "
            f"committed branches: {base_branches} baseline, "
            f"{oracle_branches} oracle"
        )
        if corrections:
            print(
                f"Warning: {name}: {corrections} speculative or in-flight "
                "branch corrections; this is not a no-correction oracle",
                file=sys.stderr,
            )
    print(f"Saved speedup to {csv_output}")

    plt = get_pyplot()
    fig, ax = plt.subplots(figsize=(max(8, len(rows) * 1.2), 5))
    positions = range(len(rows))
    ax.bar(
        [position - 0.2 for position in positions],
        [1.0 for row in rows],
        width=0.4,
        label="Baseline",
    )
    ax.bar(
        [position + 0.2 for position in positions],
        [row[3] for row in rows],
        width=0.4,
        label="Oracle replay",
    )
    ax.set_xticks(list(positions))
    ax.set_xticklabels([row[0] for row in rows], rotation=45)
    ax.set_xlabel("Benchmark")
    for position, row in zip(positions, rows):
        ax.annotate(
            f"{row[4]:+.2f}%",
            (position + 0.2, row[3]),
            xytext=(0, 3),
            textcoords="offset points",
            ha="center",
        )
    ax.margins(y=0.15)
    ax.set_ylabel("Normalized IPC (baseline = 1)")
    ax.set_title("IPC improvement with branch oracle replay")
    ax.legend()
    fig.tight_layout()
    output = OUTPUT_DIR / f"{experiment_name}_ipc_comparison.png"
    try:
        fig.savefig(output, dpi=150)
    finally:
        plt.close(fig)
    print(f"Saved IPC comparison to {output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--results",
        required=True,
        help="experiment folder under RESULTS_ROOT, e.g. baseline",
    )
    reports = parser.add_mutually_exclusive_group()
    reports.add_argument(
        "--branch-stats",
        action="store_true",
        help="report committed branch counts and next-PC mispredictions",
    )
    reports.add_argument(
        "--motivation",
        action="store_true",
        help="report baseline conditional direction and next-PC misses",
    )
    reports.add_argument(
        "--baseline",
        help="trace-recording baseline folder to compare with this replay",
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

    if args.baseline:
        if (
            args.baseline in ("", ".", "..")
            or Path(args.baseline).name != args.baseline
        ):
            parser.error("--baseline must be a single folder name")
        try:
            report_speedup(
                RESULTS_ROOT / args.baseline, experiment, args.results
            )
        except ImportError:
            parser.exit(
                1,
                "Install matplotlib with: python3 -m pip install matplotlib\n",
            )
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            configparser.Error,
        ) as exc:
            parser.exit(1, f"Cannot compare results: {exc}\n")
        return

    if args.motivation:
        try:
            failed = report_motivation(experiment, args.results)
        except ImportError:
            parser.exit(
                1,
                "Install matplotlib with: python3 -m pip install matplotlib\n",
            )
        except (OSError, ValueError, KeyError, TypeError) as exc:
            parser.exit(1, f"Cannot report motivation: {exc}\n")
        if failed:
            parser.exit(
                1, "Some benchmark results were invalid; see warnings\n"
            )
        return

    if args.branch_stats:
        try:
            failed = report_branches(experiment, args.results)
        except ValueError as exc:
            parser.exit(1, f"{exc}\n")
        if failed:
            parser.exit(
                1, "Some benchmark results were invalid; see warnings\n"
            )
        return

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
            stats = read_stats(
                stats_file, first_dump=uses_first_dump(experiment)
            )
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
        plt = get_pyplot()
    except ImportError:
        parser.exit(
            1, "Install matplotlib with: python3 -m pip install matplotlib\n"
        )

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
