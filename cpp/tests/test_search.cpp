#include <gtest/gtest.h>

#include "lsengine/evaluate.hpp"
#include "lsengine/search.hpp"
#include "lsengine/state.hpp"
#include "tiny.hpp"

namespace {

lse::SearchOptions quick(std::uint64_t seed, long iterations) {
    lse::SearchOptions opt;
    opt.seconds = 30.0;  // the iteration cap ends the run, so results do not depend on machine speed
    opt.seed = seed;
    opt.max_iterations = iterations;
    return opt;
}

TEST(Search, TabuFindsAFeasiblePlanCheaperThanLotForLot) {
    const auto inst = lse::load_instance(LSE_INSTANCE_DIR "/w00.json");
    const auto start = lse::lot_for_lot(inst);
    const auto res = lse::tabu_search(inst, quick(1, 300));
    ASSERT_TRUE(res.feasible);
    const auto c = lse::evaluate(inst, res.production);
    EXPECT_TRUE(c.feasible());
    EXPECT_NEAR(c.total(), res.cost, 1e-6 * res.cost);
    EXPECT_LT(res.cost, 0.8 * start.cost);
}

TEST(Search, TabuIsReproducibleForASeed) {
    const auto inst = lse::load_instance(LSE_INSTANCE_DIR "/w10.json");
    const auto a = lse::tabu_search(inst, quick(5, 200));
    const auto b = lse::tabu_search(inst, quick(5, 200));
    EXPECT_EQ(a.setups, b.setups);
    EXPECT_DOUBLE_EQ(a.cost, b.cost);
}

TEST(Search, AnnealingFindsAFeasiblePlan) {
    const auto inst = lse::load_instance(LSE_INSTANCE_DIR "/w30.json");
    auto opt = quick(2, 200000);
    opt.seconds = 1.0;
    const auto res = lse::simulated_annealing(inst, opt);
    ASSERT_TRUE(res.feasible);
    EXPECT_TRUE(lse::evaluate(inst, res.production).feasible());
}

TEST(Search, TabuSolvesTheHandInstanceToTheBruteForceOptimum) {
    // 3 items x 5 weeks with the recipe's last week useless: 2^14 patterns, few enough to enumerate.
    const auto inst = lse::testing::making_and_packing(40, 30);
    double best = 1e300;
    const int cells = 5 + 5 + 4;
    for (int mask = 0; mask < (1 << cells); ++mask) {
        std::vector<char> y(15, 0);
        for (int b = 0; b < cells; ++b) y[static_cast<std::size_t>(b)] = static_cast<char>((mask >> b) & 1);
        // Decode through a fresh state: same decoder the search uses.
        lse::State s(inst);
        s.reset(y);
        if (s.feasible()) best = std::min(best, s.totals().cost);
    }
    const auto res = lse::tabu_search(inst, quick(3, 2000));
    ASSERT_TRUE(res.feasible);
    EXPECT_NEAR(res.cost, best, 1e-6);
}

}  // namespace
