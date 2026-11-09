/**
 * Copyright (c) 2018-2020 Inria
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

#include "mem/cache/replacement_policies/lru_slow_rp.hh"

#include <cassert>
#include <memory>

#include "base/logging.hh"
#include "params/LRUSLOWRP.hh"

namespace gem5
{

namespace replacement_policy
{

LRUSLOW::LRUSLOW(const Params &p) : Base(p), numWays(p.num_ways), nextWay(0)
{
    fatal_if(numWays == 0, "LRUSLOW requires at least one way");
}

void
LRUSLOW::invalidate(const std::shared_ptr<ReplacementData> &replacement_data)
{
    assert(replacement_data);

    const auto data =
        std::static_pointer_cast<LRUSLOWReplData>(replacement_data);
    auto &way = data->set->at(data->way);
    if (!way.valid) {
        return;
    }

    // Close the gap left by the invalidated way.
    for (auto &other : *data->set) {
        if (other.valid && other.recency > way.recency) {
            --other.recency;
        }
    }
    way.valid = false;
}

void
LRUSLOW::touch(const std::shared_ptr<ReplacementData> &replacement_data) const
{
    assert(replacement_data);

    const auto data =
        std::static_pointer_cast<LRUSLOWReplData>(replacement_data);
    auto &way = data->set->at(data->way);
    assert(way.valid);
    if (way.recency == 0) {
        return;
    }

    // Exchange ranks with the immediately more recent way.
    for (auto &other : *data->set) {
        if (other.valid && other.recency == way.recency - 1) {
            ++other.recency;
            --way.recency;
            return;
        }
    }
    panic("LRUSLOW recency ordering is inconsistent");
}

void
LRUSLOW::reset(const std::shared_ptr<ReplacementData> &replacement_data) const
{
    assert(replacement_data);
    const auto data =
        std::static_pointer_cast<LRUSLOWReplData>(replacement_data);
    auto &way = data->set->at(data->way);
    // A new way shifts all valid ways; a valid way shifts only newer ways.
    for (auto &other : *data->set) {
        if (other.valid && &other != &way &&
            (!way.valid || other.recency < way.recency)) {
            ++other.recency;
        }
    }
    way.recency = 0;
    way.valid = true;
}

ReplaceableEntry *
LRUSLOW::getVictim(const ReplacementCandidates &candidates) const
{
    assert(!candidates.empty());
    ReplaceableEntry *victim = candidates[0];
    auto victim_data =
        std::static_pointer_cast<LRUSLOWReplData>(victim->replacementData);
    for (const auto &candidate : candidates) {
        const auto data = std::static_pointer_cast<LRUSLOWReplData>(
            candidate->replacementData);
        const auto &way = data->set->at(data->way);
        if (!way.valid) {
            return candidate;
        }
        // prev recency > current recency
        if (way.recency > victim_data->set->at(victim_data->way).recency) {
            victim = candidate;
            victim_data = data;
        }
    }
    return victim;
}

std::shared_ptr<ReplacementData>
LRUSLOW::instantiateEntry()
{
    // BaseSetAssoc creates all ways of each set consecutively.
    if (nextWay == 0) {
        currentSet = std::make_shared<SetState>(numWays);
    }
    auto data = std::make_shared<LRUSLOWReplData>(currentSet, nextWay);
    nextWay = (nextWay + 1) % numWays;
    return data;
}

} // namespace replacement_policy
} // namespace gem5
