// The cost of a production plan, computed from the quantities x alone.
//
// This mirrors `lot_sizing.multilevel.evaluate` line for line, so a plan costs the same in C++ and in Python
// (a golden-file test checks it to 1e-6). Stock and backlog follow from the balance equation; a setup is paid
// in every week with x > TOL.
#pragma once

#include <span>

#include "lsengine/instance.hpp"

namespace lse {

inline constexpr double TOL = 1e-6;

struct Costs {
    double setup = 0.0;
    double holding = 0.0;
    double backlog = 0.0;  // SKU units late x weeks x p_i
    double overtime = 0.0;
    double excess_hours = 0.0;  // load above regular hours + overtime limit (infeasible)
    double bulk_short = 0.0;    // sum over recipes of the largest shortage (kg packed before it was made)
    double end_backlog = 0.0;   // SKU units still late at the end of the horizon

    [[nodiscard]] double total() const { return setup + holding + backlog + overtime; }
    [[nodiscard]] bool feasible() const { return excess_hours <= TOL && bulk_short <= TOL && end_backlog <= TOL; }
};

// x is row-major [i * n_weeks + t]. Throws std::invalid_argument if its size is wrong.
Costs evaluate(const Instance& inst, std::span<const double> x);

}  // namespace lse
