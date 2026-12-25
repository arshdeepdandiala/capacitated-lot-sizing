// Small hand-made instances for the tests.
#pragma once

#include <vector>

#include "lsengine/instance.hpp"

namespace lse::testing {

// One SKU on resource 0 with unit processing time (hours = units) and generous capacity.
inline Instance one_sku(std::vector<double> demand, double start = 0.0) {
    Instance inst;
    inst.name = "one_sku";
    inst.n_items = 1;
    inst.n_weeks = static_cast<int>(demand.size());
    inst.n_resources = 1;
    inst.is_sku = {1};
    inst.resource = {0};
    inst.lead_time = {0};
    inst.process_time = {1.0};
    inst.setup_time = {0.0};
    inst.setup_cost = {100.0};
    inst.holding_cost = {1.0};
    inst.backlog_cost = {5.0};
    inst.initial_inventory = {start};
    inst.components = {{}};
    inst.users = {{}};
    inst.capacity = {1000.0};
    inst.max_overtime = {0.0};
    inst.overtime_cost = {2.0};
    inst.demand = std::move(demand);
    validate(inst);
    return inst;
}

// Two SKUs packed on line 0 from one recipe made in tank 1, one week earlier (lead time 1).
// SKU 0 uses 2 kg per unit, SKU 1 uses 1 kg per unit.
inline Instance making_and_packing(double line_hours = 100.0, double tank_hours = 100.0) {
    Instance inst;
    inst.name = "making_and_packing";
    inst.n_items = 3;
    inst.n_weeks = 5;
    inst.n_resources = 2;
    inst.is_sku = {1, 1, 0};
    inst.resource = {0, 0, 1};
    inst.lead_time = {0, 0, 1};
    inst.process_time = {0.5, 0.5, 0.25};
    inst.setup_time = {2.0, 3.0, 4.0};
    inst.setup_cost = {50.0, 60.0, 200.0};
    inst.holding_cost = {1.0, 1.0, 0.3};
    inst.backlog_cost = {10.0, 10.0, 0.0};
    inst.initial_inventory = {10.0, 0.0, 60.0};
    inst.components = {{{2, 2.0}}, {{2, 1.0}}, {}};
    inst.users = {{}, {}, {{0, 2.0}, {1, 1.0}}};
    inst.capacity = {line_hours, tank_hours};
    inst.max_overtime = {10.0, 10.0};
    inst.overtime_cost = {20.0, 30.0};
    inst.demand = {20, 30, 25, 40, 10,  //
                   15, 15, 20, 10, 30,  //
                   0,  0,  0,  0,  0};
    validate(inst);
    return inst;
}

}  // namespace lse::testing
