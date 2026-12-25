// Hand-solved cases for the zero-inventory decoder and the item cost.
#include <gtest/gtest.h>

#include <vector>

#include "lsengine/state.hpp"
#include "tiny.hpp"

namespace {

using lse::State;

std::vector<double> decode(const lse::Instance& inst, int i, std::vector<char> y, const std::vector<double>& req) {
    std::vector<double> x(req.size());
    State::decode_item(inst, i, y.data(), req.data(), x.data());
    return x;
}

TEST(Decoder, EachLotCoversDemandUntilTheNextSetup) {
    const auto inst = lse::testing::one_sku({10, 20, 30, 40});
    EXPECT_EQ(decode(inst, 0, {1, 0, 1, 0}, inst.demand), (std::vector<double>{30, 0, 70, 0}));
    EXPECT_EQ(decode(inst, 0, {1, 1, 1, 1}, inst.demand), (std::vector<double>{10, 20, 30, 40}));
}

TEST(Decoder, StartingStockIsUsedFirst) {
    const auto inst = lse::testing::one_sku({10, 20, 30, 40}, 15.0);
    EXPECT_EQ(decode(inst, 0, {1, 0, 1, 0}, inst.demand), (std::vector<double>{15, 0, 70, 0}));
    // Stock covers the first week, so a setup there makes nothing and costs nothing.
    const auto low = lse::testing::one_sku({10, 20, 30, 40}, 30.0);
    EXPECT_EQ(decode(low, 0, {1, 0, 1, 0}, low.demand), (std::vector<double>{0, 0, 70, 0}));
}

TEST(Decoder, LateSetupBacklogsEarlierDemand) {
    const auto inst = lse::testing::one_sku({10, 20, 30, 40});
    const auto x = decode(inst, 0, {0, 0, 1, 0}, inst.demand);
    EXPECT_EQ(x, (std::vector<double>{0, 0, 100, 0}));
    // Net stock -10, -30, +40, 0: 40 unit-weeks late at $5, 40 unit-weeks held at $1, one setup at $100.
    const auto s = State::score_item(inst, 0, x.data(), inst.demand.data());
    EXPECT_DOUBLE_EQ(s.cost, 100.0 + 40.0 + 5.0 * 40.0);
    EXPECT_DOUBLE_EQ(s.shortage, 40.0);  // every order on time: 40 unit-weeks late is the violation
    const auto relaxed = State::score_item(inst, 0, x.data(), inst.demand.data(), /*allow_backlog=*/true);
    EXPECT_DOUBLE_EQ(relaxed.cost, s.cost);
    EXPECT_DOUBLE_EQ(relaxed.shortage, 0.0);  // backlog allowed: nothing late at the end
}

TEST(Decoder, LeadTimeShiftsWhatALotCovers) {
    const auto inst = lse::testing::making_and_packing();
    const int recipe = 2;  // lead time 1, 60 kg on hand, last useful setup in week 3
    const std::vector<double> req{20, 40, 30, 50, 10};
    // Setup in week 0 arrives in week 1 and covers weeks 1-2 (the next lot arrives in week 3).
    // Stock 60 covers weeks 0-1 (20 + 40), so lot 0 = (20 + 40 + 30) - 60 = 30 and lot 2 = 150 - 60 - 30 = 60.
    EXPECT_EQ(decode(inst, recipe, {1, 0, 1, 0, 0}, req), (std::vector<double>{30, 0, 60, 0, 0}));
    // A setup in the last week would arrive after the horizon; the decoder ignores it.
    EXPECT_EQ(decode(inst, recipe, {0, 0, 0, 0, 1}, req), (std::vector<double>{0, 0, 0, 0, 0}));
}

TEST(Decoder, RecipeShortageIsCountedInKgWeeks) {
    const auto inst = lse::testing::making_and_packing();
    const std::vector<double> req{20, 40, 30, 50, 10};
    const auto x = decode(inst, 2, {0, 0, 1, 0, 0}, req);  // first lot arrives in week 3
    // One lot of 150 - 60 = 90 kg arrives in week 3. Net bulk: 40, 0, -30, 10, 0, so 30 kg-weeks short.
    EXPECT_EQ(x, (std::vector<double>{0, 0, 90, 0, 0}));
    const auto s = State::score_item(inst, 2, x.data(), req.data());
    EXPECT_DOUBLE_EQ(s.shortage, 30.0);
}

}  // namespace
