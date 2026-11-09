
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

1. Wait for the simulation to complete, if there are errors check in the `gem5_out` folder `run.log` file per benchmark.

2. Run the `plot.py` script to plot the outputs from the benchmarks.

    ```
    cd gem5/
    python3 configs/ee748/plot.py
    ```
