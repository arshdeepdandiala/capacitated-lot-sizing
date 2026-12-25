#include "lsengine/evaluate.hpp"

#include <algorithm>
#include <stdexcept>
#include <vector>

namespace lse {

Costs evaluate(const Instance& inst, std::span<const double> x_in) {
    const auto n = static_cast<std::size_t>(inst.n_items);
    const auto T = static_cast<std::size_t>(inst.n_weeks);
    if (x_in.size() != n * T) throw std::invalid_argument("production plan has the wrong size");

    std::vector<double> x(x_in.begin(), x_in.end());
    for (double& v : x) v = v > TOL ? v : 0.0;

    // What packing draws from each recipe in the week the SKU is packed.
    std::vector<double> draw(n * T, 0.0);
    for (std::size_t j = 0; j < n; ++j) {
        for (const auto& c : inst.components[j]) {
            for (std::size_t t = 0; t < T; ++t) draw[inst.cell(c.item, 0) + t] += c.qty * x[j * T + t];
        }
    }

    Costs out;
    std::vector<double> load(static_cast<std::size_t>(inst.n_resources) * T, 0.0);
    for (std::size_t i = 0; i < n; ++i) {
        const auto lt = static_cast<std::size_t>(inst.lead_time[i]);
        double flow = 0.0;  // cumulative (arrivals - demand - draw)
        double worst_short = 0.0;
        for (std::size_t t = 0; t < T; ++t) {
            const double xi = x[i * T + t];
            const double arrive = t >= lt ? x[i * T + t - lt] : 0.0;
            flow += arrive - inst.demand[i * T + t] - draw[i * T + t];
            const double net = inst.initial_inventory[i] + flow;
            out.holding += inst.holding_cost[i] * std::max(net, 0.0);
            if (inst.is_sku[i]) {
                out.backlog += inst.backlog_cost[i] * std::max(-net, 0.0);
                if (t + 1 == T) out.end_backlog += std::max(-net, 0.0);
            } else {
                worst_short = std::max(worst_short, -net);
            }
            const bool setup = xi > TOL;
            if (setup) out.setup += inst.setup_cost[i];
            load[static_cast<std::size_t>(inst.resource[i]) * T + t] +=
                inst.process_time[i] * xi + (setup ? inst.setup_time[i] : 0.0);
        }
        out.bulk_short += worst_short;
    }
    for (std::size_t k = 0; k < static_cast<std::size_t>(inst.n_resources); ++k) {
        for (std::size_t t = 0; t < T; ++t) {
            const double over = std::max(load[k * T + t] - inst.capacity[k], 0.0);
            const double o = std::min(over, inst.max_overtime[k]);
            out.overtime += inst.overtime_cost[k] * o;
            out.excess_hours += over - o;
        }
    }
    return out;
}

}  // namespace lse
