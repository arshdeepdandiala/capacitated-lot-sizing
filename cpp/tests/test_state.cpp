// Delta evaluation must agree with a full re-cost after every move.
#include <gtest/gtest.h>

#include <random>
#include <vector>

#include "lsengine/evaluate.hpp"
#include "lsengine/state.hpp"
#include "tiny.hpp"

namespace {

using lse::Move;
using lse::MoveKind;
using lse::State;

Move random_move(const State& s, std::mt19937_64& rng) {
    const auto& inst = s.instance();
    for (;;) {
        const int i = std::uniform_int_distribution<int>(0, inst.n_items - 1)(rng);
        const int t = std::uniform_int_distribution<int>(0, inst.last_useful_week(i))(rng);
        if (rng() % 2 == 0) return {MoveKind::Flip, i, t, t};
        const Move shift{MoveKind::Shift, i, t, rng() % 2 == 0 ? t - 1 : t + 1};
        if (s.valid(shift)) return shift;
    }
}

void expect_close(double a, double b, double scale) {
    EXPECT_NEAR(a, b, 1e-7 * std::max(1.0, scale));
}

// Applies `n` random moves; after each, the delta-updated totals must equal a fresh decode of the same pattern,
// and the predicted change must equal the realised one.
void check_random_walk(const lse::Instance& inst, int n, std::uint64_t seed, bool allow_backlog = false) {
    std::mt19937_64 rng(seed);
    State s(inst, allow_backlog);
    State fresh(inst, allow_backlog);
    for (int k = 0; k < n; ++k) {
        const Move m = random_move(s, rng);
        const auto before = s.totals();
        const auto predicted = s.evaluate(m);
        s.apply(m);
        const auto after = s.totals();
        fresh.reset(s.setups());
        const auto truth = fresh.totals();
        expect_close(after.cost, truth.cost, truth.cost);
        expect_close(after.excess_hours, truth.excess_hours, truth.excess_hours);
        expect_close(after.shortage, truth.shortage, truth.shortage);
        expect_close(before.cost + predicted.cost, truth.cost, truth.cost);
        const auto px = s.production();
        const auto fx = fresh.production();
        for (std::size_t c = 0; c < px.size(); ++c) ASSERT_NEAR(px[c], fx[c], 1e-6 * std::max(1.0, fx[c]));
    }
}

TEST(State, DeltaMatchesFullDecodeOnHandInstance) {
    check_random_walk(lse::testing::making_and_packing(40, 30), 2000, 7);
}

TEST(State, DeltaMatchesFullDecodeOnRealWindow) {
    const auto inst = lse::load_instance(LSE_INSTANCE_DIR "/w20.json");
    check_random_walk(inst, 3000, 11);
}

TEST(State, DeltaMatchesFullDecodeWithBacklogAllowed) {
    check_random_walk(lse::testing::making_and_packing(40, 30), 1000, 5, /*allow_backlog=*/true);
}

TEST(State, TotalsEqualTheIndependentEvaluator) {
    const auto inst = lse::load_instance(LSE_INSTANCE_DIR "/w00.json");
    std::mt19937_64 rng(3);
    State s(inst);
    for (int k = 0; k < 500; ++k) s.apply(random_move(s, rng));
    const auto c = lse::evaluate(inst, s.production());
    const auto t = s.totals();
    expect_close(t.cost, c.total(), c.total());
    expect_close(t.excess_hours, c.excess_hours, c.excess_hours);
    EXPECT_EQ(t.shortage <= 1e-6, c.bulk_short <= 1e-6 && c.backlog <= 1e-9);
}

TEST(State, EvaluateDoesNotChangeTheSolution) {
    const auto inst = lse::testing::making_and_packing();
    State s(inst);
    const auto before = s.totals();
    const std::vector<char> y(s.setups().begin(), s.setups().end());
    s.evaluate({MoveKind::Flip, 2, 1, 1});
    s.evaluate({MoveKind::Flip, 0, 3, 3});
    EXPECT_EQ(s.totals().cost, before.cost);
    EXPECT_EQ(std::vector<char>(s.setups().begin(), s.setups().end()), y);
}

TEST(State, ValidRejectsBadShifts) {
    const auto inst = lse::testing::making_and_packing();
    State s(inst);                                      // starts with every useful setup on
    EXPECT_FALSE(s.valid({MoveKind::Shift, 0, 1, 2}));  // week 2 already has a setup
    EXPECT_FALSE(s.valid({MoveKind::Flip, 2, 4, 4}));   // recipe setup in the last week cannot deliver
    s.apply({MoveKind::Flip, 0, 2, 2});
    EXPECT_TRUE(s.valid({MoveKind::Shift, 0, 1, 2}));
    EXPECT_FALSE(s.valid({MoveKind::Shift, 0, 1, 3}));  // not adjacent
}

}  // namespace
