// The search state: a setup pattern y, the plan the decoder makes from it, and cached costs that let a move be
// priced in O(T) instead of re-costing the whole plan.
//
// Decoder (zero-inventory ordering). Items are decoded SKUs first, then recipes, because a recipe's requirement
// is what its SKUs pack. A setup of item i in week t makes everything required from its arrival week t + lambda_i
// up to the arrival week of the item's next setup, net of starting stock and earlier lots. Requirements that no
// earlier setup covers become backlog (SKUs) or bulk shortage (recipes).
//
// Moves. Flip(i, t) adds or removes a setup; Shift(i, t, to) moves one to an adjacent week. Either changes the lots
// of one item only. If that item is a SKU, its recipes' requirements change too, so their lots are re-decoded.
// Nothing else changes, so a move touches at most 1 + |components| items and as many resources.
//
// The search objective is cost + w_hours * excess_hours + w_short * shortage, where `shortage` is recipe shortage
// in kg-weeks plus late SKU units: unit-weeks late in every week by default (all orders on time, as in the v2
// static study), or only units still late at the horizon end if backlog is allowed. It is zero exactly when the
// plan is feasible.
#pragma once

#include <array>
#include <cstdint>
#include <span>
#include <vector>

#include "lsengine/instance.hpp"

namespace lse {

enum class MoveKind : std::uint8_t { Flip, Shift };

struct Move {
    MoveKind kind = MoveKind::Flip;
    int item = 0;
    int week = 0;  // the cell flipped, or the setup moved
    int to = 0;    // Shift only: the week it moves to
};

// Changes caused by a move (or totals of a plan): true cost and the two infeasibility measures.
struct Score {
    double cost = 0.0;
    double excess_hours = 0.0;
    double shortage = 0.0;

    [[nodiscard]] double penalized(double w_hours, double w_short) const {
        return cost + w_hours * excess_hours + w_short * shortage;
    }
};

class State {
public:
    // The engine supports SKUs that draw from up to this many recipes (the v2 plant uses one).
    static constexpr int kMaxComponents = 4;

    explicit State(const Instance& inst, bool allow_backlog = false);

    // Full decode of a setup pattern (row-major, 1 = setup). Recomputes every cache.
    void reset(std::span<const char> setups);

    // Price a move without changing the solution. Uses preallocated scratch buffers: no heap allocation.
    Score evaluate(const Move& m);
    // Apply a move. Its cached costs come from the same code path as `evaluate`.
    void apply(const Move& m);

    [[nodiscard]] Score totals() const { return totals_; }
    [[nodiscard]] bool feasible(double eps = 1e-6) const {
        return totals_.excess_hours <= eps && totals_.shortage <= eps;
    }
    [[nodiscard]] bool setup(int i, int t) const { return y_[inst_->cell(i, t)] != 0; }
    [[nodiscard]] std::span<const char> setups() const { return y_; }
    [[nodiscard]] std::span<const double> production() const { return x_; }
    [[nodiscard]] const Instance& instance() const { return *inst_; }

    // Is the move well formed for the current pattern (cell in range, shift onto an empty week)?
    [[nodiscard]] bool valid(const Move& m) const;

    // Building blocks, public so tests can check them on hand cases.
    struct ItemScore {
        double cost = 0.0;      // setup + holding + backlog
        double shortage = 0.0;  // recipe kg-weeks short; SKU unit-weeks late (or units late at the end)
    };
    static void decode_item(const Instance& inst, int i, const char* y, const double* req, double* x);
    static ItemScore score_item(const Instance& inst, int i, const double* x, const double* req,
                                bool allow_backlog = false);
    static Score score_resource(const Instance& inst, int k, const double* load);

private:
    // Fills the scratch buffers for move m and returns its score change.
    Score price(const Move& m);
    // Index of resource k among the move's touched resources; copies its load row into scratch on first touch.
    int touch(int k);
    [[nodiscard]] std::size_t row(int i) const { return inst_->cell(i, 0); }

    const Instance* inst_;
    bool allow_backlog_;
    int T_;
    std::vector<char> y_;       // setup pattern
    std::vector<double> x_;     // decoded production
    std::vector<double> req_;   // requirement: demand for SKUs, packing draw for recipes
    std::vector<double> load_;  // hours per resource and week
    std::vector<ItemScore> item_score_;
    std::vector<Score> res_score_;
    Score totals_;

    // Scratch for one move: the moved item, its recipes and their resources.
    std::vector<char> s_y_;       // new setup row of the moved item
    std::vector<double> s_x_;     // new rows: [0] moved item, [1 + c] component c
    std::vector<double> s_req_;   // new requirement rows of the components
    std::vector<double> s_load_;  // new load rows of touched resources
    std::array<ItemScore, 1 + kMaxComponents> s_item_{};
    std::array<int, 1 + kMaxComponents> s_res_{};  // touched resources
    std::array<Score, 1 + kMaxComponents> s_res_score_{};
    int s_n_res_ = 0;
    int s_n_comp_ = 0;
};

}  // namespace lse
