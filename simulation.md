## EE748 Assignment 2 Simulation

To run the three Assignment 2 core models:

| Run | Core | Flags |
| --- | --- | --- |
| Baseline | Out-of-order (O3), single issue queue | *(none)* |
| In-order (InO) | MinorCPU | `--cpu-type minor` |
| Freeflow | O3 with three in-order queues A/B/C | `--freeflow` |

### Hardware model (shared by all runs)

Defined once in `configs/ee748/a2_config.py` and used by both `se.py` and
`se_kvm.py`.

- 2 GHz, 2-wide; hybrid local/global (tournament) branch predictor
- Execution units: 2 int, 1 FP, 1 branch (on an int ALU), 1 load/store
- L1I 32 KB 4-way, L1D 32 KB 8-way (4 cycles, 8 MSHRs), L2 512 KB 8-way
  (8 cycles, 12 MSHRs); no L3; LRU everywhere by default
- L1D stride prefetcher, 16 streams
- Main memory: 4 GB/s, 45 ns access latency
- O3 and Freeflow: 64-entry ROB (`--rob-entries`), `commitToFetchDelay=1`
- Freeflow: 3 in-order queues of 21 entries (`--ff-queue-entries`) sharing
  one FU pool; the ROB acts as the scoreboard

The in-order core has no ROB or issue queue. The 9-cycle branch penalty is
not a parameter in gem5; it emerges from pipeline depth.

### Build

```sh
scons build/X86/gem5.opt -j <jobs>
```

Rebuild after any change in `src/cpu/o3`. Freeflow needs this modified tree;
the baseline O3 and InO runs use the same binary.

### Run

1. Start the container.

    ```sh
    cd EE_748_gem5
    ./run-gem5-container.sh --kvm
    ```

2. Run a batch from `gem5/`. Use a **fresh output root per run**; the wrapper
   refuses to reuse one. Fast-forward and O3 start positions per benchmark
   are set in `configs/ee748/run_benchmarks.py`.

    ```sh
    # Baseline (O3)
    python3 configs/ee748/run_benchmarks.py --jobs 4 \
        --output-root ../gem5_out/O3

    # In-order (MinorCPU)
    python3 configs/ee748/run_benchmarks.py --cpu-type minor --jobs 4 \
        --output-root ../gem5_out/InO

    # Freeflow
    python3 configs/ee748/run_benchmarks.py --freeflow --jobs 4 \
        --output-root ../gem5_out/freeflow
    ```

3. Optional flags (any run unless noted):

    | Flag | Meaning |
    | --- | --- |
    | `<bench> ...` | Run only the named benchmarks (astar, bzip2, hmmer, lbm, mcf, milc, namd, sphinx, gamess) |
    | `--dry-run` | Print the commands without running |
    | `--detailed-insts N` | Detailed instructions (default 50M) |
    | `--rob-entries N` | ROB size (O3 and Freeflow) |
    | `--ff-queue-entries N` | Entries per Freeflow queue |
    | `--l1i-replacement-policy`, `--l1d-replacement-policy`, `--l2-replacement-policy` | Cache replacement policy (default `LRURP`) |

    `--freeflow` cannot be combined with `--cpu-type minor`.

    Example single benchmark preview:

    ```sh
    python3 configs/ee748/run_benchmarks.py --freeflow --dry-run mcf \
        --output-root ../gem5_out/a2_freeflow
    ```

### Outputs

Each benchmark writes `run.log`, `stats.log` and `exit-code.txt` under its
own folder in the output root. Check `run.log` first on errors.

Useful Freeflow stats in `stats.log`: `iq.ffIssued`, `iq.ffHeadBlocked`,
`iq.ffFistInserts`, `iq.ffFistInvalidates`, `decode.ffSteered`,
`iew.ffQueueFullEvents`.

### Plot

```sh
cd gem5/
python3 configs/ee748/plot.py --results ../../../gem5_out/InO
```

### Benchmark Notes

| Benchmark | Suite | What it does |
| --- | --- | --- |
| astar | INT | A* path-finding on 2D maps and graphs |
| bzip2 | INT | Burrows-Wheeler compression |
| mcf | INT | Network simplex on a large graph |
| hmmer | INT | Hidden-Markov-model protein search |
| milc | FP | Lattice QCD, 4D grid sweeps |
| lbm | FP | Lattice-Boltzmann fluid dynamics |
| namd | FP | Molecular dynamics |
| gamess | FP | Quantum chemistry |
| sphinx3 | FP | Speech recognition (Gaussian scoring) |
