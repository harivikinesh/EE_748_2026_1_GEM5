/**
 * Copyright (c) 2025 Daniel R. Carvalho
 * All rights reserved.
 *
 * Redistribution and use in source and binary forms, with or without
 * modification, are permitted provided that the following conditions are
 * met: redistributions of source code must retain the above copyright
 * notice, this list of conditions and the following disclaimer;
 * redistributions in binary form must reproduce the above copyright
 * notice, this list of conditions and the following disclaimer in the
 * documentation and/or other materials provided with the distribution;
 * neither the name of the copyright holders nor the names of its
 * contributors may be used to endorse or promote products derived from
 * this software without specific prior written permission.
 *
 * THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
 * "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
 * LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR
 * A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT
 * OWNER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
 * SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT
 * LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
 * DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY
 * THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
 * (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
 * OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
 */

#include <gtest/gtest.h>

#include <memory>
#include <vector>

#include "mem/cache/replacement_policies/lru_slow_rp.hh"
#include "params/LRUSLOWRP.hh"

class LRUSLOWTest : public ::testing::Test
{
  protected:
    static constexpr unsigned Ways = 4;
    std::shared_ptr<gem5::replacement_policy::LRUSLOW> rp;
    std::vector<gem5::ReplaceableEntry> entries;
    gem5::ReplacementCandidates firstSet;
    gem5::ReplacementCandidates secondSet;

    LRUSLOWTest() : entries(2 * Ways)
    {
        gem5::LRUSLOWRPParams params;
        params.eventq_index = 0;
        params.num_ways = Ways;
        rp = std::make_shared<gem5::replacement_policy::LRUSLOW>(params);

        for (unsigned i = 0; i < entries.size(); ++i) {
            entries[i].replacementData = rp->instantiateEntry();
            (i < Ways ? firstSet : secondSet).push_back(&entries[i]);
        }
    }

    void
    fillFirstSet()
    {
        for (auto *entry : firstSet) {
            rp->reset(entry->replacementData);
        }
    }
};

TEST_F(LRUSLOWTest, PrefersInvalidBeforeLeastRecent)
{
    fillFirstSet();
    ASSERT_EQ(rp->getVictim(firstSet), &entries[0]);

    rp->invalidate(entries[2].replacementData);
    ASSERT_EQ(rp->getVictim(firstSet), &entries[2]);
    rp->invalidate(entries[2].replacementData);
    ASSERT_EQ(rp->getVictim(firstSet), &entries[2]);
}

TEST_F(LRUSLOWTest, HitsPromoteOnlyOnePosition)
{
    fillFirstSet(); // MRU to LRU: 3, 2, 1, 0.
    rp->touch(entries[0].replacementData);
    ASSERT_EQ(rp->getVictim(firstSet), &entries[1]);

    // Restricting candidates exposes the ordering above the LRU position.
    gem5::ReplacementCandidates subset{&entries[0], &entries[2], &entries[3]};
    ASSERT_EQ(rp->getVictim(subset), &entries[0]);
    rp->touch(entries[0].replacementData);
    ASSERT_EQ(rp->getVictim(subset), &entries[2]);
    rp->touch(entries[0].replacementData);
    rp->touch(entries[0].replacementData); // Already MRU.
    ASSERT_EQ(rp->getVictim(subset), &entries[2]);
}

TEST_F(LRUSLOWTest, InvalidationAndInsertionPreserveOrdering)
{
    fillFirstSet(); // MRU to LRU: 3, 2, 1, 0.
    rp->invalidate(entries[1].replacementData);
    rp->reset(entries[1].replacementData); // 1, 3, 2, 0.
    ASSERT_EQ(rp->getVictim(firstSet), &entries[0]);

    rp->touch(entries[0].replacementData); // 1, 3, 0, 2.
    ASSERT_EQ(rp->getVictim(firstSet), &entries[2]);
}

TEST_F(LRUSLOWTest, ResetValidEntryMovesItToMru)
{
    fillFirstSet();                        // MRU to LRU: 3, 2, 1, 0.
    rp->reset(entries[1].replacementData); // 1, 3, 2, 0.
    rp->touch(entries[0].replacementData); // 1, 3, 0, 2.
    ASSERT_EQ(rp->getVictim(firstSet), &entries[2]);
}

TEST_F(LRUSLOWTest, SetsHaveIndependentRecencyState)
{
    fillFirstSet();
    for (auto *entry : secondSet) {
        rp->reset(entry->replacementData);
    }
    rp->touch(entries[0].replacementData);
    ASSERT_EQ(rp->getVictim(firstSet), &entries[1]);
    ASSERT_EQ(rp->getVictim(secondSet), &entries[4]);

    rp->invalidate(entries[4].replacementData);
    rp->reset(entries[4].replacementData);
    ASSERT_EQ(rp->getVictim(secondSet), &entries[5]);
    ASSERT_EQ(rp->getVictim(firstSet), &entries[1]);
}
