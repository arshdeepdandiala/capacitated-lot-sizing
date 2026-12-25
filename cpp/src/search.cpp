#include "lsengine/search.hpp"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <limits>
#include <random>

#include "lsengine/state.hpp"

namespace lse {

namespace {

using Clock = std::chrono::steady_clock;

std::size_t sz(int v) {
    return static_cast<std::size_t>(v);
}

double since(Clock::time_point start) {
    return std::chrono::duration<double>(Clock::now() - start).count();
}

constexpr double kFeasEps = 1e-6;

// Keeps the best feasible plan seen, or the least-penalized plan if none is feasible yet.
class Incumbent {
public:
    explicit Incumbent(Clock::time_point start) : start_(start) {}

    bool offer(const State& s, double w_hours, double w_short, SearchResult& out) {
        const Score sc = s.totals();
        if (s.feasible(kFeasEps)) {
            if (out.feasible && sc.cost >= out.cost - 1e-9) return false;
            out.feasible = true;
            out.cost = sc.cost;
            out.best_found_at = since(start_);
            out.trace.emplace_back(out.best_found_at, sc.cost);
        } else {
            const double pen = sc.penalized(w_hours, w_short);
            if (out.feasible || pen >= best_penalized_) return false;
            best_penalized_ = pen;
            out.cost = sc.cost;
            out.best_found_at = since(start_);
        }
        out.setups.assign(s.setups().begin(), s.setups().end());
        out.production.assign(s.production().begin(), s.production().end());
        return true;
    }

private:
    Clock::time_point start_;
    double best_penalized_ = std::numeric_limits<double>::infinity();
};

std::vector<char> all_setups(const Instance& inst) {
    std::vector<char> y(sz(inst.n_items) * sz(inst.n_weeks), 0);
    for (int i = 0; i < inst.n_items; ++i) {
        for (int t = 0; t <= inst.last_useful_week(i); ++t) y[inst.cell(i, t)] = 1;
    }
    return y;
}

// The neighbourhood as a fixed index space: three slots per useful cell (flip, shift left, shift right), so a
// candidate list can be sampled without building the move list. Slots that are not a valid move for the current
// pattern (a shift onto a week that already has a setup) are skipped when drawn.
class Neighbourhood {
public:
    explicit Neighbourhood(const Instance& inst) {
        for (int i = 0; i < inst.n_items; ++i) {
            for (int t = 0; t <= inst.last_useful_week(i); ++t) cells_.push_back({i, t});
        }
    }
    [[nodiscard]] std::size_t size() const { return 3 * cells_.size(); }
    [[nodiscard]] Move slot(std::size_t v) const {
        const auto [i, t] = cells_[v / 3];
        switch (v % 3) {
            case 0:
                return {MoveKind::Flip, i, t, t};
            case 1:
                return {MoveKind::Shift, i, t, t - 1};
            default:
                return {MoveKind::Shift, i, t, t + 1};
        }
    }

private:
    std::vector<std::pair<int, int>> cells_;
};

// Draws slot indices so that each slot is in the sample with probability p, independently: the gap to the next
// sampled slot is geometric. One random number per sampled slot instead of one per slot.
class SlotSampler {
public:
    explicit SlotSampler(double p) : p_(p), log_q_(p < 1.0 ? std::log1p(-p) : 0.0) {}
    std::size_t first(std::mt19937_64& rng) { return p_ >= 1.0 ? 0 : gap(rng); }
    std::size_t next(std::size_t v, std::mt19937_64& rng) { return p_ >= 1.0 ? v + 1 : v + 1 + gap(rng); }

private:
    std::size_t gap(std::mt19937_64& rng) {
        const double u = 1.0 - unit_(rng);  // in (0, 1]
        return static_cast<std::size_t>(std::floor(std::log(u) / log_q_));
    }
    double p_;
    double log_q_;
    std::uniform_real_distribution<double> unit_{0.0, 1.0};
};

// Raise a weight while its constraint stays violated, lower it while it stays satisfied.
void adapt(double& weight, bool violated) {
    weight = violated ? std::min(weight * 1.5, 1e9) : std::max(weight / 1.5, 1e-3);
}

}  // namespace

SearchResult lot_for_lot(const Instance& inst) {
    const auto start = Clock::now();
    State s(inst);
    SearchResult out;
    Incumbent best(start);
    best.offer(s, 0.0, 0.0, out);
    out.seconds = since(start);
    return out;
}

SearchResult tabu_search(const Instance& inst, const SearchOptions& opt) {
    const auto start = Clock::now();
    std::mt19937_64 rng(opt.seed);
    std::uniform_int_distribution<int> tenure(opt.tenure_min, opt.tenure_max);
    std::uniform_real_distribution<double> tie(0.0, 1.0);

    State s(inst, opt.allow_backlog);
    s.reset(all_setups(inst));
    const Neighbourhood hood(inst);
    SlotSampler sampler(opt.sample);
    std::vector<long> tabu_until(sz(inst.n_items) * sz(inst.n_weeks), 0);

    SearchResult out;
    Incumbent best(start);
    double w_hours = opt.w_hours;
    double w_short = opt.w_short;
    best.offer(s, w_hours, w_short, out);
    long last_improvement = 0;
    int hours_violated = 0;
    int short_violated = 0;

    auto is_tabu = [&](const Move& m, long iter) {
        if (tabu_until[inst.cell(m.item, m.week)] > iter) return true;
        return m.kind == MoveKind::Shift && tabu_until[inst.cell(m.item, m.to)] > iter;
    };

    long iter = 0;
    while (since(start) < opt.seconds && (opt.max_iterations < 0 || iter < opt.max_iterations)) {
        ++iter;
        const Score now = s.totals();
        bool found = false;
        Move chosen;
        double chosen_value = std::numeric_limits<double>::infinity();
        double chosen_tie = 0.0;
        for (std::size_t v = sampler.first(rng); v < hood.size(); v = sampler.next(v, rng)) {
            const Move m = hood.slot(v);
            if (m.kind == MoveKind::Shift && !s.valid(m)) continue;
            const Score d = s.evaluate(m);
            ++out.evaluations;
            const double value = d.penalized(w_hours, w_short);
            if (is_tabu(m, iter)) {
                const bool feasible_after =
                    now.excess_hours + d.excess_hours <= kFeasEps && now.shortage + d.shortage <= kFeasEps;
                const bool aspiration = feasible_after && (!out.feasible || now.cost + d.cost < out.cost - 1e-9);
                if (!aspiration) continue;
            }
            const double r = tie(rng);
            if (value < chosen_value - 1e-9 || (value <= chosen_value + 1e-9 && r > chosen_tie)) {
                found = true;
                chosen = m;
                chosen_value = value;
                chosen_tie = r;
            }
        }
        if (!found) {  // every sampled move tabu: let the restrictions lapse
            std::fill(tabu_until.begin(), tabu_until.end(), 0);
            continue;
        }
        const Move m = chosen;
        s.apply(m);
        tabu_until[inst.cell(m.item, m.week)] = iter + tenure(rng);
        if (m.kind == MoveKind::Shift) tabu_until[inst.cell(m.item, m.to)] = iter + tenure(rng);

        if (best.offer(s, w_hours, w_short, out)) last_improvement = iter;

        const Score after = s.totals();
        hours_violated += after.excess_hours > kFeasEps ? 1 : -1;
        short_violated += after.shortage > kFeasEps ? 1 : -1;
        if (iter % opt.adapt_every == 0) {
            if (hours_violated == opt.adapt_every || hours_violated == -opt.adapt_every) {
                adapt(w_hours, hours_violated > 0);
            }
            if (short_violated == opt.adapt_every || short_violated == -opt.adapt_every) {
                adapt(w_short, short_violated > 0);
            }
            hours_violated = 0;
            short_violated = 0;
        }

        if (iter - last_improvement >= opt.stall && !out.setups.empty()) {
            // Restart: back to the best plan, a few random flips, a clean tabu list. Recomputing from
            // scratch also clears any drift in the cached totals.
            s.reset(out.setups);
            for (int k = 0; k < opt.kick; ++k) {
                const int i = std::uniform_int_distribution<int>(0, inst.n_items - 1)(rng);
                const int t = std::uniform_int_distribution<int>(0, inst.last_useful_week(i))(rng);
                s.apply({MoveKind::Flip, i, t, t});
            }
            std::fill(tabu_until.begin(), tabu_until.end(), 0);
            last_improvement = iter;
        }
    }
    out.iterations = iter;
    out.seconds = since(start);
    return out;
}

SearchResult simulated_annealing(const Instance& inst, const SearchOptions& opt) {
    const auto start = Clock::now();
    std::mt19937_64 rng(opt.seed);
    std::uniform_real_distribution<double> unit(0.0, 1.0);
    std::uniform_int_distribution<int> pick_item(0, inst.n_items - 1);

    State s(inst, opt.allow_backlog);
    s.reset(all_setups(inst));
    SearchResult out;
    Incumbent best(start);
    double w_hours = opt.w_hours;
    double w_short = opt.w_short;
    best.offer(s, w_hours, w_short, out);

    auto random_move = [&]() {
        const int i = pick_item(rng);
        const int last = inst.last_useful_week(i);
        const int t = std::uniform_int_distribution<int>(0, last)(rng);
        if (s.setup(i, t) && unit(rng) < 0.5) {
            const int to = unit(rng) < 0.5 ? t - 1 : t + 1;
            const Move shift{MoveKind::Shift, i, t, to};
            if (s.valid(shift)) return shift;
        }
        return Move{MoveKind::Flip, i, t, t};
    };

    // Starting temperature: an average uphill move is accepted with probability 1/2.
    double uphill = 0.0;
    int n_uphill = 0;
    for (int k = 0; k < 200; ++k) {
        const double v = s.evaluate(random_move()).penalized(w_hours, w_short);
        if (v > 0) {
            uphill += v;
            ++n_uphill;
        }
    }
    const double t0 = n_uphill > 0 ? (uphill / n_uphill) / std::log(2.0) : 1.0;
    double temp = t0;
    out.evaluations = 200;

    long iter = 0;
    int hours_violated = 0;
    int short_violated = 0;
    constexpr int kBlock = 128;  // check the clock, cool and adapt every kBlock iterations
    for (;;) {
        if (iter % kBlock == 0) {
            const double elapsed = since(start);
            if (elapsed >= opt.seconds || (opt.max_iterations >= 0 && iter >= opt.max_iterations)) break;
            temp = t0 * std::pow(opt.final_temp_ratio, elapsed / opt.seconds);
            if (iter > 0) {
                if (hours_violated == kBlock || hours_violated == -kBlock) adapt(w_hours, hours_violated > 0);
                if (short_violated == kBlock || short_violated == -kBlock) adapt(w_short, short_violated > 0);
            }
            hours_violated = 0;
            short_violated = 0;
            if (iter % (kBlock * 1024) == 0 && iter > 0)
                s.reset(std::vector<char>(s.setups().begin(), s.setups().end()));
        }
        ++iter;
        const Move m = random_move();
        const double v = s.evaluate(m).penalized(w_hours, w_short);
        ++out.evaluations;
        if (v <= 0 || unit(rng) < std::exp(-v / temp)) {
            s.apply(m);
            best.offer(s, w_hours, w_short, out);
        }
        const Score now = s.totals();
        hours_violated += now.excess_hours > kFeasEps ? 1 : -1;
        short_violated += now.shortage > kFeasEps ? 1 : -1;
    }
    out.iterations = iter;
    out.seconds = since(start);
    return out;
}

}  // namespace lse
