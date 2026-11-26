#!/usr/bin/env python3
"""EE 748 batch driver, distributed under the repository LICENSE."""

import argparse
import json
import shlex
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import (
    datetime,
    timezone,
)
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FAST_FORWARD_THRESHOLD = 10_000_000
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("benchmarks", nargs="*")
parser.add_argument("--jobs", type=int, default=1)
parser.add_argument(
    "--benchmark-root", type=Path, default=REPO.parent / "benchmarks/CPU2006"
)
parser.add_argument(
    "--output-root", type=Path, default=REPO.parent / "gem5_out/baseline"
)
parser.add_argument("--detailed-insts", type=int, default=50_000_000)
parser.add_argument("--l1i-replacement-policy")
parser.add_argument("--l1d-replacement-policy")
parser.add_argument("--l2-replacement-policy")
parser.add_argument(
    "--freeflow",
    action="store_true",
    help="Run the Freeflow core instead of the baseline O3 core",
)
parser.add_argument("--cpu-type", choices=["o3", "minor"])
parser.add_argument("--rob-entries", type=int)
parser.add_argument("--ff-queue-entries", type=int)
parser.add_argument("--dry-run", action="store_true")
args = parser.parse_args()
if min(args.jobs, args.detailed_insts) < 1:
    parser.error("jobs and detailed instruction counts must be positive")
root = args.benchmark_root.resolve()
output = args.output_root.resolve()

# Folder, executable, fast-forward position, and O3 start position.
specs = {
    "astar": ("473.astar", "astar", 0, 181_000_000),
    "bzip2": ("401.bzip2", "bzip2", 0, 55_000_000),
    "hmmer": ("456.hmmer", "hmmer", 0, 16_000_000),
    "lbm": ("470.lbm", "lbm", 0, 93_000_000),
    "mcf": ("429.mcf", "mcf", 106000000, 306_000_000),
    "milc": ("433.milc", "milc", 0, 8_000_000),
    "namd": ("444.namd", "namd", 1_446_000_000, 1_646_000_000),
    "sphinx": ("482.sphinx3", "sphinx_livepretend", 0, 0),
    "gamess": ("416.gamess", "gamess", 234_000_000, 434_000_000),
}
selected = args.benchmarks or list(specs)
if len(set(selected)) != len(selected):
    parser.error("Do not repeat benchmark names in a batch")
if set(selected) - specs.keys():
    parser.error("Unknown benchmark; choose: " + ", ".join(specs))
for name in selected:
    fastforward, detailed_start = specs[name][2:]
    if (
        type(fastforward) is not int
        or type(detailed_start) is not int
        or fastforward < 0
        or detailed_start < 0
        or fastforward > detailed_start
        or (fastforward > 0 and fastforward == detailed_start)
    ):
        parser.error(
            f"{name}: expected 0 <= fast-forward <= O3 start (equal only when both 0)"
        )


def run(name):
    folder, executable, fastforward, detailed_start = specs[name]
    if fastforward <= FAST_FORWARD_THRESHOLD:
        fastforward = 0
    warmup = detailed_start - fastforward
    bench = root / folder
    ref = bench / "data/ref/input"
    out = output / name
    cwd = out
    stdin = None
    if name == "astar":
        cwd = ref
        inputs = ["BigLakes2048.cfg"]
    elif name == "bzip2":
        inputs = [str(ref / "input.source")]
    elif name == "hmmer":
        inputs = [str(ref / "nph3.hmm"), str(ref / "swiss41")]
    elif name == "lbm":
        inputs = [
            "3000",
            str(out / "reference.dat"),
            "0",
            "0",
            str(ref / "100_100_130_ldc.of"),
        ]
    elif name == "mcf":
        inputs = [str(ref / "inp.in")]
    elif name == "milc":
        inputs = []
        stdin = ref / "su3imp.in"
    elif name == "namd":
        inputs = [
            "--input",
            str(bench / "data/all/input/namd.input"),
            "--iterations",
            "38",
        ]
    elif name == "gamess":
        inputs = []
        stdin = ref / "cytosine.2.config"
    else:
        cwd = bench / "build/build_base_gcc44-64bit.0000"
        inputs = ["ctlfile", ".", "args.an4"]
    binary = bench / f"exe/{executable}_base.gcc44-64bit"
    config = REPO / "configs/ee748/se_run.py"
    command = [
        str(REPO / "build/X86/gem5.opt"),
        "-d",
        str(out),
        "--stats-file=stats.log",
        str(config),
        "--fastforward-insts",
        str(fastforward),
        "--warmup-insts",
        str(warmup),
        "--detailed-insts",
        str(args.detailed_insts),
        "--binary",
        str(binary),
    ]
    for level in ("l1i", "l1d", "l2"):
        policy = getattr(args, f"{level}_replacement_policy")
        if policy is not None:
            command += [f"--{level}-replacement-policy", policy]
    if args.cpu_type is not None:
        command += ["--cpu-type", args.cpu_type]
    if args.freeflow:
        command.append("--freeflow")
    if args.rob_entries is not None:
        command += ["--rob-entries", str(args.rob_entries)]
    if args.ff_queue_entries is not None:
        command += ["--ff-queue-entries", str(args.ff_queue_entries)]
    if name == "gamess":
        library = REPO.parent / "legacy-runtime/usr/lib/x86_64-linux-gnu"
        if not args.dry_run and not (library / "libgfortran.so.3").is_file():
            print("gamess: run util/ee748/setup-gamess-runtime.sh first")
            return 1
        command += ["--library-path", str(library)]
    if stdin:
        command += ["--stdin-file", str(stdin)]
    if name == "namd":
        command += ["--input-file", str(out / "arguments.txt")]
    elif inputs:
        command += ["--inputs", *inputs]
    if args.dry_run:
        print(
            f"{name}: cd {shlex.quote(str(cwd))} && {shlex.join(command)}",
            flush=True,
        )
        if name == "namd":
            print("arguments.txt: " + shlex.join(inputs), flush=True)
        return 0
    if out.exists():
        print(
            f"{name}: output already exists: {out}; choose a new output root"
        )
        return 1
    if not binary.is_file() or not Path(command[0]).is_file():
        print(f"{name}: missing gem5 binary or benchmark: {binary}")
        return 1
    print(f"{name}: starting; logs in {out}", flush=True)
    out.mkdir(parents=True)
    if name == "gamess":
        # GAMESS resolves its input and scratch files against its working dir.
        import shutil

        for source in ref.iterdir():
            if source.is_file():
                shutil.copy2(source, out / source.name)
    if name == "namd":
        (out / "arguments.txt").write_text(shlex.join(inputs) + "\n")
    try:
        with (out / "run.log").open("w") as log:
            result = subprocess.run(
                command,
                cwd=cwd,
                stdout=log,
                stderr=subprocess.STDOUT,
                check=False,
            )
        (out / "exit-code.txt").write_text(str(result.returncode) + "\n")
        print(f"{name}: exit {result.returncode}; {out}", flush=True)
        return result.returncode
    except OSError as error:
        print(f"{name}: {error}", flush=True)
        return 1


if args.dry_run:
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        statuses = list(pool.map(run, selected))
    raise SystemExit(1 if any(statuses) else 0)

output.mkdir(parents=True, exist_ok=True)
timing_path = output / "batch-timing.json"
# Reserve this root so timing records cannot be overwritten by a second batch.
with timing_path.open("x") as timing_file:
    json.dump({"status": "running"}, timing_file)
started_at = datetime.now(timezone.utc).isoformat()
started = time.perf_counter()
exit_code = 1
statuses = []
try:
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        statuses = list(pool.map(run, selected))
    exit_code = 1 if any(statuses) else 0
finally:
    elapsed = time.perf_counter() - started
    record = {
        "status": (
            "finished" if len(statuses) == len(selected) else "interrupted"
        ),
        "started_at_utc": started_at,
        "finished_at_utc": datetime.now(timezone.utc).isoformat(),
        "elapsed_seconds": round(elapsed, 3),
        "jobs": args.jobs,
        "mode": "auto-by-fastforward",
        "benchmarks": selected,
        "exit_codes": dict(zip(selected, statuses)),
        "batch_exit_code": exit_code,
    }
    timing_path.write_text(json.dumps(record, indent=2) + "\n")
    print(f"Batch wall time: {elapsed:.1f} seconds; {timing_path}", flush=True)
raise SystemExit(exit_code)
