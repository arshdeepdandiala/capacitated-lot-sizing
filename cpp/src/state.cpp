#include "lsengine/state.hpp"

#include <algorithm>
#include <stdexcept>

#include "lsengine/evaluate.hpp"

namespace lse {

namespace {

std::size_t sz(int v) {
    return static_cast<std::size_t>(v);
}

double setup_hours(const Instance& inst, int i, double x) {
    return x > TOL ? inst.setup_time[sz(i)] : 0.0;
}

}  // namespace

State::State(const Instance& inst, bool allow_backlog)
    : inst_(&inst),
      allow_backlog_(allow_backlog),
      T_(inst.n_weeks),
      y_(sz(inst.n_items) * sz(inst.n_weeks), 0),
      x_(y_.size(), 0.0),
      req_(y_.size(), 0.0),
      load_(sz(inst.n_resources) * sz(inst.n_weeks), 0.0),
      item_score_(sz(inst.n_items)),
      res_score_(sz(inst.n_resources)),
      s_y_(sz(T_), 0),
      s_x_(sz(1 + kMaxComponents) * sz(T_), 0.0),
      s_req_(sz(kMaxComponents) * sz(T_), 0.0),
      s_load_(sz(1 + kMaxComponents) * sz(T_), 0.0) {
    for (const auto& comps : inst.components) {
        if (comps.size() > sz(kMaxComponents))
            throw std::runtime_error("a SKU uses more recipes than the engine supports");
    }
    std::vector<char> all(y_.size(), 0);
    for (int i = 0; i < inst.n_items; ++i) {
        for (int t = 0; t <= inst.last_useful_week(i); ++t) all[inst.cell(i, t)] = 1;
    }
    reset(all);
}

void State::decode_item(const Instance& inst, int i, const char* y, const double* req, double* x) {
    const int T = inst.n_weeks;
    const int lead = inst.lead_time[sz(i)];
    const int last = T - 1 - lead;
    std::fill(x, x + T, 0.0);
    auto next_setup = [&](int after) {
        for (int t = after + 1; t <= last; ++t) {
            if (y[t]) return t;
        }
        return -1;
    };
    const double start = inst.initial_inventory[sz(i)];
    double cum = 0.0;  // requirement up to week `upto`
    int upto = -1;
    double produced = 0.0;
    for (int t = next_setup(-1); t >= 0;) {
        const int q = next_setup(t);
        const int end = q >= 0 ? q + lead - 1 : T - 1;  // the lot covers arrivals until the next lot arrives
        while (upto < end) cum += req[++upto];
        const double lot = cum - start - produced;
        if (lot > TOL) {
            x[t] = lot;
            produced += lot;
        }
        t = q;
    }
}

State::ItemScore State::score_item(const Instance& inst, int i, const double* x, const double* req,
                                   bool allow_backlog) {
    const auto u = sz(i);
    const int T = inst.n_weeks;
    const int lead = inst.lead_time[u];
    ItemScore out;
    double flow = 0.0;
    for (int t = 0; t < T; ++t) {
        const double arrive = t >= lead ? x[t - lead] : 0.0;
        flow += arrive - req[t];
        const double net = inst.initial_inventory[u] + flow;
        out.cost += inst.holding_cost[u] * std::max(net, 0.0);
        if (x[t] > TOL) out.cost += inst.setup_cost[u];
        if (inst.is_sku[u]) {
            out.cost += inst.backlog_cost[u] * std::max(-net, 0.0);
            if (!allow_backlog || t + 1 == T) out.shortage += std::max(-net, 0.0);
        } else {
            out.shortage += std::max(-net, 0.0);
        }
    }
    return out;
}

Score State::score_resource(const Instance& inst, int k, const double* load) {
    const auto u = sz(k);
    Score out;
    for (int t = 0; t < inst.n_weeks; ++t) {
        const double over = std::max(load[t] - inst.capacity[u], 0.0);
        const double o = std::min(over, inst.max_overtime[u]);
        out.cost += inst.overtime_cost[u] * o;
        out.excess_hours += over - o;
    }
    return out;
}

void State::reset(std::span<const char> setups) {
    const Instance& inst = *inst_;
    if (setups.size() != y_.size()) throw std::invalid_argument("setup pattern has the wrong size");
    std::copy(setups.begin(), setups.end(), y_.begin());
    for (int i = 0; i < inst.n_items; ++i) {  // never a setup that cannot deliver in the horizon
        for (int t = inst.last_useful_week(i) + 1; t < T_; ++t) y_[inst.cell(i, t)] = 0;
    }
    std::fill(req_.begin(), req_.end(), 0.0);
    std::fill(load_.begin(), load_.end(), 0.0);
    totals_ = {};
    // SKUs come first, so every SKU is decoded before the recipes that depend on it.
    for (int i = 0; i < inst.n_items; ++i) {
        const auto r = row(i);
        if (inst.is_sku[sz(i)])
            std::copy_n(inst.demand.begin() + static_cast<std::ptrdiff_t>(r), T_,
                        req_.begin() + static_cast<std::ptrdiff_t>(r));
        decode_item(inst, i, &y_[r], &req_[r], &x_[r]);
        for (const auto& c : inst.components[sz(i)]) {
            for (int t = 0; t < T_; ++t) req_[row(c.item) + sz(t)] += c.qty * x_[r + sz(t)];
        }
        item_score_[sz(i)] = score_item(inst, i, &x_[r], &req_[r], allow_backlog_);
        totals_.cost += item_score_[sz(i)].cost;
        totals_.shortage += item_score_[sz(i)].shortage;
        const auto k = sz(inst.resource[sz(i)]) * sz(T_);
        for (int t = 0; t < T_; ++t) {
            const double xv = x_[r + sz(t)];
            load_[k + sz(t)] += inst.process_time[sz(i)] * xv + setup_hours(inst, i, xv);
        }
    }
    for (int k = 0; k < inst.n_resources; ++k) {
        res_score_[sz(k)] = score_resource(inst, k, &load_[sz(k) * sz(T_)]);
        totals_.cost += res_score_[sz(k)].cost;
        totals_.excess_hours += res_score_[sz(k)].excess_hours;
    }
}

bool State::valid(const Move& m) const {
    const Instance& inst = *inst_;
    if (m.item < 0 || m.item >= inst.n_items) return false;
    const int last = inst.last_useful_week(m.item);
    if (m.week < 0 || m.week > last) return false;
    if (m.kind == MoveKind::Flip) return true;
    return (m.to == m.week - 1 || m.to == m.week + 1) && m.to >= 0 && m.to <= last && setup(m.item, m.week) &&
           !setup(m.item, m.to);
}

int State::touch(int k) {
    for (int s = 0; s < s_n_res_; ++s) {
        if (s_res_[sz(s)] == k) return s;
    }
    const int s = s_n_res_++;
    s_res_[sz(s)] = k;
    std::copy_n(&load_[sz(k) * sz(T_)], T_, &s_load_[sz(s) * sz(T_)]);
    return s;
}

Score State::price(const Move& m) {
    const Instance& inst = *inst_;
    const int i = m.item;
    const auto ri = row(i);
    std::copy_n(&y_[ri], T_, s_y_.data());
    if (m.kind == MoveKind::Flip) {
        s_y_[sz(m.week)] = static_cast<char>(!s_y_[sz(m.week)]);
    } else {
        s_y_[sz(m.week)] = 0;
        s_y_[sz(m.to)] = 1;
    }
    s_n_res_ = 0;
    Score d;

    double* xi = s_x_.data();
    decode_item(inst, i, s_y_.data(), &req_[ri], xi);
    s_item_[0] = score_item(inst, i, xi, &req_[ri], allow_backlog_);
    d.cost += s_item_[0].cost - item_score_[sz(i)].cost;
    d.shortage += s_item_[0].shortage - item_score_[sz(i)].shortage;
    {
        double* load = &s_load_[sz(touch(inst.resource[sz(i)])) * sz(T_)];
        for (int t = 0; t < T_; ++t) {
            const double xn = xi[t];
            const double xo = x_[ri + sz(t)];
            load[t] += inst.process_time[sz(i)] * (xn - xo) + setup_hours(inst, i, xn) - setup_hours(inst, i, xo);
        }
    }

    const auto& comps = inst.components[sz(i)];
    s_n_comp_ = static_cast<int>(comps.size());
    for (int c = 0; c < s_n_comp_; ++c) {
        const int child = comps[sz(c)].item;
        const double qty = comps[sz(c)].qty;
        const auto rc = row(child);
        double* req = &s_req_[sz(c) * sz(T_)];
        for (int t = 0; t < T_; ++t) req[t] = req_[rc + sz(t)] + qty * (xi[t] - x_[ri + sz(t)]);
        double* xc = &s_x_[sz(1 + c) * sz(T_)];
        decode_item(inst, child, &y_[rc], req, xc);
        auto& sc = s_item_[sz(1 + c)];
        sc = score_item(inst, child, xc, req, allow_backlog_);
        d.cost += sc.cost - item_score_[sz(child)].cost;
        d.shortage += sc.shortage - item_score_[sz(child)].shortage;
        double* load = &s_load_[sz(touch(inst.resource[sz(child)])) * sz(T_)];
        for (int t = 0; t < T_; ++t) {
            const double xn = xc[t];
            const double xo = x_[rc + sz(t)];
            load[t] +=
                inst.process_time[sz(child)] * (xn - xo) + setup_hours(inst, child, xn) - setup_hours(inst, child, xo);
        }
    }

    for (int s = 0; s < s_n_res_; ++s) {
        const int k = s_res_[sz(s)];
        s_res_score_[sz(s)] = score_resource(inst, k, &s_load_[sz(s) * sz(T_)]);
        d.cost += s_res_score_[sz(s)].cost - res_score_[sz(k)].cost;
        d.excess_hours += s_res_score_[sz(s)].excess_hours - res_score_[sz(k)].excess_hours;
    }
    return d;
}

Score State::evaluate(const Move& m) {
    return price(m);
}

void State::apply(const Move& m) {
    const Instance& inst = *inst_;
    const Score d = price(m);
    const int i = m.item;
    const auto ri = row(i);
    std::copy_n(s_y_.data(), T_, &y_[ri]);
    std::copy_n(s_x_.data(), T_, &x_[ri]);
    item_score_[sz(i)] = s_item_[0];
    const auto& comps = inst.components[sz(i)];
    for (int c = 0; c < s_n_comp_; ++c) {
        const int child = comps[sz(c)].item;
        const auto rc = row(child);
        std::copy_n(&s_req_[sz(c) * sz(T_)], T_, &req_[rc]);
        std::copy_n(&s_x_[sz(1 + c) * sz(T_)], T_, &x_[rc]);
        item_score_[sz(child)] = s_item_[sz(1 + c)];
    }
    for (int s = 0; s < s_n_res_; ++s) {
        const int k = s_res_[sz(s)];
        std::copy_n(&s_load_[sz(s) * sz(T_)], T_, &load_[sz(k) * sz(T_)]);
        res_score_[sz(k)] = s_res_score_[sz(s)];
    }
    totals_.cost += d.cost;
    totals_.excess_hours += d.excess_hours;
    totals_.shortage += d.shortage;
}

}  // namespace lse
