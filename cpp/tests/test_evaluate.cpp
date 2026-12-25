// The C++ evaluator must cost a plan exactly like Python's `multilevel.evaluate`.
// tests/data/golden.json is written by tests/make_golden.py from the Python package.
#include <gtest/gtest.h>

#include <fstream>
#include <nlohmann/json.hpp>
#include <sstream>
#include <vector>

#include "lsengine/evaluate.hpp"
#include "lsengine/instance.hpp"
#include "tiny.hpp"

namespace {

TEST(Evaluate, MatchesPythonOnGoldenPlans) {
    std::ifstream in(LSE_TEST_DATA_DIR "/golden.json");
    ASSERT_TRUE(in) << "missing golden.json";
    std::stringstream buffer;
    buffer << in.rdbuf();
    const auto golden = nlohmann::json::parse(buffer.str());
    int checked = 0;
    for (const auto& window : golden) {
        const auto inst =
            lse::load_instance(std::string(LSE_INSTANCE_DIR "/") + window.at("instance").get<std::string>());
        for (const auto& plan : window.at("plans")) {
            std::vector<double> x;
            for (const auto& row : plan.at("x")) {
                for (double v : row) x.push_back(v);
            }
            const auto c = lse::evaluate(inst, x);
            const double scale = std::max(1.0, plan.at("total").get<double>());
            EXPECT_NEAR(c.total(), plan.at("total").get<double>(), 1e-9 * scale) << plan.at("label");
            EXPECT_NEAR(c.setup, plan.at("setup").get<double>(), 1e-6);
            EXPECT_NEAR(c.holding, plan.at("holding").get<double>(), 1e-9 * scale);
            EXPECT_NEAR(c.backlog, plan.at("backlog").get<double>(), 1e-9 * scale);
            EXPECT_NEAR(c.overtime, plan.at("overtime").get<double>(), 1e-9 * scale);
            EXPECT_NEAR(c.excess_hours, plan.at("excess_hours").get<double>(), 1e-6);
            EXPECT_NEAR(c.bulk_short, plan.at("bulk_short").get<double>(), 1e-6);
            EXPECT_EQ(c.feasible(), plan.at("feasible").get<bool>()) << plan.at("label");
            ++checked;
        }
    }
    EXPECT_GE(checked, 10);
}

TEST(Evaluate, HandCase) {
    const auto inst = lse::testing::one_sku({10, 20, 30, 40});
    // Lots of 30 and 70: stock 20, 0, 40, 0 -> holding 60; two setups -> 200.
    const auto c = lse::evaluate(inst, std::vector<double>{30, 0, 70, 0});
    EXPECT_DOUBLE_EQ(c.setup, 200.0);
    EXPECT_DOUBLE_EQ(c.holding, 60.0);
    EXPECT_DOUBLE_EQ(c.backlog, 0.0);
    EXPECT_TRUE(c.feasible());
}

TEST(Evaluate, PackingBeforeTheBulkExistsIsInfeasible) {
    const auto inst = lse::testing::making_and_packing();
    std::vector<double> x(15, 0.0);
    x[0] = 40;  // packs 80 kg in week 0, but only 60 kg are on hand and nothing was made before
    const auto c = lse::evaluate(inst, x);
    EXPECT_NEAR(c.bulk_short, 20.0, 1e-12);
    EXPECT_FALSE(c.feasible());
}

TEST(Evaluate, RejectsWrongSize) {
    const auto inst = lse::testing::one_sku({1, 2});
    EXPECT_THROW(lse::evaluate(inst, std::vector<double>{1.0}), std::invalid_argument);
}

}  // namespace
