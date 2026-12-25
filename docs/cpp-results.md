# C++ engine: results

Design and reasoning: [cpp-plan.md](cpp-plan.md). Code: [`cpp/`](../cpp). Data: `results/cpp_benchmark_short.csv`
(1 s and 10 s budgets, 10 seeds), `results/cpp_benchmark_60s.csv` (60 s, 5 seeds), `results/cpp_bounds.csv`
(600 s MIP), `results/cpp_summary.csv` (the table below).

**Setup.** The 5 static 12-week windows of the v2 heuristic study: actual M5 sales, steady start, every order on
time, overtime allowed. Every plan, whichever tool made it, is costed by `multilevel.evaluate`. The machine was a
4-core cloud VM. Two engine runs went in parallel, and for most of the 1 s and 10 s runs a multi-threaded HiGHS
solve (the 600 s bounds) shared it, so engine iteration counts are on the low side. The Python rows come from
`results/v2_heuristics.csv` (v2, same windows, same costing).

## Headline

Mean over the 5 windows (engine rows: also over seeds). "Above best known" compares with the best plan anyone
found for that window, which was the 600 s MIP's in all five.

| Method | Time per plan | Mean cost | Above best known | Above 600 s bound | vs R&F + F&O | Runs beating R&F + F&O |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| MRP + CRP (ERP baseline) | < 1 s | $98.7K | 42.1% | 30.7% | +41.2% | 0% |
| R&F (Python + HiGHS) | 23 s | $70.4K | 1.6% | 3.4% | +1.0% | 0% |
| **R&F + F&O (Python + HiGHS)**, v2 weekly planner | 53 s | $69.7K | 0.6% | 2.5% | – | – |
| Full MIP, facility location (HiGHS) | 60 s | $70.5K | 1.8% | 3.6% | +1.2% | 40% |
| Full MIP, facility location (HiGHS) | 544 s | $69.3K | 0.0% | 1.9% | −0.6% | 100% |
| Tabu search (C++) | 1 s | $70.9K | 2.2% | 4.0% | +1.6% | 2% |
| Simulated annealing (C++) | 1 s | $70.6K | 1.8% | 3.6% | +1.2% | 0% |
| Tabu search (C++) | 10 s | $70.2K | 1.2% | 3.1% | +0.6% | 22% |
| Simulated annealing (C++) | 10 s | $70.2K | 1.2% | 3.0% | +0.6% | 16% |
| Tabu search (C++) | 60 s | $69.9K | 0.9% | 2.7% | +0.3% | 32% |
| Simulated annealing (C++) | 60 s | $70.0K | 0.9% | 2.7% | +0.3% | 40% |
| Tabu search (C++) + LP polish | 60 s + 0.1 s | $69.8K | 0.7% | 2.6% | +0.1% | 40% |
| Simulated annealing (C++) + LP polish | 60 s + 0.1 s | $69.9K | 0.8% | 2.6% | +0.2% | 48% |

All 250 engine plans keep every order on time and stay within overtime limits (`multilevel.evaluate`).

![Gap to the best known plan against time](figures/cpp_benchmark.png)

- **Fast: within 1.6% in 1 second.** The engines' 1 s plans are 1.2–1.6% above the v2 weekly planner, which
  needs 53 s with HiGHS. Annealing's 1 s plan is about as good as the full MIP's after 60 s, and from 10 s on both engines
  beat the 60 s MIP.
- **Not better at the end. The MIP heuristic stays slightly ahead.** With a minute each, the engines end 0.3% above
  R&F + F&O on average and beat it in a third of runs. The best of 5 seeds is 0.4–0.5% above the best known plan.
  The 600 s MIP found the best plan in every window, and no engine run beat it. On a 38-item, 12-week plant a good
  MIP model with a MIP heuristic is hard to beat; the engines' advantage is speed and no solver dependency.
- **Tabu search and annealing tie.** They are within 0.05 points at 10 s and 60 s. Annealing is better at 1 s
  (1.8% against 2.2% above best).
- **Both are about 29% cheaper than MRP**, like every optimised plan in v2.
- **Targets from the plan:** within 2% of R&F + F&O at 10 s (got 0.6%) and within 1% at 60 s (got 0.3%), both
  met. Beating it was never a target, and it did not happen.

## Is the decoder a weakness?

The decoder never splits a lot, while the LP with the same setups can. The `+ LP polish` rows re-solve each
engine plan's quantities exactly with HiGHS, setups fixed. It improved 100% of the 250 plans, but only by 0.13% on average, and it takes about 0.15 s. So the setup pattern is the hard
part, as the design assumed, and the pull-forward step held in reserve (plan, §1) was not needed.

## Performance work

### Delta evaluation

Google Benchmark on window 0 (`cmake --preset bench && cmake --build --preset bench && build-bench/lsengine_bench`),
median of 5 repetitions, pinned to one core:

| Benchmark | Time |
| --- | ---: |
| Full decode and cost of a plan (`State::reset`) | 2,215 ns |
| Independent evaluator on a plan (`evaluate`, the Python-equivalent costing) | 1,523 ns |
| Price one flip (delta) | 209 ns |
| Price one shift (delta) | 132 ns |
| One tabu iteration (about 130 moves priced, best applied) | 26 µs (38,000 per second) |

A move changes the lots of one item, plus its recipe's if the item is a SKU, and the hours of at most two resources.
Pricing it that way instead of re-decoding the plan is 11× (flip) to 17× (shift) faster. A randomised test (`State.Delta*`) checks
after every one of 6,000 random moves that the cached totals equal a fresh decode.

### No allocation in the move loop

All per-move work goes into scratch rows sized once in the `State` constructor. `test_no_allocation.cpp` replaces
the global `operator new` with a counting version and asserts that 2,000 move evaluations and 667 applications
allocate nothing.

### Profiling pass

`valgrind --tool=callgrind` on 3,000 tabu iterations of window 0 (instruction counts, so the numbers do not depend
on machine load). On a Mac the same view comes from Instruments' Time Profiler.

| | Before | After |
| --- | ---: | ---: |
| Instructions for 3,000 iterations | 718.9M | 617.5M (−14%) |
| Pricing moves (decode, item and resource cost, delta bookkeeping) | 68% | 80% |
| Random numbers (`std::mt19937_64`, distributions, `log`) | 17% | 9% |
| Search loop, including building the move list | 11% | 5% |
| Other (I/O, setup) | 3% | 6% |

The first version built the whole move list each iteration (about 1,300 moves) and drew one random number per move
to decide if it was in the 10% sample. Both were overhead around the real work. The fix treats the neighbourhood as
a fixed index space (three slots per cell: flip, shift left, shift right) and jumps between sampled slots with
geometric gaps, so it draws one random number per *sampled* move and builds no list. The sample has the same
distribution, so search behaviour is unchanged. What is left is the pricing itself. The next step would be to
re-cost only the weeks a move changes (each item's cost is a sum over weeks), which the 12-week horizon makes worth
at most about 2×.

## Tuning, and what did not work

Defaults were set with a small sweep (3 s runs, 2 seeds, windows 0, 20 and 39). These windows are also benchmark
windows, so the tuned numbers carry a small risk of fitting them; the sweep was coarse (6–8 settings) to keep that
low.

| Change | Effect |
| --- | --- |
| Tenure 3–8, 7–15, 10–25, 15–40 | Within noise of each other |
| Restart kick 6 → 15 random flips | About 1% better |
| Long-term frequency penalty | No measurable effect; removed |
| Candidate list: price 10% of moves, not all | About 1.5% better at equal time; the biggest single gain |
| Fixed penalty weights instead of adaptive | About 1.4% worse |

## Next steps (not done)

- **A bigger plant.** Generate 100+ SKUs with `bom.py` and rerun the table. That is where the MIP should stop
  scaling and the engines should earn their place. Until then, the claim is speed, not quality.
- **The engine in the 51-week rolling run.** At one plan per second it would make the rolling study much faster.
  It needs the frozen-week and backlog rules of `ml_rolling` in the decoder.
- **Re-cost only the weeks a move changes**, the next profiling target (at most about 2× on 12 weeks).

## Questions to be ready for

1. **Why search over setups and not quantities?** Given the setups, the quantities are an LP, or nearly as good a
   greedy rule. The combinatorial part is which weeks each item runs. Searching 456 binaries is a much smaller space
   than searching 456 continuous lot sizes with feasibility repair.
2. **Your decoder never splits a lot. Isn't that suboptimal?** Yes, and it was measured: the exact LP with the same
   setups is only 0.13% cheaper on average. On a plant at 70% load with overtime allowed, splitting
   rarely pays.
3. **Why does a flip cost O(T)?** It changes one item's lots between its previous and next setup, plus its recipe's
   requirement if it is a SKU. Two items, at most two resources, 12 weeks each.
4. **Why did a 10% candidate list beat the full scan?** Each step was 10× cheaper, and the random sample stops the
   search from making the same greedy choice every time. That is a cheap form of diversification. Tabu memory alone
   did not provide it.
5. **Tabu search or simulated annealing?** On this instance they tie from 10 s on, and annealing is better at
   1 s. Tabu search got there only after a candidate list was added. Pricing the whole neighbourhood every step
   made it slower and too greedy. The honest answer is that the neighbourhood, the delta evaluation and the
   penalties do most of the work, and the acceptance rule matters less.
8. **Why didn't the engine beat the MIP heuristic?** The facility-location model's LP bound is tight (88% of the
   best plan, v2 M2), so HiGHS prunes well on an instance this small. Metaheuristics pay off when the MIP stops
   scaling, for example at hundreds of SKUs or sequence-dependent changeovers. That test is listed as a next step,
   not claimed.
6. **Why not use this engine in the 51-week rolling run?** Scope. It is a drop-in swap now that the static results
   are known, and it is the first stretch item.
7. **How do you know the C++ and Python costs agree?** A golden file of 14 plans costed in Python, checked in C++ to
   1e-9 relative, and a CI job that builds the engine, runs it and re-costs its plan in Python.
