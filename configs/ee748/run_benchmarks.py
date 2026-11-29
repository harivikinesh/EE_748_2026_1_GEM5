#!/usr/bin/env python3
"""EE 748 batch driver, distributed under the repository LICENSE."""

import argparse
import hashlib
import json
import shlex
import shutil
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
parser.add_argument("--l3-replacement-policy", default="LRURP")
oracle = parser.add_mutually_exclusive_group()
oracle.add_argument(
    "--oracle-record",
    action="store_true",
    help="Record a branch trace, extending the detailed run by the tail",
)
oracle.add_argument(
    "--oracle-replay-root",
    type=Path,
    help="Replay traces from a completed --oracle-record batch",
)
parser.add_argument(
    "--trace-tail-insts",
    type=int,
    default=100_000,
    help="Extra detailed instructions recorded beyond the measurement window",
)
parser.add_argument("--dry-run", action="store_true")
args = parser.parse_args()
if min(args.jobs, args.detailed_insts, args.trace_tail_insts) < 1:
    parser.error(
        "jobs, detailed instructions, and trace tail must be positive"
    )
root = args.benchmark_root.resolve()
output = args.output_root.resolve()

# Folder, executable, fast-forward position, and O3 start position.
specs = {
    "astar": ("473.astar", "astar", 0, 181_000_000),
    "bzip2": ("401.bzip2", "bzip2", 0, 55_000_000),
    "hmmer": ("456.hmmer", "hmmer", 0, 16_000_000),
    "lbm": ("470.lbm", "lbm", 0, 93_000_000),
    "mcf": ("429.mcf", "mcf", 106_000_000, 306_000_000),
    "milc": ("433.milc", "milc", 0, 8_000_000),
    "namd": ("444.namd", "namd", 1_446_000_000, 1_646_000_000),
    "sphinx": ("482.sphinx3", "sphinx_livepretend", 0, 0),
    "gamess": ("416.gamess", "gamess", 234_000_000, 434_000_000),
    # Multiple reference workloads; the profiled input is unknown.
    # "perlbench": ("400.perlbench", "perlbench", 251_000_000, 451_000_000),
    # "gcc": ("403.gcc", "gcc", 0, 100_000_000),
    "zeusmp": ("434.zeusmp", "zeusmp", 435_000_000, 635_000_000),
    "gromacs": ("435.gromacs", "gromacs", 1_077_000_000, 1_277_000_000),
    "cactusADM": ("436.cactusADM", "cactusADM", 790_000_000, 990_000_000),
    "leslie3d": ("437.leslie3d", "leslie3d", 1_892_000_000, 2_092_000_000),
    # "gobmk": ("445.gobmk", "gobmk", 0, 35_000_000),
    # "soplex": ("450.soplex", "soplex", 2_762_000_000, 2_962_000_000),
    "povray": ("453.povray", "povray", 67_000_000, 267_000_000),
    "calculix": ("454.calculix", "calculix", 6_067_000_000, 6_267_000_000),
    "sjeng": ("458.sjeng", "sjeng", 1_125_000_000, 1_325_000_000),
    "GemsFDTD": ("459.GemsFDTD", "GemsFDTD", 1_613_000_000, 1_813_000_000),
    "libquantum": (
        "462.libquantum",
        "libquantum",
        1_026_000_000,
        1_226_000_000,
    ),
    # "h264ref": ("464.h264ref", "h264ref", 2_581_000_000, 2_781_000_000),
    "omnetpp": ("471.omnetpp", "omnetpp", 149_000_000, 349_000_000),
    "wrf": ("481.wrf", "wrf", 2_529_000_000, 2_729_000_000),
    # Xalan's executable and SPEC metadata are missing.
    # "Xalan": ("483.xalancbmk", "Xalan", 457_000_000, 657_000_000),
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

configuration = {
    "benchmark_root": str(root),
    "detailed_insts": args.detailed_insts,
    "replacement_policies": {
        level: getattr(args, f"{level}_replacement_policy")
        for level in ("l1i", "l1d", "l2", "l3")
    },
    "positions": {name: list(specs[name][2:]) for name in selected},
}


def file_hash(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


if not args.dry_run:
    try:
        configuration["gem5_sha256"] = file_hash(REPO / "build/X86/gem5.opt")
        configuration["config_sha256"] = {
            name: file_hash(REPO / "configs/ee748" / name)
            for name in (
                "se.py",
                "se_kvm.py",
                "se_run.py",
                "run_benchmarks.py",
            )
        }
        configuration["benchmark_sha256"] = {
            name: file_hash(
                root
                / specs[name][0]
                / "exe"
                / f"{specs[name][1]}_base.gcc44-64bit"
            )
            for name in selected
        }
    except OSError as error:
        parser.error(f"Cannot fingerprint run inputs: {error}")
trace_root = (
    args.oracle_replay_root.resolve() if args.oracle_replay_root else None
)
if trace_root and not args.dry_run:
    try:
        record = json.loads((trace_root / "batch-timing.json").read_text())
        recorded_config = record["configuration"]
        if (
            record["status"] != "finished"
            or record["oracle_mode"] != "record"
            or record["trace_tail_insts"] < 1
            or any(
                recorded_config[key] != configuration[key]
                for key in (
                    "benchmark_root",
                    "detailed_insts",
                    "replacement_policies",
                    "gem5_sha256",
                    "config_sha256",
                )
            )
            or any(
                recorded_config["positions"].get(name)
                != configuration["positions"][name]
                for name in selected
            )
            or any(
                recorded_config["benchmark_sha256"].get(name)
                != configuration["benchmark_sha256"][name]
                for name in selected
            )
        ):
            raise ValueError("recording configuration does not match replay")
        for name in selected:
            trace = trace_root / name / "branch-trace.txt"
            if (
                record["exit_codes"].get(name) != 0
                or (trace_root / name / "exit-code.txt").read_text().strip()
                != "0"
            ):
                raise ValueError(f"{name}: trace run did not succeed")
            with trace.open("rb") as stream:
                if stream.readline() != b"GEM5_X86_BRANCH_TRACE_V1\n":
                    raise ValueError(f"{name}: invalid trace header")
                stream.seek(max(0, trace.stat().st_size - 128))
                lines = stream.read().splitlines()
                if not lines or not lines[-1].startswith(b"END "):
                    raise ValueError(f"{name}: trace was not finalized")
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(f"Cannot replay branch traces: {error}")


def run(name):
    folder, executable, fastforward, detailed_start = specs[name]
    # KVM overshoot varies per run, which would misalign trace and replay.
    no_kvm = bool(args.oracle_record or trace_root)
    if fastforward <= FAST_FORWARD_THRESHOLD and not no_kvm:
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
        # The path string shapes the process image, so replay must reuse
        # the recording's exact path for the trace to stay aligned.
        result_dir = trace_root / name if trace_root else out
        inputs = [
            "3000",
            str(result_dir / "reference.dat"),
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
    elif name in ("zeusmp", "GemsFDTD", "wrf"):
        inputs = []
    elif name == "gromacs":
        inputs = ["-silent", "-deffnm", "gromacs", "-nice", "0"]
    elif name == "cactusADM":
        inputs = ["benchADM.par"]
    elif name == "leslie3d":
        inputs = []
        stdin = out / "leslie3d.in"
    elif name == "povray":
        inputs = ["SPEC-benchmark-ref.ini"]
    elif name == "calculix":
        inputs = ["-i", "hyperviscoplastic"]
    elif name == "sjeng":
        inputs = ["ref.txt"]
    elif name == "libquantum":
        inputs = ["1397", "8"]
    elif name == "omnetpp":
        inputs = ["omnetpp.ini"]
    elif name == "sphinx":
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
        "--l3-replacement-policy",
        args.l3_replacement_policy,
        "--binary",
        str(binary),
    ]
    if no_kvm and fastforward > FAST_FORWARD_THRESHOLD:
        command.append("--no-kvm")
    if args.oracle_record:
        command += [
            "--branch-record-trace",
            str(out / "branch-trace.txt"),
            "--branch-trace-tail",
            str(args.trace_tail_insts),
        ]
    elif trace_root:
        command += [
            "--branch-replay-trace",
            str(trace_root / name / "branch-trace.txt"),
        ]
    for level in ("l1i", "l1d", "l2"):
        policy = getattr(args, f"{level}_replacement_policy")
        if policy is not None:
            command += [f"--{level}-replacement-policy", policy]
    if name in (
        "gamess",
        "zeusmp",
        "gromacs",
        "cactusADM",
        "leslie3d",
        "calculix",
        "GemsFDTD",
        "wrf",
    ):
        library = REPO.parent / "legacy-runtime/usr/lib/x86_64-linux-gnu"
        if not args.dry_run and not (library / "libgfortran.so.3").is_file():
            print(f"{name}: run util/ee748/setup-gamess-runtime.sh first")
            return 1
        command += ["--library-path", str(library)]
    if stdin:
        command += ["--stdin-file", str(stdin)]
    argument_file = name in ("namd", "gromacs", "calculix")
    if argument_file:
        command += ["--input-file", str(out / "arguments.txt")]
    elif inputs:
        command += ["--inputs", *inputs]
    if args.dry_run:
        print(
            f"{name}: cd {shlex.quote(str(cwd))} && {shlex.join(command)}",
            flush=True,
        )
        if argument_file:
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
    try:
        if name == "gamess":
            for source in ref.iterdir():
                if source.is_file():
                    shutil.copy2(source, out / source.name)
        if name in (
            "zeusmp",
            "gromacs",
            "cactusADM",
            "leslie3d",
            "povray",
            "calculix",
            "sjeng",
            "GemsFDTD",
            "omnetpp",
            "wrf",
        ):
            common = bench / "data/all/input"
            if common.is_dir():
                shutil.copytree(common, out, dirs_exist_ok=True)
            shutil.copytree(ref, out, dirs_exist_ok=True)
            if name == "wrf":
                shutil.copy2(common / "le/32/RRTM_DATA", out / "RRTM_DATA")
        if argument_file:
            (out / "arguments.txt").write_text(shlex.join(inputs) + "\n")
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
        "configuration": configuration,
        "oracle_mode": (
            "record"
            if args.oracle_record
            else "replay" if trace_root else "off"
        ),
        "trace_tail_insts": args.trace_tail_insts if args.oracle_record else 0,
        "oracle_trace_root": str(trace_root) if trace_root else None,
    }
    timing_path.write_text(json.dumps(record, indent=2) + "\n")
    print(f"Batch wall time: {elapsed:.1f} seconds; {timing_path}", flush=True)
raise SystemExit(exit_code)
