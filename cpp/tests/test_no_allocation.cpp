// Pricing and applying moves must not touch the heap: the search loop runs them millions of times.
// This binary replaces the global allocation functions with counting versions.
#include <gtest/gtest.h>

#include <atomic>
#include <cstdlib>
#include <new>
#include <random>

#include "lsengine/state.hpp"

namespace {
std::atomic<long> g_allocations{0};
}

namespace {
void* counted_alloc(std::size_t size) {
    g_allocations.fetch_add(1, std::memory_order_relaxed);
    if (void* p = std::malloc(size == 0 ? 1 : size)) return p;
    throw std::bad_alloc();
}
}  // namespace

// Replace every plain form, so new/delete pairs stay matched (AddressSanitizer checks that).
void* operator new(std::size_t size) {
    return counted_alloc(size);
}
void* operator new[](std::size_t size) {
    return counted_alloc(size);
}
void* operator new(std::size_t size, const std::nothrow_t&) noexcept {
    g_allocations.fetch_add(1, std::memory_order_relaxed);
    return std::malloc(size == 0 ? 1 : size);
}
void* operator new[](std::size_t size, const std::nothrow_t& tag) noexcept {
    return operator new(size, tag);
}
void operator delete(void* p) noexcept {
    std::free(p);
}
void operator delete(void* p, const std::nothrow_t&) noexcept {
    std::free(p);
}
void operator delete[](void* p, const std::nothrow_t&) noexcept {
    std::free(p);
}
void operator delete(void* p, std::size_t) noexcept {
    std::free(p);
}
void operator delete[](void* p) noexcept {
    std::free(p);
}
void operator delete[](void* p, std::size_t) noexcept {
    std::free(p);
}

namespace {

TEST(NoAllocation, EvaluateAndApplyAreAllocationFree) {
    const auto inst = lse::load_instance(LSE_INSTANCE_DIR "/w00.json");
    lse::State s(inst);
    std::mt19937_64 rng(1);
    std::vector<lse::Move> moves;
    for (int k = 0; k < 2000; ++k) {
        const int i = std::uniform_int_distribution<int>(0, inst.n_items - 1)(rng);
        const int t = std::uniform_int_distribution<int>(0, inst.last_useful_week(i))(rng);
        moves.push_back({lse::MoveKind::Flip, i, t, t});
    }
    const long before = g_allocations.load();
    double sink = 0.0;
    for (const auto& m : moves) sink += s.evaluate(m).cost;
    for (std::size_t k = 0; k < moves.size(); k += 3) s.apply(moves[k]);
    const long after = g_allocations.load();
    EXPECT_EQ(after - before, 0);
    EXPECT_TRUE(sink == sink);  // keep the loop from being optimised away
}

}  // namespace
