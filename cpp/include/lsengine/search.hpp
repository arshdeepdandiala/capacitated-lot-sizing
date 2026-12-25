// Two metaheuristics over setup patterns, sharing one state, one move set and one penalty scheme.
//
// Tabu search: every iteration prices a random 10% of all flips and shifts (a candidate list) and takes the best
// move that is not tabu. Pricing the whole neighbourhood made each step 10x dearer and the search more
// deterministic; on these instances it found plans 1-3% worse in the same time. A move is tabu if it changes a cell
// changed in the last `tenure` iterations, unless it gives a new best feasible plan (aspiration). Penalty weights adapt
// (Gendreau, Hertz and Laporte 1994), so the search can cross infeasible plans. After `stall` iterations without a new
// best it restarts from the best plan with a random kick.
//
// Simulated annealing (control): one random move per iteration, accepted with probability exp(-delta / temp),
// temperature cooled geometrically over the time budget. Same moves and penalties, so the comparison isolates
// what the tabu memory and the full neighbourhood scan are worth.
#pragma once

#include <cstdint>
#include <vector>

#include "lsengine/instance.hpp"

namespace lse {

struct SearchOptions {
    double seconds = 1.0;  // wall-clock budget
    std::uint64_t seed = 1;
    long max_iterations = -1;    // stop earlier after this many iterations (tests); -1 = no limit
    bool allow_backlog = false;  // false: every order on time (the v2 static study); true: late at cost p_i
    int tenure_min = 10;         // tabu tenure is drawn uniformly from [tenure_min, tenure_max]
    int tenure_max = 20;
    int stall = 400;                 // tabu: iterations without a new best before a restart
    int kick = 15;                   // tabu: random flips applied at a restart
    double sample = 0.1;             // tabu: share of the neighbourhood priced each iteration (candidate list)
    double w_hours = 1000.0;         // starting penalty per hour above overtime
    double w_short = 1.0;            // starting penalty per kg-week of bulk shortage (or unit late at the end)
    int adapt_every = 10;            // tabu: adjust penalty weights every this many iterations
    double final_temp_ratio = 1e-4;  // annealing: final temperature / starting temperature
};

struct SearchResult {
    std::vector<double> production;  // best plan's x, row-major
    std::vector<char> setups;        // its setup pattern
    double cost = 0.0;               // its true cost (penalties excluded)
    bool feasible = false;           // false only if no feasible plan was ever visited
    long iterations = 0;
    long evaluations = 0;  // moves priced
    double seconds = 0.0;
    double best_found_at = 0.0;                    // seconds
    std::vector<std::pair<double, double>> trace;  // (seconds, cost) at each new best feasible plan
};

SearchResult tabu_search(const Instance& inst, const SearchOptions& options);
SearchResult simulated_annealing(const Instance& inst, const SearchOptions& options);
// The starting plan of both searches: a setup in every useful week (lot-for-lot). A baseline for the decoder.
SearchResult lot_for_lot(const Instance& inst);

}  // namespace lse
