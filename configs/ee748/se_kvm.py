import argparse
import shlex
from pathlib import Path

import m5
from m5.objects import *

from gem5.components.boards.simple_board import SimpleBoard
from gem5.components.cachehierarchies.classic.private_l1_private_l2_private_l3_cache_hierarchy import (
    PrivateL1PrivateL2PrivateL3CacheHierarchy,
)
from gem5.components.memory.single_channel import SingleChannelDDR3_1600
from gem5.components.processors.cpu_types import (
    CPUTypes,
    get_mem_mode,
)
from gem5.components.processors.simple_core import SimpleCore
from gem5.components.processors.switchable_processor import (
    SwitchableProcessor,
)
from gem5.isas import ISA
from gem5.resources.resource import (
    BinaryResource,
    FileResource,
)
from gem5.simulate.exit_event import ExitEvent
from gem5.simulate.simulator import Simulator
from gem5.utils.requires import requires

# Parse Command Line Arguments
# --------------------------------------------------------------------------------------------------------------------
parser = argparse.ArgumentParser(
    description="Custom SE simulation script with fast-forward and warmup functionality and uses kvm for the initial fast-forwarding"
)

# Instruction limits
parser.add_argument(
    "--fastforward-insts",
    type=int,
    default=0,
    help="Fast-forward (KVM + ATOMIC) instructions",
)
parser.add_argument(
    "--warmup-insts",
    type=int,
    required=True,
    help="Warmup (TIMING) instructions",
)
parser.add_argument(
    "--detailed-insts",
    type=int,
    required=True,
    help="Detailed (O3) instructions",
)

# Workload
parser.add_argument("--binary", type=str, required=True, help="Path to binary")
parser.add_argument(
    "--inputs", type=str, nargs="*", default=[], help="Binary input arguments"
)
parser.add_argument(
    "--input-file",
    type=str,
    default=None,
    help="Path to a file containing the full set of input arguments (one line).",
)

# Processor and Memory
parser.add_argument(
    "--num-cores", type=int, default=1, help="Number of CPU cores"
)
parser.add_argument(
    "--clk-freq",
    type=str,
    default="3GHz",
    help="Clk freq of the board. Same as CPU freq in this case.",
)
# Cache hierarchy
parser.add_argument("--l1i-size", type=str, default="32KiB")
parser.add_argument("--l1d-size", type=str, default="32KiB")
parser.add_argument("--l2-size", type=str, default="256KiB")
parser.add_argument("--l3-size", type=str, default="1MiB")

# Course cache extensions (defaults preserve the original hierarchy).
parser.add_argument("--l1i-assoc", type=int, default=4)
parser.add_argument("--l1i-mshrs", type=int, default=32)
parser.add_argument("--l1i-tag-latency", type=int, default=4)
parser.add_argument("--l1i-data-latency", type=int, default=4)
parser.add_argument("--l1i-response-latency", type=int, default=4)

parser.add_argument("--l1d-assoc", type=int, default=4)
parser.add_argument("--l1d-mshrs", type=int, default=32)
parser.add_argument("--l1d-tag-latency", type=int, default=4)
parser.add_argument("--l1d-data-latency", type=int, default=4)
parser.add_argument("--l1d-response-latency", type=int, default=4)

parser.add_argument("--l2-assoc", type=int, default=8)
parser.add_argument("--l2-mshrs", type=int, default=64)
parser.add_argument("--l2-tag-latency", type=int, default=10)
parser.add_argument("--l2-data-latency", type=int, default=10)
parser.add_argument("--l2-response-latency", type=int, default=10)

parser.add_argument("--l3-assoc", type=int, default=16)
parser.add_argument("--l3-mshrs", type=int, default=64)
parser.add_argument("--l3-tag-latency", type=int, default=20)
parser.add_argument("--l3-data-latency", type=int, default=20)
parser.add_argument("--l3-response-latency", type=int, default=20)
parser.add_argument("--l1i-replacement-policy", type=str, default="LRURP")
parser.add_argument("--l1d-replacement-policy", type=str, default="LRURP")
parser.add_argument("--l2-replacement-policy", type=str, default="LRURP")
parser.add_argument("--l3-replacement-policy", type=str, default="LRURP")
parser.add_argument(
    "--mem-size", type=str, default="4GiB", help="Size of DRAM"
)

parser.add_argument("--stdin-file", help="File supplied to benchmark stdin")
parser.add_argument(
    "--library-path", help="Library path for the simulated binary"
)
oracle = parser.add_mutually_exclusive_group()
oracle.add_argument("--branch-record-trace", help="Record committed branches")
oracle.add_argument("--branch-replay-trace", help="Replay committed branches")
parser.add_argument("--branch-trace-tail", type=int, default=0)
args = parser.parse_args()
if (
    args.fastforward_insts < 0
    or min(args.warmup_insts, args.detailed_insts) <= 0
):
    parser.error(
        "Fast-forward must be nonnegative; warmup/detail must be positive"
    )
if args.fastforward_insts <= 10_000_000:
    parser.error("Use se_run.py for fast-forward counts up to 10,000,000")
if args.num_cores != 1:
    parser.error("Phase instruction positions require --num-cores=1")
if args.input_file and args.inputs:
    parser.error("Use either --inputs or --input-file")
if args.branch_record_trace and Path(args.branch_record_trace).exists():
    parser.error("Branch trace output already exists")
if args.branch_replay_trace and not Path(args.branch_replay_trace).is_file():
    parser.error("Branch trace input does not exist")
if (args.branch_record_trace and args.branch_trace_tail <= 0) or (
    not args.branch_record_trace and args.branch_trace_tail != 0
):
    parser.error("Recording requires a positive --branch-trace-tail")
# --------------------------------------------------------------------------------------------------------------------
# Color codes for terminal output
BOLD_YELLOW = "\033[1;93m"
BOLD_BLUE = "\033[1;96m"
BOLD_RED = "\033[1;91m"
BOLD_GREEN = "\033[1;92m"
RESET = "\033[0m"
# --------------------------------------------------

# === Memory Heirarchy ===
# --------------------------------------------------
cache_hierarchy = PrivateL1PrivateL2PrivateL3CacheHierarchy(
    l1i_size=args.l1i_size,
    l1d_size=args.l1d_size,
    l2_size=args.l2_size,
    l3_size=args.l3_size,
    l1i_assoc=args.l1i_assoc,
    l1d_assoc=args.l1d_assoc,
    l2_assoc=args.l2_assoc,
    l3_assoc=args.l3_assoc,
    l1i_mshrs=args.l1i_mshrs,
    l1d_mshrs=args.l1d_mshrs,
    l2_mshrs=args.l2_mshrs,
    l3_mshrs=args.l3_mshrs,
    l1i_tag_latency=args.l1i_tag_latency,
    l1i_data_latency=args.l1i_data_latency,
    l1i_response_latency=args.l1i_response_latency,
    l1d_tag_latency=args.l1d_tag_latency,
    l1d_data_latency=args.l1d_data_latency,
    l1d_response_latency=args.l1d_response_latency,
    l2_tag_latency=args.l2_tag_latency,
    l2_data_latency=args.l2_data_latency,
    l2_response_latency=args.l2_response_latency,
    l3_tag_latency=args.l3_tag_latency,
    l3_data_latency=args.l3_data_latency,
    l3_response_latency=args.l3_response_latency,
    l1i_replacement_policy=args.l1i_replacement_policy,
    l1d_replacement_policy=args.l1d_replacement_policy,
    l2_replacement_policy=args.l2_replacement_policy,
    l3_replacement_policy=args.l3_replacement_policy,
)
memory = SingleChannelDDR3_1600(size=args.mem_size)
# --------------------------------------------------

# Processor setup
# ---------------------------------------------------------------------------------
requires(
    isa_required=ISA.X86,  # Ensures that the gem5 binary is built with X86 ISA
    kvm_required=True,
)
# SwitchableProcessor expects a dictonary, mapping string keys -> lists of SimpleCore
switchable_cores = {
    "kvm": [
        SimpleCore(cpu_type=CPUTypes.KVM, core_id=i, isa=ISA.X86)
        for i in range(args.num_cores)
    ],
    "atomic": [
        SimpleCore(cpu_type=CPUTypes.ATOMIC, core_id=i, isa=ISA.X86)
        for i in range(args.num_cores)
    ],
    "timing": [
        SimpleCore(cpu_type=CPUTypes.TIMING, core_id=i, isa=ISA.X86)
        for i in range(args.num_cores)
    ],
    "o3": [
        SimpleCore(cpu_type=CPUTypes.O3, core_id=i, isa=ISA.X86)
        for i in range(args.num_cores)
    ],
}

o3 = switchable_cores["o3"][0].get_simobject()
o3.fetchWidth = 4
o3.decodeWidth = 4
o3.issueWidth = 4
o3.commitWidth = 4
o3.instQueues = [IQUnit(numEntries=64)]
o3.LQEntries = 32
o3.SQEntries = 32
o3.numROBEntries = 192
o3.branchPred = BranchPredictor(
    conditionalBranchPred=TAGE_SC_L_8KB(),
    btb=SimpleBTB(numEntries=4096),
    ras=ReturnAddrStack(numEntries=32),
    oracleRecord=args.branch_record_trace or "",
    oracleReplay=args.branch_replay_trace or "",
)

if args.fastforward_insts > 0:
    starting_cores = "kvm"
else:
    starting_cores = "timing"
processor = SwitchableProcessor(
    switchable_cores=switchable_cores,
    starting_cores=starting_cores,
    clk_freq=args.clk_freq,
)
# ---------------------------------------------------------------------------------

# Board setup
# ---------------------------
board = SimpleBoard(
    clk_freq=args.clk_freq,
    processor=processor,
    memory=memory,
    cache_hierarchy=cache_hierarchy,
)

# Binary & inputs
# -----------------------------------------------------------------
binary = BinaryResource(args.binary)
if args.input_file:
    # Read everything from the file and split into arguments
    with open(args.input_file) as f:
        file_args = shlex.split(f.read())
    print(file_args)
    inputs = file_args
else:
    inputs = args.inputs
board.set_se_binary_workload(
    binary,
    arguments=inputs,
    env_list=(
        [f"LD_LIBRARY_PATH={Path(args.library_path).resolve()}"]
        if args.library_path
        else None
    ),
    stdin_file=(
        FileResource(str(Path(args.stdin_file).resolve()))
        if args.stdin_file
        else None
    ),
)
# -----------------------------------------------------------------


# Simulator flow setup
# ----------------------------------------------------------------------------------------------------
simulation_completed = False


def exit_event_handler():
    global simulation_completed

    core_type = processor.get_cores()[0].get_type()
    if args.fastforward_insts > 0:
        actual_sim_insts = simulator.get_instruction_count()
        overshoot_insts = actual_sim_insts - kvm_fastforward_insts
        print(
            f"{BOLD_YELLOW}Simulated {actual_sim_insts} instructions on {core_type} (fast-forward-1)."
        )
        print(
            f"Overshoot after stage-1 fast-forward = {overshoot_insts} instructions{RESET}"
        )
        processor.switch_to_processor("atomic")
        core_type = processor.get_cores()[0].get_type()
        print(f"{BOLD_BLUE}Switched to {core_type} (fast-forward-2){RESET}")
        board.set_mem_mode(get_mem_mode(core_type))
        if overshoot_insts >= atomic_fastforward_insts:
            print(
                f"{BOLD_RED}Warning: Not enough instructions left for atomic fastforward phase."
            )
            print("Increase atomic_fastforward_insts as needed.")
            print(f"Exiting simulation.{RESET}")
            yield True
        adjusted_atomic_fastforward_limit = (
            atomic_fastforward_insts - overshoot_insts
        )
        print(
            f"{BOLD_YELLOW}Adjusted atomic fastforward limit = {adjusted_atomic_fastforward_limit} instructions{RESET}"
        )
        simulator.schedule_max_insts(adjusted_atomic_fastforward_limit)
        yield False

    if args.fastforward_insts > 0:
        actual_sim_insts = simulator.get_instruction_count()
        overshoot_insts = actual_sim_insts - adjusted_atomic_fastforward_limit
        print(
            f"{BOLD_YELLOW}Simulated {actual_sim_insts} instructions on {core_type} (fast-forward-2)."
        )
        print(
            f"Overshoot after stage-2 fast-forward = {overshoot_insts} instructions{RESET}"
        )
        processor.switch_to_processor("timing")
        core_type = processor.get_cores()[0].get_type()
        print(f"{BOLD_BLUE}Switched to {core_type} (warmup){RESET}")
        board.set_mem_mode(get_mem_mode(core_type))
        if overshoot_insts >= args.warmup_insts:
            print(
                f"{BOLD_RED}Warning: Not enough instructions left for warmup phase."
            )
            print(
                "Decrease --fastforward-insts and/or atomic_fast_forward_insts as needed."
            )
            print(f"Exiting simulation.{RESET}")
            yield True
        adjusted_warmup_limit = args.warmup_insts - overshoot_insts
        print(
            f"{BOLD_YELLOW}Adjusted warmup limit = {adjusted_warmup_limit} instructions{RESET}"
        )
        simulator.schedule_max_insts(adjusted_warmup_limit)
        yield False

    actual_sim_insts = simulator.get_instruction_count()
    print(
        f"{BOLD_YELLOW}Simulated {actual_sim_insts} instructions on {core_type} (warmup).{RESET}"
    )
    if args.fastforward_insts > 0:
        overshoot_insts = actual_sim_insts - adjusted_warmup_limit
        print(
            f"Overshoot after warmup = {overshoot_insts} instructions{RESET}"
        )
        if overshoot_insts >= args.detailed_insts:
            print(
                f"{BOLD_RED}Warning: Not enough instructions left for detailed phase."
            )
            print("Decrease --warmup-insts as needed.")
            print(f"Exiting simulation.{RESET}")
            yield True

    processor.switch_to_processor("o3")
    core_type = processor.get_cores()[0].get_type()
    print(f"{BOLD_BLUE}Switched to {core_type} (detailed){RESET}")
    board.set_mem_mode(get_mem_mode(core_type))
    m5.stats.reset()
    simulator.schedule_max_insts(args.detailed_insts)
    yield False

    actual_sim_insts = simulator.get_instruction_count()
    print(
        f"{BOLD_YELLOW}Simulated {actual_sim_insts} instructions on {core_type} (detailed)."
    )
    if args.branch_record_trace:
        # Preserve the measured baseline before recording fetch-ahead slack.
        m5.stats.dump()
        simulator.schedule_max_insts(args.branch_trace_tail)
        yield False
        print(f"{BOLD_YELLOW}Branch trace tail completed.{RESET}")
    print(f"{BOLD_GREEN}Simulation phases completed.{RESET}")
    if args.branch_record_trace or args.branch_replay_trace:
        o3.branchPred.finishOracleTrace()
    simulation_completed = True
    yield True


# ----------------------------------------------------------------------------------------------------

# Actual Simulator setup
# --------------------------------------------------
simulator = Simulator(
    board=board,
    on_exit_event={
        ExitEvent.MAX_INSTS: exit_event_handler(),
    },
)
# --------------------------------------------------

# Actual simulation starts
# --------------------------------------------------
core_type = processor.get_cores()[0].get_type()
board.set_mem_mode(get_mem_mode(core_type))
if args.fastforward_insts > 0:
    atomic_fastforward_insts = 10_000_000
    kvm_fastforward_insts = args.fastforward_insts - atomic_fastforward_insts
    simulator.schedule_max_insts(kvm_fastforward_insts)
else:
    simulator.schedule_max_insts(args.warmup_insts)
print(f"{BOLD_BLUE}Starting the simulation!{RESET}")
simulator.run()
if not simulation_completed:
    raise RuntimeError(
        "Simulation ended before the detailed instruction limit: "
        f"{simulator.get_last_exit_event_cause()}"
    )
# --------------------------------------------------
