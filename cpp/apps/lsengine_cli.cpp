// lsengine: solve one lot-sizing window and write the plan.
//
//   lsengine --instance instances/w00.json --method tabu --seconds 10 --seed 3 --out plan.csv
//
// Writes x (items x weeks) as CSV to --out and a JSON summary to stdout.
#include <cstdio>
#include <cstdlib>
#include <exception>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <nlohmann/json.hpp>
#include <string>
#include <string_view>

#include "lsengine/evaluate.hpp"
#include "lsengine/instance.hpp"
#include "lsengine/search.hpp"

namespace {

void usage() {
    std::cerr << "usage: lsengine --instance FILE [--method tabu|anneal|lfl] [--seconds S] [--seed N]\n"
                 "                [--out plan.csv] [--trace trace.csv] [--tenure-min N] [--tenure-max N]\n"
                 "                [--stall N] [--kick N] [--sample P] [--allow-backlog] [--w-hours W] [--w-short W] "
                 "[--adapt-every N]\n"
                 "                [--max-iterations N]\n";
}

void write_plan(const std::string& path, const lse::Instance& inst, const std::vector<double>& x) {
    std::ofstream out(path);
    if (!out) throw std::runtime_error("cannot write " + path);
    out << std::setprecision(17);
    for (int i = 0; i < inst.n_items; ++i) {
        for (int t = 0; t < inst.n_weeks; ++t) {
            out << (t ? "," : "") << x[inst.cell(i, t)];
        }
        out << '\n';
    }
}

}  // namespace

int main(int argc, char** argv) {
    try {
        std::string instance_path, out_path, trace_path, method = "tabu";
        lse::SearchOptions opt;
        for (int a = 1; a < argc; ++a) {
            const std::string_view arg = argv[a];
            auto value = [&]() -> std::string {
                if (a + 1 >= argc) throw std::runtime_error("missing value for " + std::string(arg));
                return argv[++a];
            };
            if (arg == "--instance")
                instance_path = value();
            else if (arg == "--method")
                method = value();
            else if (arg == "--seconds")
                opt.seconds = std::stod(value());
            else if (arg == "--seed")
                opt.seed = std::stoull(value());
            else if (arg == "--out")
                out_path = value();
            else if (arg == "--trace")
                trace_path = value();
            else if (arg == "--tenure-min")
                opt.tenure_min = std::stoi(value());
            else if (arg == "--tenure-max")
                opt.tenure_max = std::stoi(value());
            else if (arg == "--stall")
                opt.stall = std::stoi(value());
            else if (arg == "--max-iterations")
                opt.max_iterations = std::stol(value());
            else if (arg == "--kick")
                opt.kick = std::stoi(value());
            else if (arg == "--sample")
                opt.sample = std::stod(value());
            else if (arg == "--allow-backlog")
                opt.allow_backlog = true;
            else if (arg == "--w-hours")
                opt.w_hours = std::stod(value());
            else if (arg == "--w-short")
                opt.w_short = std::stod(value());
            else if (arg == "--adapt-every")
                opt.adapt_every = std::stoi(value());
            else if (arg == "--help" || arg == "-h") {
                usage();
                return 0;
            } else {
                usage();
                return 2;
            }
        }
        if (instance_path.empty() || opt.tenure_min < 1 || opt.tenure_max < opt.tenure_min || opt.seconds < 0) {
            usage();
            return 2;
        }
        const auto inst = lse::load_instance(instance_path);
        lse::SearchResult res;
        if (method == "tabu")
            res = lse::tabu_search(inst, opt);
        else if (method == "anneal")
            res = lse::simulated_annealing(inst, opt);
        else if (method == "lfl")
            res = lse::lot_for_lot(inst);
        else
            throw std::runtime_error("unknown method " + method);

        // Report the plan's cost from the independent evaluator, not from the search's cached totals.
        const auto costs = lse::evaluate(inst, res.production);
        if (!out_path.empty()) write_plan(out_path, inst, res.production);
        if (!trace_path.empty()) {
            std::ofstream tr(trace_path);
            tr << "seconds,cost\n" << std::setprecision(12);
            for (const auto& [s, c] : res.trace) tr << s << ',' << c << '\n';
        }
        nlohmann::json summary = {
            {"instance", inst.name},
            {"method", method},
            {"seed", opt.seed},
            {"cost", costs.total()},
            {"search_cost", res.cost},
            {"feasible", costs.feasible() && (opt.allow_backlog || costs.backlog <= 1e-9)},
            {"setup", costs.setup},
            {"holding", costs.holding},
            {"overtime", costs.overtime},
            {"backlog", costs.backlog},
            {"iterations", res.iterations},
            {"evaluations", res.evaluations},
            {"seconds", res.seconds},
            {"best_found_at", res.best_found_at},
            {"evaluations_per_second", res.seconds > 0 ? static_cast<double>(res.evaluations) / res.seconds : 0.0},
        };
        std::cout << summary.dump() << '\n';
        return 0;
    } catch (const std::exception& e) {
        std::cerr << "lsengine: " << e.what() << '\n';
        return 1;
    }
}
