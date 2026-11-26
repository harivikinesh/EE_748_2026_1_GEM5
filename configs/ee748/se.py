import argparse
import shlex
from pathlib import Path

from a2_config import (
    Assignment2CacheHierarchy,
    add_cpu_type_arg,
    add_freeflow_args,
    configure_minor,
    configure_o3,
    make_memory,
)

import m5

from gem5.components.boards.simple_board import SimpleBoard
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
    description="Custom SE simulation script with fast-forward and warmup functionality"
)

# Instruction limits
parser.add_argument(
    "--fastforward-insts",
    type=int,
    default=0,
    help="Fast-forward (ATOMIC) instructions",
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
    default="2GHz",
    help="Clk freq of the board. Same as CPU freq in this case.",
)
parser.add_argument(
    "--mem-size", type=str, default="4GiB", help="Size of DRAM"
)
parser.add_argument("--mem-latency", default="45ns")
parser.add_argument("--mem-bandwidth", default="4000000000B/s")

# Cache hierarchy
parser.add_argument("--l1i-size", type=str, default="32KiB")
parser.add_argument("--l1d-size", type=str, default="32KiB")
parser.add_argument("--l2-size", type=str, default="512KiB")
parser.add_argument("--l1i-assoc", type=int, default=4)
parser.add_argument("--l1i-mshrs", type=int, default=8)
parser.add_argument("--l1i-tag-latency", type=int, default=4)
parser.add_argument("--l1i-data-latency", type=int, default=4)
parser.add_argument("--l1i-response-latency", type=int, default=4)
parser.add_argument("--l1i-replacement-policy", type=str, default="LRURP")

parser.add_argument("--l1d-assoc", type=int, default=8)
parser.add_argument("--l1d-mshrs", type=int, default=8)
parser.add_argument("--l1d-tag-latency", type=int, default=4)
parser.add_argument("--l1d-data-latency", type=int, default=4)
parser.add_argument("--l1d-response-latency", type=int, default=4)
parser.add_argument("--l1d-replacement-policy", type=str, default="LRURP")

parser.add_argument("--l2-assoc", type=int, default=8)
parser.add_argument("--l2-mshrs", type=int, default=12)
parser.add_argument("--l2-tag-latency", type=int, default=8)
parser.add_argument("--l2-data-latency", type=int, default=8)
parser.add_argument("--l2-response-latency", type=int, default=8)
parser.add_argument("--l2-replacement-policy", type=str, default="LRURP")

parser.add_argument("--stdin-file", help="File supplied to benchmark stdin")
parser.add_argument(
    "--library-path", help="Library path for the simulated binary"
)
add_freeflow_args(parser)
add_cpu_type_arg(parser)
args = parser.parse_args()
if (
    args.fastforward_insts < 0
    or args.warmup_insts < 0
    or args.detailed_insts <= 0
    or (args.fastforward_insts > 0 and args.warmup_insts == 0)
):
    parser.error(
        "Fast-forward/warmup must be nonnegative, detail positive, "
        "and warmup positive when fast-forwarding"
    )
direct_o3 = args.fastforward_insts == 0 and args.warmup_insts == 0
if args.num_cores < 1:
    parser.error("--num-cores must be positive")
if args.input_file and args.inputs:
    parser.error("Use either --inputs or --input-file")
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
cache_hierarchy = Assignment2CacheHierarchy(args)
memory = make_memory(args)
# --------------------------------------------------

# Processor setup
# ---------------------------------------------------------------------------------
requires(
    isa_required=ISA.X86,  # Ensures that the gem5 binary is built with X86 ISA
)
# SwitchableProcessor expects a dictonary, mapping string keys -> lists of SimpleCore
switchable_cores = {
    "atomic": [
        SimpleCore(cpu_type=CPUTypes.ATOMIC, core_id=i, isa=ISA.X86)
        for i in range(args.num_cores)
    ],
    "timing": [
        SimpleCore(cpu_type=CPUTypes.TIMING, core_id=i, isa=ISA.X86)
        for i in range(args.num_cores)
    ],
    "o3": [
        SimpleCore(
            cpu_type=(
                CPUTypes.MINOR if args.cpu_type == "minor" else CPUTypes.O3
            ),
            core_id=i,
            isa=ISA.X86,
        )
        for i in range(args.num_cores)
    ],
}
if args.cpu_type == "minor" and args.freeflow:
    parser.error("--freeflow requires --cpu-type o3")
for core in switchable_cores["o3"]:
    if args.cpu_type == "minor":
        configure_minor(core.get_simobject())
        continue
    configure_o3(
        core.get_simobject(),
        freeflow=args.freeflow,
        ff_queue_entries=args.ff_queue_entries,
        rob_entries=args.rob_entries,
    )
if args.fastforward_insts > 0:
    starting_cores = "atomic"
elif direct_o3:
    starting_cores = "o3"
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
# ---------------------------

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
def exit_event_handler():  # This function must be defined before defining the simulator as the simulator will call this function on exit events to decide what to do next
    """
    Generator used by Simulator.on_exit_event for ExitEvent.MAX_INSTS.
    Each yield False continues the simulation; yield True stops the simulator.
    The order is:
      1) ATOMIC (fast-forward) -> switch to TIMING
      2) TIMING (warmup)       -> switch to O3
      3) O3 (detailed)         -> stop
    """
    # 1) Fast-forward completed (ATOMIC)
    core_type = processor.get_cores()[0].get_type()
    if args.fastforward_insts > 0:
        actual_sim_insts = simulator.get_instruction_count()
        print(
            f"{BOLD_YELLOW}Simulated {actual_sim_insts} instructions on {core_type} (fast-forward).{RESET}"
        )
        processor.switch_to_processor("timing")
        core_type = processor.get_cores()[0].get_type()
        print(f"{BOLD_BLUE}Switched to {core_type} (warmup){RESET}")
        board.set_mem_mode(get_mem_mode(core_type))
        simulator.schedule_max_insts(args.warmup_insts)
        yield False  # continue simulation

    # 2) Warmup completed (TIMING); skipped when starting directly on O3
    if not direct_o3:
        actual_sim_insts = simulator.get_instruction_count()
        print(
            f"{BOLD_YELLOW}Simulated {actual_sim_insts} instructions on {core_type} (warmup).{RESET}"
        )
        processor.switch_to_processor("o3")
        core_type = processor.get_cores()[0].get_type()
        print(f"{BOLD_BLUE}Switched to {core_type} (detailed){RESET}")
        board.set_mem_mode(get_mem_mode(core_type))
        m5.stats.reset()
        simulator.schedule_max_insts(args.detailed_insts)
        yield False  # continue simulation

    # 3) Detailed completed (O3) -> stop simulation
    actual_sim_insts = simulator.get_instruction_count()
    print(
        f"{BOLD_YELLOW}Simulated {actual_sim_insts} instructions on {core_type} (detailed).{RESET}"
    )
    print(
        f"{BOLD_GREEN}Success: All three-phases of simulation completed!{RESET}"
    )
    yield True  # exit simulation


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
    simulator.schedule_max_insts(args.fastforward_insts)
elif direct_o3:
    simulator.schedule_max_insts(args.detailed_insts)
else:
    simulator.schedule_max_insts(args.warmup_insts)
print(f"{BOLD_BLUE}Starting the simulation!{RESET}")
simulator.run()
# --------------------------------------------------
