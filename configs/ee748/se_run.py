# SPDX-License-Identifier: BSD-3-Clause
"""Dispatch to the EE748 SE config selected by the fast-forward position."""

import argparse
import sys
from pathlib import Path

FAST_FORWARD_THRESHOLD = 10_000_000

parser = argparse.ArgumentParser(add_help=False)
parser.add_argument("--fastforward-insts", type=int, default=0)
parser.add_argument("--warmup-insts", type=int)
parser.add_argument("--no-kvm", action="store_true")
args, _ = parser.parse_known_args()
if args.no_kvm:
    # Deterministic atomic fast-forward; KVM overshoot varies per run.
    sys.argv.remove("--no-kvm")

if args.fastforward_insts < 0:
    parser.error("--fastforward-insts must be nonnegative")

config_dir = Path(__file__).resolve().parent
if args.no_kvm:
    config_path = config_dir / "se.py"
elif args.fastforward_insts > FAST_FORWARD_THRESHOLD:
    config_path = config_dir / "se_kvm.py"
else:
    config_path = config_dir / "se.py"
    if args.fastforward_insts and not args.no_kvm:
        if args.warmup_insts is None:
            parser.error("--warmup-insts is required")
        args.warmup_insts += args.fastforward_insts


def replace_argument(name: str, value: int) -> None:
    option = f"--{name}"
    for index, argument in enumerate(sys.argv[1:], start=1):
        if argument == option:
            if index + 1 >= len(sys.argv):
                parser.error(f"{option} requires a value")
            sys.argv[index + 1] = str(value)
            return
        if argument.startswith(f"{option}="):
            sys.argv[index] = f"{option}={value}"
            return
    sys.argv.extend([option, str(value)])


if args.fastforward_insts <= FAST_FORWARD_THRESHOLD and not args.no_kvm:
    replace_argument("fastforward-insts", 0)
    if args.fastforward_insts and args.warmup_insts is not None:
        replace_argument("warmup-insts", args.warmup_insts)

sys.argv[0] = str(config_path)
scope = {"__file__": str(config_path), "__name__": "__m5_main__"}
exec(
    compile(config_path.read_bytes(), str(config_path), "exec"),
    scope,
)
