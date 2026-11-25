
## EE748 Simulation

This md files list the instructions to run the simulation for the course work EE748. It assumes you have already setup the gem5 simulator in your machine.

### Instructions

1. Run the docker container.

    ```
    cd EE_748_gem5
    ./run-gem5-container.sh --kvm
    ```

2. Run the simulation, assuming that you have already updated files inside `config/ee748` folder, `run_benchmarks.py`, `se_kvm.py` or any other files you have used to setup the CPU model.

    ```
    cd gem5/configs/ee748/
    ./run_multiple_parallel.sh
    ```

The above will run all the benchmarks parallely in singleshot considering the simpoints that are set in the `config/ee748/run_benchmarks.py` file.

The Assignment 2 configuration has no L3. The wrapper accepts up to three
positional policies, in the order **L1I, L1D, L2**. Any omitted trailing
policies default to `LRURP`. From
`gem5/configs/ee748/`:

```sh
# Run selected benchmarks and preview the commands without running them.
./run_multiple_parallel.sh LRURP LRURP LRU1RP \
    --output-root ../../../gem5_out/lru1 --dry-run astar mcf
```

Remove `--dry-run` to execute the selected benchmarks. Supported policy names
are `LRURP`, `LRUSLOWRP`, `LRU1RP`, and `LRU1SLOWRP`. Use a fresh output root
for each batch; results include each benchmark's `run.log`, `stats.log`, and
`exit-code.txt`.

L1 instruction, L1 data, and L2 replacement policies can be selected
independently in either SE configuration or through the batch wrapper:

```sh
./run_multiple_parallel.sh LRURP \
    --l1i-replacement-policy LRURP \
    --l1d-replacement-policy LRUSLOWRP \
    --l2-replacement-policy LRU1RP \
    --output-root ../../../gem5_out/cache_policies --dry-run astar mcf
```

Named policy options override positional values. Put benchmark names after an
option (such as `--dry-run`) or after all three policy arguments, so they are
not mistaken for policy names. A single positional policy now selects L1I,
and policy names must be concrete gem5 replacement policies; some require
additional parameters and cannot be configured by name alone.

1. Wait for the simulation to complete, if there are errors check in the `gem5_out` folder `run.log` file per benchmark.

2. Run the `plot.py` script to plot the outputs from the benchmarks.

    ```
    cd gem5/
    python3 configs/ee748/plot.py
    ```

### Assignment 2 model

Both SE scripts use a 2 GHz, two-wide O3 core with a 32-entry ROB and a
local/global `TournamentBP`. The three IntAlu-capable units approximate two
integer units plus a branch unit: x86 branches share the IntAlu op class, so
gem5 cannot enforce a dedicated branch unit from configuration alone. The
single FP unit also handles SIMD and other non-integer operations; one shared
load/store unit handles memory operations. The 3-cycle commit-to-fetch delay is
an approximation toward the specified 9-cycle branch penalty, not a fixed or
calibrated misprediction penalty; it affects other commit-to-fetch signals too.

The L1D stride prefetcher uses a 16-entry fully associative PC table, one
prefetch per prediction, and trains on accesses. This approximates 16 tracked
streams; it is not a dedicated stream-buffer model. L1I and L2 prefetchers are
disabled. L1I latency and MSHRs default to 4 cycles and 8, respectively.

```sh
build/X86/gem5.opt configs/ee748/se_run.py
```

### Benchmark Notes

From google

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
