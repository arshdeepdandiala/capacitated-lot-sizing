// A multi-level capacitated lot-sizing instance: the v2 making-and-packing plant over one planning window.
//
// Names follow the README formulation. Items are stored SKUs first, then recipes, exactly as the Python
// plant (`lot_sizing.bom.Plant`). The engine handles two levels: SKUs have external demand and draw from
// one or more recipes; recipes have no external demand and no components of their own.
#pragma once

#include <cstddef>
#include <filesystem>
#include <string>
#include <vector>

namespace lse {

// One BOM edge: `qty` units (kg) of a recipe per unit of the SKU that uses it.
struct Component {
    int item = 0;
    double qty = 0.0;
};

struct Instance {
    std::string name;
    int n_items = 0;      // |I|
    int n_weeks = 0;      // |T|
    int n_resources = 0;  // |R|

    // Per item i.
    std::vector<char> is_sku;
    std::vector<int> resource;                       // k(i)
    std::vector<int> lead_time;                      // lambda_i, weeks
    std::vector<double> process_time;                // a_i, hours per unit
    std::vector<double> setup_time;                  // b_i, hours
    std::vector<double> setup_cost;                  // f_i
    std::vector<double> holding_cost;                // h_i per unit-week
    std::vector<double> backlog_cost;                // p_i per unit-week late (SKUs)
    std::vector<double> initial_inventory;           // s_i0
    std::vector<std::vector<Component>> components;  // recipes a SKU draws from (rho_ij)
    std::vector<std::vector<Component>> users;       // SKUs that draw from a recipe (Gamma(i))

    // Per resource k.
    std::vector<double> capacity;       // C_k regular hours per week
    std::vector<double> max_overtime;   // O_bar_k hours per week
    std::vector<double> overtime_cost;  // c^O_k per hour

    // External demand d_it, row-major [i * n_weeks + t]; zero rows for recipes.
    std::vector<double> demand;

    [[nodiscard]] std::size_t cell(int i, int t) const {
        return static_cast<std::size_t>(i) * static_cast<std::size_t>(n_weeks) + static_cast<std::size_t>(t);
    }
    // Last week in which a setup of item i still delivers inside the horizon.
    [[nodiscard]] int last_useful_week(int i) const { return n_weeks - 1 - lead_time[static_cast<std::size_t>(i)]; }
};

// Reads the JSON written by `lot_sizing.cpp_bridge.write_instance` and checks it (throws std::runtime_error).
Instance load_instance(const std::filesystem::path& path);
Instance parse_instance(const std::string& json_text);

// Throws std::runtime_error if the instance breaks an assumption of the engine (sizes, two levels, signs).
void validate(const Instance& inst);

}  // namespace lse
