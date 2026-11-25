# Example gem5 config fragment for the Freeflow core (NOT built by SConscript).
# Three IQUnits = A-Q, B-Q, C-Q.  They MUST share ONE FUPool object so that
# free FUs are arbitrated among the heads of all queues.
#   iqs[0] = A-Q (compute), iqs[1] = B-Q (mem + AGI), iqs[2] = C-Q (bypass)
# Paper: 2-wide, 3 x 21 entries, 2 int, 1 fp, 1 branch, 1 ld/st unit.
from m5.objects import *

def make_freeflow_cpu(cpu_cls=None, entries=21):
    cpu = (cpu_cls or BaseO3CPU)()
    pool = DefaultFUPool()                # one pool, shared by the 3 queues
    cpu.instQueues = [
        IQUnit(numEntries=entries, fuPool=pool),   # A-Q
        IQUnit(numEntries=entries, fuPool=pool),   # B-Q
        IQUnit(numEntries=entries, fuPool=pool),   # C-Q
    ]
    cpu.issueWidth = 2
    cpu.dispatchWidth = 2
    cpu.commitWidth = 2
    return cpu
