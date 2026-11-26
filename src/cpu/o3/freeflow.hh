/*
 * Freeflow Core (ICCD'19) support structures for the gem5 O3 CPU.
 *
 *  - PCTagCache : LRU managed, set-associative PC tag array (IST and FIST)
 *  - RDT        : Register Dependency Table, physical reg -> last producer PC
 *  - FreeflowTables : bundle of IST + FIST + RDT + latency counters/thresholds
 *
 * Header only on purpose (no SConscript change needed).
 * See modified.txt for the full change log.
 */

#ifndef __CPU_O3_FREEFLOW_HH__
#define __CPU_O3_FREEFLOW_HH__

#include <cassert>
#include <cstdint>
#include <vector>

#include "arch/generic/pcstate.hh"
#include "base/types.hh"
#include "cpu/inst_seq.hh"

namespace gem5
{

namespace o3
{

/** Which of the three in-order queues an instruction is steered to. */
enum FFQueueId : uint8_t
{
    FF_AQ = 0,      // compute queue (default)
    FF_BQ = 1,      // memory + address generating instructions (IST hit)
    FF_CQ = 2,      // high latency / bypassed instructions (FIST hit)
    FF_NumQueues = 3
};

/** LRU managed set associative tag array indexed by PC. */
class PCTagCache
{
  public:
    PCTagCache(unsigned num_entries = 128, unsigned assoc = 2)
        : assoc(assoc), numSets(num_entries / assoc),
          ways(num_entries), clock(0)
    {
        assert(assoc > 0 && numSets > 0);
    }

    /** Lookup. On a hit the LRU state is refreshed. */
    bool
    lookup(Addr pc)
    {
        Way *w = find(pc);
        if (!w)
            return false;
        w->lru = ++clock;
        return true;
    }

    /** Lookup that does not disturb LRU state. */
    bool contains(Addr pc) { return find(pc) != nullptr; }

    void
    insert(Addr pc)
    {
        if (Way *w = find(pc)) {
            w->lru = ++clock;
            return;
        }
        Way *base = &ways[setOf(pc) * assoc];
        Way *victim = &base[0];
        for (unsigned i = 0; i < assoc; ++i) {
            if (!base[i].valid) {
                victim = &base[i];
                break;
            }
            if (base[i].lru < victim->lru)
                victim = &base[i];
        }
        victim->valid = true;
        victim->tag = pc;
        victim->lru = ++clock;
    }

    void
    invalidate(Addr pc)
    {
        if (Way *w = find(pc))
            w->valid = false;
    }

    void
    clear()
    {
        for (auto &w : ways)
            w.valid = false;
    }

  private:
    struct Way
    {
        bool valid = false;
        Addr tag = 0;
        uint64_t lru = 0;
    };

    unsigned setOf(Addr pc) const { return (pc >> 2) % numSets; }

    Way *
    find(Addr pc)
    {
        Way *base = &ways[setOf(pc) * assoc];
        for (unsigned i = 0; i < assoc; ++i) {
            if (base[i].valid && base[i].tag == pc)
                return &base[i];
        }
        return nullptr;
    }

    unsigned assoc;
    unsigned numSets;
    std::vector<Way> ways;
    uint64_t clock;
};

/**
 * IST/FIST/RDT key. x86 micro-ops of one macro-op share instAddr(), so the
 * micro-op index is folded in to keep their steering independent.
 */
inline Addr
ffKey(const PCStateBase &pc)
{
    return (pc.instAddr() << 4) | (pc.microPC() & 0xf);
}

/** Register Dependency Table: last writer PC of every physical register. */
class RDT
{
  public:
    void
    setProducer(unsigned phys_idx, Addr pc)
    {
        if (phys_idx >= table.size())
            table.resize(phys_idx + 1);
        table[phys_idx].valid = true;
        table[phys_idx].pc = pc;
    }

    bool
    getProducer(unsigned phys_idx, Addr &pc) const
    {
        if (phys_idx >= table.size() || !table[phys_idx].valid)
            return false;
        pc = table[phys_idx].pc;
        return true;
    }

    void clear() { table.clear(); }

  private:
    struct Entry
    {
        bool valid = false;
        Addr pc = 0;
    };
    std::vector<Entry> table;
};

/** Everything Freeflow adds in front-end / issue, owned by the CPU. */
struct FreeflowTables
{
    /** Master switch. false => all instructions go to A-Q only. */
    bool enable = true;

    /** Paper values: IST 128-entry 2-way (LSC), FIST 128-entry 2-way,
     *  3-bit set/reset counters, threshold six. */
    PCTagCache ist{128, 2};
    PCTagCache fist{128, 2};
    RDT rdt;

    unsigned latencyThreshold = 6;
    unsigned counterMax = 7;    // 3-bit saturating counter

    /** Set counter (head of A-Q) and reset counter (head of C-Q). */
    unsigned setCounter = 0;
    unsigned resetCounter = 0;
    InstSeqNum setCounterSeq = 0;
    InstSeqNum resetCounterSeq = 0;
};

} // namespace o3
} // namespace gem5

#endif // __CPU_O3_FREEFLOW_HH__
