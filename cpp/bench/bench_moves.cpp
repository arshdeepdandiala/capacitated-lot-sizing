// Micro-benchmarks for the performance claims in docs/cpp-results.md.
//
//   cmake -S cpp -B cpp/build-bench -DLSE_BUILD_BENCHMARKS=ON -DLSE_BUILD_TESTS=OFF && cmake --build cpp/build-bench
//   cpp/build-bench/lsengine_bench
//
// FullDecode: decode a whole setup pattern and cost it (what a search without delta evaluation pays per move).
// Evaluate:   the independent evaluator on a plan (the Python-equivalent costing).
// DeltaFlip / DeltaShift: price one move with delta evaluation.
// TabuIteration: one tabu step (candidate list + apply), on the real 38-item window.
#include <benchmark/benchmark.h>

#include <random>
#include <vector>

#include "lsengine/evaluate.hpp"
#include "lsengine/instance.hpp"
#include "lsengine/search.hpp"
#include "lsengine/state.hpp"

namespace {

const lse::Instance& window() {
    static const lse::Instance inst = lse::load_instance(LSE_INSTANCE_DIR "/w00.json");
    return inst;
}

// A realistic pattern: the plan a short tabu run ends with.
const std::vector<char>& good_pattern() {
    static const std::vector<char> y = [] {
        lse::SearchOptions opt;
        opt.max_iterations = 2000;
        opt.seconds = 60;
        return lse::tabu_search(window(), opt).setups;
    }();
    return y;
}

std::vector<lse::Move> random_flips(const lse::Instance& inst, int n) {
    std::mt19937_64 rng(42);
    std::vector<lse::Move> out;
    for (int k = 0; k < n; ++k) {
        const int i = std::uniform_int_distribution<int>(0, inst.n_items - 1)(rng);
        const int t = std::uniform_int_distribution<int>(0, inst.last_useful_week(i))(rng);
        out.push_back({lse::MoveKind::Flip, i, t, t});
    }
    return out;
}

void BM_FullDecode(benchmark::State& st) {
    lse::State s(window());
    const auto& y = good_pattern();
    for (auto _ : st) {
        s.reset(y);
        benchmark::DoNotOptimize(s.totals());
    }
}
BENCHMARK(BM_FullDecode);

void BM_Evaluate(benchmark::State& st) {
    lse::State s(window());
    s.reset(good_pattern());
    const std::vector<double> x(s.production().begin(), s.production().end());
    for (auto _ : st) benchmark::DoNotOptimize(lse::evaluate(window(), x));
}
BENCHMARK(BM_Evaluate);

void BM_DeltaFlip(benchmark::State& st) {
    lse::State s(window());
    s.reset(good_pattern());
    const auto moves = random_flips(window(), 4096);
    std::size_t k = 0;
    for (auto _ : st) {
        benchmark::DoNotOptimize(s.evaluate(moves[k]));
        k = (k + 1) & 4095;
    }
}
BENCHMARK(BM_DeltaFlip);

void BM_DeltaShift(benchmark::State& st) {
    lse::State s(window());
    s.reset(good_pattern());
    std::vector<lse::Move> moves;
    for (int i = 0; i < window().n_items; ++i) {
        for (int t = 0; t < window().n_weeks; ++t) {
            for (int to : {t - 1, t + 1}) {
                const lse::Move m{lse::MoveKind::Shift, i, t, to};
                if (s.valid(m)) moves.push_back(m);
            }
        }
    }
    std::size_t k = 0;
    for (auto _ : st) {
        benchmark::DoNotOptimize(s.evaluate(moves[k]));
        k = (k + 1) % moves.size();
    }
}
BENCHMARK(BM_DeltaShift);

void BM_TabuIterations(benchmark::State& st) {
    lse::SearchOptions opt;
    opt.seconds = 60;
    opt.max_iterations = 1000;
    for (auto _ : st) benchmark::DoNotOptimize(lse::tabu_search(window(), opt).cost);
    st.SetItemsProcessed(st.iterations() * 1000);
}
BENCHMARK(BM_TabuIterations)->Unit(benchmark::kMillisecond);

}  // namespace

BENCHMARK_MAIN();
