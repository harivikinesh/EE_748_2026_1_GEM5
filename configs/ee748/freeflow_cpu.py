# SPDX-License-Identifier: BSD-3-Clause
"""Turn the stdlib O3 core into a Freeflow core (A/B/C in-order queues).

Requires gem5 built with the modified src/cpu/o3 (o3_freeflow.zip).
Order matters: decode steers by index  iqs[0]=A-Q, iqs[1]=B-Q, iqs[2]=C-Q,
and the three IQUnits MUST share ONE FUPool so free FUs are arbitrated
among the heads of all queues.
"""

from m5.objects import (
    FP_ALU,
    FP_MultDiv,
    FUPool,
    IntALU,
    IntMultDiv,
    IQUnit,
    Matrix_Unit,
    PredALU,
    RdWrPort,
    SIMD_Unit,
    System_Unit,
)


class FreeflowPaperFUPool(FUPool):
    # Table I of the paper: 2 int, 1 fp, 1 branch (IntAlu in gem5), 1 ld/st
    FUList = [
        IntALU(count=2),
        IntMultDiv(count=1),
        FP_ALU(count=1),
        FP_MultDiv(count=1),
        SIMD_Unit(count=1),
        Matrix_Unit(),
        System_Unit(),
        PredALU(),
        RdWrPort(count=1),
    ]


def apply_freeflow(o3, queue_entries=21, paper_config=False):
    """Call on the O3 SimObject (after the script's own o3.* settings).

    Default: keeps your widths / ROB / predictor / FU counts and only
    replaces the single 64-entry IQ by three queues (3 x 21 = 63 entries),
    so the comparison with the baseline O3 is like for like.
    paper_config=True additionally uses the paper's 2-wide core,
    its FU mix and a 64-entry ROB (scoreboard).
    """
    if paper_config:
        pool = FreeflowPaperFUPool()
        o3.fetchWidth = o3.decodeWidth = o3.renameWidth = 2
        o3.dispatchWidth = o3.issueWidth = o3.wbWidth = 2
        o3.commitWidth = 2
        o3.numROBEntries = 64
    else:
        pool = o3.instQueues[0].fuPool  # reuse the script's default pool
    o3.instQueues = [
        IQUnit(numEntries=queue_entries, fuPool=pool),  # A-Q
        IQUnit(numEntries=queue_entries, fuPool=pool),  # B-Q
        IQUnit(numEntries=queue_entries, fuPool=pool),  # C-Q
    ]
    print(
        f"[FREEFLOW] 3 in-order queues x {queue_entries} entries, "
        f"paper_config={paper_config}"
    )
