# SPDX-License-Identifier: BSD-3-Clause
"""Shared Assignment 2 SE hardware configuration."""

from m5.objects import (
    FP_ALU,
    LRURP,
    BranchPredictor,
    FP_MultDiv,
    FUDesc,
    FUPool,
    IntALU,
    IntMultDiv,
    IQUnit,
    Matrix_Unit,
    OpDesc,
    PredALU,
    RdWrPort,
    ReturnAddrStack,
    SIMD_Unit,
    SimpleBTB,
    StridePrefetcher,
    System_Unit,
    TournamentBP,
)
from m5.params import NULL

from gem5.components.cachehierarchies.classic.private_l1_private_l2_cache_hierarchy import (
    PrivateL1PrivateL2CacheHierarchy,
)
from gem5.components.cachehierarchies.classic.private_l1_private_l2_private_l3_cache_hierarchy import (
    _get_replacement_policy,
)
from gem5.components.memory.simple import SingleChannelSimpleMemory


class Assignment2CacheHierarchy(PrivateL1PrivateL2CacheHierarchy):
    def __init__(self, args):
        super().__init__(
            l1i_size=args.l1i_size,
            l1d_size=args.l1d_size,
            l2_size=args.l2_size,
            l1i_assoc=args.l1i_assoc,
            l1d_assoc=args.l1d_assoc,
            l2_assoc=args.l2_assoc,
            l1i_tag_latency=args.l1i_tag_latency,
            l1i_data_latency=args.l1i_data_latency,
            l1i_response_latency=args.l1i_response_latency,
            l1d_tag_latency=args.l1d_tag_latency,
            l1d_data_latency=args.l1d_data_latency,
            l1d_response_latency=args.l1d_response_latency,
            l2_tag_latency=args.l2_tag_latency,
            l2_data_latency=args.l2_data_latency,
            l2_response_latency=args.l2_response_latency,
        )
        self._ee748_mshrs = (args.l1i_mshrs, args.l1d_mshrs, args.l2_mshrs)
        self._ee748_policies = tuple(
            _get_replacement_policy(name, level)
            for name, level in (
                (args.l1i_replacement_policy, "L1I"),
                (args.l1d_replacement_policy, "L1D"),
                (args.l2_replacement_policy, "L2"),
            )
        )

    def incorporate_cache(self, board):
        super().incorporate_cache(board)
        for i in range(board.get_processor().get_num_cores()):
            caches = tuple(
                getattr(self, f"{level}-cache-{i}")
                for level in ("l1i", "l1d", "l2")
            )
            for cache, mshrs, policy in zip(
                caches, self._ee748_mshrs, self._ee748_policies
            ):
                cache.mshrs = mshrs
                cache.replacement_policy = policy()
            caches[0].prefetcher = NULL
            caches[1].prefetcher = StridePrefetcher(
                table_entries="16",
                table_assoc=16,
                table_replacement_policy=LRURP(),
                use_requestor_id=False,
                prefetch_on_access=True,
                degree=1,
            )
            caches[2].prefetcher = NULL


def make_memory(args):
    return SingleChannelSimpleMemory(
        latency=args.mem_latency,
        latency_var="0ns",
        bandwidth=args.mem_bandwidth,
        size=args.mem_size,
    )


def configure_o3(core):
    core.fetchWidth = 2
    core.decodeWidth = 2
    core.renameWidth = 2
    core.dispatchWidth = 2
    core.issueWidth = 2
    core.wbWidth = 2
    core.commitWidth = 2
    core.numROBEntries = 32
    core.LQEntries = 16
    core.SQEntries = 16

    def operations(*unit_types):
        return [
            OpDesc(
                opClass=op.opClass,
                opLat=op.opLat,
                pipelined=op.pipelined,
            )
            for unit_type in unit_types
            for op in unit_type().opList
        ]

    int_ops = operations(IntALU, IntMultDiv)
    fp_ops = operations(
        FP_ALU, FP_MultDiv, SIMD_Unit, PredALU, Matrix_Unit, System_Unit
    )
    pool = FUPool(
        FUList=[
            FUDesc(count=2, opList=int_ops),
            IntALU(count=1),
            FUDesc(count=1, opList=fp_ops),
            RdWrPort(count=1),
        ]
    )
    core.instQueues = [IQUnit(numEntries=32, fuPool=pool)]
    core.branchPred = BranchPredictor(
        conditionalBranchPred=TournamentBP(),
        btb=SimpleBTB(numEntries=4096),
        ras=ReturnAddrStack(numEntries=32),
    )
    # Approximation: this delays all commit-to-fetch signals, not only
    # mispredictions. Actual recovery also depends on the pipeline state.
    core.commitToFetchDelay = 3
