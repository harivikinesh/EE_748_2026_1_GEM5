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

#include "mem/cache/replacement_policies/lru1_slow_rp.hh"
#include "params/LRU1SLOWRP.hh"

class LRU1SLOWTest : public ::testing::Test
{
  protected:
    static constexpr unsigned Ways = 4;
    std::shared_ptr<gem5::replacement_policy::LRU1SLOW> rp;
    std::vector<gem5::ReplaceableEntry> entries;
    gem5::ReplacementCandidates firstSet;
    gem5::ReplacementCandidates secondSet;

    LRU1SLOWTest() : entries(2 * Ways)
    {
        gem5::LRU1SLOWRPParams params;
        params.eventq_index = 0;
        params.num_ways = Ways;
        rp = std::make_shared<gem5::replacement_policy::LRU1SLOW>(params);

        for (unsigned i = 0; i < entries.size(); ++i) {
            entries[i].replacementData = rp->instantiateEntry();
            (i < Ways ? firstSet : secondSet).push_back(&entries[i]);
        }
    }

    // Inserting 0..3 in order gives MRU to LRU: 1, 2, 3, 0 because each
    // insertion lands at LRU-1.
    void
    fillSet(const gem5::ReplacementCandidates &set)
    {
        for (auto *entry : set) {
            rp->reset(entry->replacementData);
        }
    }
};

TEST_F(LRU1SLOWTest, PrefersInvalidBeforeLeastRecent)
{
    // All invalid: the first candidate is chosen.
    ASSERT_EQ(rp->getVictim(firstSet), &entries[0]);

    fillSet(firstSet);
    rp->invalidate(entries[2].replacementData);
    ASSERT_EQ(rp->getVictim(firstSet), &entries[2]);
    rp->invalidate(entries[2].replacementData);
    ASSERT_EQ(rp->getVictim(firstSet), &entries[2]);
}

TEST_F(LRU1SLOWTest, InsertionLandsAtLruMinusOne)
{
    fillSet(firstSet); // 1, 2, 3, 0.
    ASSERT_EQ(rp->getVictim(firstSet), &entries[0]);

    rp->invalidate(entries[0].replacementData);
    rp->reset(entries[0].replacementData); // 1, 2, 0, 3.
    ASSERT_EQ(rp->getVictim(firstSet), &entries[3]);
}

TEST_F(LRU1SLOWTest, HitsPromoteOnlyOnePosition)
{
    fillSet(firstSet);                     // 1, 2, 3, 0.
    rp->touch(entries[0].replacementData); // 1, 2, 0, 3.
    ASSERT_EQ(rp->getVictim(firstSet), &entries[3]);

    rp->touch(entries[0].replacementData); // 1, 0, 2, 3.
    ASSERT_EQ(rp->getVictim(firstSet), &entries[3]);

    // Restricting candidates exposes the order above the LRU position.
    gem5::ReplacementCandidates subset{&entries[0], &entries[1], &entries[2]};
    ASSERT_EQ(rp->getVictim(subset), &entries[2]);
    rp->touch(entries[0].replacementData); // 0, 1, 2, 3.
    rp->touch(entries[0].replacementData); // Already MRU.
    ASSERT_EQ(rp->getVictim(subset), &entries[2]);
    ASSERT_EQ(rp->getVictim(firstSet), &entries[3]);
}

TEST_F(LRU1SLOWTest, InvalidationAndInsertionPreserveOrdering)
{
    fillSet(firstSet); // 1, 2, 3, 0.
    rp->invalidate(entries[1].replacementData);
    rp->reset(entries[1].replacementData); // 2, 3, 1, 0.
    ASSERT_EQ(rp->getVictim(firstSet), &entries[0]);

    rp->touch(entries[0].replacementData); // 2, 3, 0, 1.
    ASSERT_EQ(rp->getVictim(firstSet), &entries[1]);
}

TEST_F(LRU1SLOWTest, SetsHaveIndependentRecencyState)
{
    fillSet(firstSet);
    fillSet(secondSet);
    rp->touch(entries[0].replacementData); // First set: 1, 2, 0, 3.
    ASSERT_EQ(rp->getVictim(firstSet), &entries[3]);
    ASSERT_EQ(rp->getVictim(secondSet), &entries[4]);

    rp->invalidate(entries[4].replacementData);
    rp->reset(entries[4].replacementData); // Second set: 5, 6, 4, 7.
    ASSERT_EQ(rp->getVictim(secondSet), &entries[7]);
    ASSERT_EQ(rp->getVictim(firstSet), &entries[3]);
}
