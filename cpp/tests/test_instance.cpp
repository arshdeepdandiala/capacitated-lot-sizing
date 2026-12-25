#include <gtest/gtest.h>

#include <stdexcept>

#include "lsengine/instance.hpp"
#include "tiny.hpp"

namespace {

TEST(Instance, LoadsTheCommittedWindows) {
    const auto inst = lse::load_instance(LSE_INSTANCE_DIR "/w00.json");
    EXPECT_EQ(inst.n_items, 38);
    EXPECT_EQ(inst.n_weeks, 12);
    EXPECT_EQ(inst.n_resources, 4);
    int skus = 0;
    for (int i = 0; i < inst.n_items; ++i) {
        const auto u = static_cast<std::size_t>(i);
        if (inst.is_sku[u]) {
            ++skus;
            EXPECT_EQ(inst.components[u].size(), 1u);
        } else {
            EXPECT_FALSE(inst.users[u].empty());
            EXPECT_EQ(inst.lead_time[u], 1);
        }
    }
    EXPECT_EQ(skus, 30);
}

TEST(Instance, RejectsRecipesBeforeSkus) {
    auto inst = lse::testing::making_and_packing();
    std::swap(inst.is_sku[0], inst.is_sku[2]);
    EXPECT_THROW(lse::validate(inst), std::runtime_error);
}

TEST(Instance, RejectsBadJson) {
    EXPECT_THROW(lse::parse_instance(R"({"weeks": 2, "items": ["A"]})"), std::exception);
}

TEST(Instance, RejectsWrongLengths) {
    const char* text = R"({"weeks": 2, "items": ["A"], "resources": ["L"], "is_sku": [true], "resource": [0],
        "lead_time": [0], "process_time": [1], "setup_time": [0], "setup_cost": [1], "holding_cost": [1],
        "backlog_cost": [1], "initial_inventory": [0], "capacity": [10], "max_overtime": [0],
        "overtime_cost": [1], "bom": [], "demand": [[1, 2, 3]]})";
    EXPECT_THROW(lse::parse_instance(text), std::runtime_error);
}

}  // namespace
