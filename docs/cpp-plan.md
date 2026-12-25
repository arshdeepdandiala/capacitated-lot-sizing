# C++ plan: a tabu-search engine for the multi-level plant

Status: built. This was the design before any code was written; it is kept as written so the reasoning can be
read in order. Section 9 lists where the build departed from it, and why. Results: [cpp-results.md](cpp-results.md).

v2 plans the making-and-packing plant with a MIP. Relax-and-fix plus fix-and-optimize (R&F + F&O) is the weekly
planner: 60 s per 12-week plan, 29% cheaper than MRP. Every plan runs HiGHS dozens of times. This extension asks:
**can a purpose-built C++20 metaheuristic find plans as good, in a fraction of the time, and what does it take to make
the search fast?**

It adds one thing to the repo: a small C++ engine under `cpp/`. It runs on the same instance and is costed by the same
Python `multilevel.evaluate`, so its plans compare like for like with every v2 result. It is not a new model. The
formulation in the README stays the reference, and the engine is one more way to solve it.

What it should show an interviewer:

| Skill | Where it shows |
| --- | --- |
| Metaheuristics | Tabu search with adaptive penalties; simulated annealing on the same moves as a control |
| Modern C++ (C++20) | `std::span`, value types, RAII, `<random>`, no raw `new`, warnings as errors |
| Performance work | Delta evaluation vs full re-costing, measured with Google Benchmark; profiled with `perf` (Linux) and Instruments (Mac); no heap allocation in the move loop |
| Testing | GoogleTest, the C++ cost matching Python's to 1e-6, ASan/UBSan in CI, a macOS build |
| Honest benchmarking | 10 seeds, 3 time budgets, gap to HiGHS's best bound, reported even where the MIP wins |

## 1. What the search decides

The MIP decides production $x_{it}$, setups $y_{it}$, stock, backlog and overtime together. The metaheuristic searches
only over the **setup pattern** $y \in \{0,1\}^{I \times T}$, 38 items × 12 weeks = 456 binaries. A fast decoder turns
any $y$ into quantities, and the cost function of the README prices them.

Why setups and not quantities: once you know which weeks each item runs, the quantities are easy (an LP, or a good
greedy rule). The hard, combinatorial part is the pattern. This is how most lot-sizing metaheuristics are built (Kuik
et al. 1993, Hindi 1996), and it is exactly the variable set that fix-and-optimize frees and fixes.

### Decoder: from a setup pattern to a plan

Items are decoded top-down, SKUs first, then recipes, because a recipe's requirement is what its SKUs pack.

1. **Requirement.** For SKU $i$, $g_{it} = d_{it}$. For recipe $i$, $g_{it} = \sum_{j \in \Gamma(i)} \rho_{ij} x_{jt}$,
   the bulk its SKUs draw in week $t$.
2. **Starting stock** covers the earliest requirement first.
3. **Lots (zero-inventory ordering).** A setup in week $t$ makes everything required from its arrival week
   $t + \lambda_i$ up to the arrival of the item's next setup. A requirement that no earlier setup covers is a
   shortage: backlog for a SKU, a bulk shortage for a recipe.
4. **Capacity.** Load per resource and week is $\sum_{i \in I_k} (a_i x_{it} + b_i y_{it})$. Hours above $C_k$ are
   overtime, up to $\bar O_k$. Hours above $C_k + \bar O_k$ are a violation.

Cost = setup + holding + overtime + backlog (as in `evaluate`) + penalties for violations (§3).

**The known weakness.** Zero-inventory ordering never splits a lot to move part of it into an earlier week with spare
hours. The MIP does, and on a plant at 70% load that matters. So:

- The engine reports a **decoder gap**: for its best pattern, decoder cost against the exact LP cost with $y$ fixed
  (the first step of `heuristics.fix_and_optimize`, already in Python).
- Every best pattern is also **LP-polished** in Python, reported as its own row ("tabu + LP polish"). The time is
  counted.
- If the decoder gap is above about 3%, C2 adds a **pull-forward** step: move part of an overloaded lot to the item's
  previous setup week while it has spare regular hours. This is held back because it couples items on a resource and
  makes delta evaluation harder.

## 2. Neighbourhoods and delta evaluation

| Move | What it does | Size |
| --- | --- | --- |
| **Flip** $(i, t)$ | Add a setup (split a lot in two) or remove one (merge it into the previous lot) | 456 |
| **Shift** $(i, t, \pm 1)$ | Move a setup one week earlier or later | up to 912 |

Both moves are small enough to scan every candidate each iteration, about 1,400 moves.

**Delta evaluation is the performance core.** Flipping $y_{it}$ changes item $i$'s lots only between its previous
setup $p$ and its next setup $q$. So the move touches:

- item $i$'s holding over $[p, q)$ and its load in weeks $p$ and $t$,
- if $i$ is a SKU, its recipe's requirement over $[p, q)$, so at most two or three of the recipe's lots, plus its
  holding and tank load in those weeks,
- overtime and violation, which are piecewise linear in load, only for the resource-weeks whose load changed.

That is $O(T)$ work over two items and two resources, against $O(I \cdot T)$ for a full re-cost. C2 measures the
speed-up with Google Benchmark and checks, in a randomised test, that delta + old cost equals a full re-cost after
every move.

**Data layout.** Flat `std::vector<double>` arrays indexed `i * T + t` (struct of arrays), items stored SKU-first so a
recipe's SKUs are contiguous. Scratch buffers are allocated once, so the move loop never touches the heap. A
counting allocator in a test proves it.

## 3. Search

**Tabu search** (Glover 1989), the main method.

- Start: every item set up every week (lot-for-lot). It pays every setup and a lot of overtime, and in busy weeks
  it exceeds overtime, so the penalty logic does real work from the start and the result does not depend on MRP. A
  second start from the MRP plan is tested.
- Each iteration: evaluate all flips and shifts, take the best non-tabu move. A tabu move is allowed if it gives a new
  best feasible plan (aspiration).
- Tabu attribute: the cell $(i, t)$ just changed may not change back for a tenure drawn from $[7, 15]$ iterations
  (tuned in C3).
- **Adaptive penalties** (Gendreau, Hertz and Laporte 1994): one weight for excess hours and one for bulk shortage
  and late orders at the horizon end. Each weight goes up by half after 10 infeasible iterations and down by a third
  after 10 feasible ones. The search can cross infeasible ground and come back, instead of being walled in.
- Diversification: after 500 iterations without a new best, restart from the best plan with a penalty on cells that
  changed most often.
- Stop on a wall-clock budget. The run is seeded and reproducible.

**Simulated annealing**, the control. Same moves, same evaluator, random move accepted with probability
$e^{-\Delta/T}$, geometric cooling, about 60 lines. It answers "is the tabu memory worth it?". It goes in C4 and is
the first thing dropped if time runs short.

**Feasibility rule.** A plan counts only if Python's `evaluate` says it is feasible: no hours above overtime, no bulk
shortage, nothing late at the horizon end. Static windows are planned without backlog, as in the v2 heuristic study.

## 4. Benchmark plan

Same 5 static 12-week windows, steady start and costing as `results/v2_heuristics.csv`.

| Method | Budget | Runs |
| --- | --- | --- |
| MRP + CRP | – | 1 |
| R&F, R&F + F&O (Python + HiGHS) | 60 s | 1 (deterministic) |
| Full MIP, facility location (HiGHS) | 60 s; best bound from a 600 s run | 1 |
| Tabu search (C++) | 1 s, 10 s, 60 s | 10 seeds |
| Tabu + LP polish | same + polish time | 10 seeds |
| Simulated annealing (C++) | 1 s, 10 s, 60 s | 10 seeds |

Reported per window: best, mean and worst cost over seeds; gap to the best known plan and to the best proven bound;
time to reach within 1% of R&F + F&O; decoder gap; iterations per second; and the full vs delta evaluation speed-up.

**Targets, and what counts as an honest result.**

- Within 2% of R&F + F&O on average at 10 s, which is 6× less time. Within 1% at 60 s.
- Delta evaluation at least 10× faster than a full re-cost, with no heap allocation in the loop.
- **If tabu search does not reach these, that is the finding.** Being written up as "the MIP heuristic is better on
  this size, and here is why (the decoder cannot split lots)" is a stronger interview answer than a tuned-up win. The
  likely shape of the result is that the C++ engine gets close very fast, and HiGHS-based F&O wins on final cost
  given a minute.

## 5. Layout, build and the Python bridge

```
cpp/
  CMakeLists.txt          C++20, -Wall -Wextra -Wpedantic -Wconversion -Werror, ASan/UBSan option
  include/lsengine/       instance.hpp, plan.hpp, decoder.hpp, moves.hpp, tabu.hpp, anneal.hpp
  src/                    one .cpp per header
  apps/lsengine_cli.cpp   lsengine --instance w00.json --method tabu --seconds 10 --seed 3 --out plan.csv
  tests/                  GoogleTest: decoder hand cases, delta == full, no allocation, CLI round trip
  bench/                  Google Benchmark: full vs delta evaluation, iterations per second
src/lot_sizing/cpp_bridge.py   export a window to JSON, run the binary, read x, cost it with evaluate
```

- **No HiGHS in C++.** The LP polish and every MIP run stay in Python, where they already exist. That keeps the C++
  build to the standard library, GoogleTest and Google Benchmark (pulled by CMake FetchContent), and makes it build
  in about a minute on a Mac.
- **Files, not bindings.** The bridge writes the instance as JSON and reads a plan CSV. pybind11 would be faster per
  call but adds a build system to a Python package; the solve takes seconds, so the file round trip does not matter.
- **One evaluator.** The C++ cost must equal `multilevel.evaluate` to 1e-6 on all 5 windows. A Python test checks
  it whenever the binary is built.
- **CI.** A new job builds and tests on Ubuntu (GCC and Clang, Debug with ASan/UBSan) and **on macOS** (Apple Clang),
  because arsh works on a Mac and the C++ repos have not been tested there. The existing Python job is unchanged.

## 6. Milestones

| Milestone | Delivers | Done when |
| --- | --- | --- |
| **C0 plan** | This document | Written before any code |
| **C1 skeleton** | CMake project, instance JSON reader, full evaluator, `cpp_bridge.export`, CI on Linux + macOS | C++ cost equals Python's to 1e-6 on golden plans; ASan/UBSan clean |
| **C2 decoder + delta** | Zero-inventory decoder, flip and shift moves with delta evaluation, Google Benchmark | Randomised delta == full test passes; speed-up and decoder gap measured |
| **C3 tabu** | Tabu search, CLI, benchmark script and `results/cpp_benchmark*.csv` | Section 4 table filled for tabu and tabu + polish |
| **C4 SA + profiling** | Simulated annealing; one profiling pass written up | SA rows filled; `docs/cpp-results.md` has the profile |
| **C5 ship** | README section, version 2.1.0 | CI green |

arsh asked for the whole engine at once, so C1–C5 went into one pull request as separate commits.

## 7. Out of scope (scope guard)

- **Using the engine in the 51-week rolling run.** It is a one-line swap once the engine is good, but rerunning M4
  and M5 is two more hours of compute and a second results story. It is the first stretch item, and only if C3 shows
  the engine matches F&O.
- **A bigger generated plant** (100+ SKUs) where the MIP struggles and a metaheuristic should shine. `bom.py` can
  generate it, but it needs more M5 demand and a new baseline run. Second stretch item.
- **HiGHS inside the C++ search** (LP polish of elite plans during the run), multi-threaded runs, pybind11,
  genetic algorithms. Each is a nice-to-have that would delay the ship.
- **Sequence-dependent changeovers.** Still a scheduling problem, as in v2.

## 8. Pieces for arsh to write

Dropped: arsh asked for the whole engine to be built in one go. The code is written to be read. Every header
starts with what it does and why, and the questions to prepare for are in
[cpp-results.md](cpp-results.md#questions-to-be-ready-for).

## 9. What changed while building

| Plan | Built | Why |
| --- | --- | --- |
| Price every move each iteration | Price a random 10% of moves (a candidate list) | With the full scan, each step cost 10× more and the choice was deterministic. In a 3 s test on 3 windows it ended about 1.5% worse |
| Diversify with a long-term frequency penalty | Restart from the best plan with 15 random flips | The frequency penalty made no measurable difference and was removed |
| Late SKU orders allowed at cost $p_i$ | Every order on time unless `--allow-backlog` | The first runs found it cheaper to ship a little late. The v2 heuristics plan with no backlog, so that was not a fair comparison |
| Build every move list, sample from it | Sample move slots with geometric gaps | The profile showed 25% of a step spent building the list and drawing one random number per move (see results) |
| Pull-forward step if the decoder gap > 3% | Not built | The LP polish recovers only a small gap (see results), so the decoder's no-split rule costs little here |
| Simulated annealing, droppable | Kept | It matches tabu search; the comparison is one of the findings |
| Best bound from a 600 s MIP | As planned (`results/cpp_bounds.csv`) | |

## References

- Pochet, Y. and Wolsey, L. (2006). *Production Planning by Mixed Integer Programming*, §3.6 (MIP heuristics),
  ch. 13 (multi-level), §14.1 (making and packing).
- Glover, F. (1989). Tabu search, part I. *ORSA Journal on Computing* 1(3).
- Gendreau, M., Hertz, A. and Laporte, G. (1994). A tabu search heuristic for the vehicle routing problem.
  *Management Science* 40(10). (Adaptive penalty weights.)
- Kuik, R., Salomon, M., van Wassenhove, L. and Maes, J. (1993). Linear programming, simulated annealing and tabu
  search heuristics for lotsizing in bottleneck assembly systems. *IIE Transactions* 25(1).
- Hindi, K. (1996). Solving the CLSP by a tabu search heuristic. *Journal of the Operational Research Society* 47(1).
- Helber, S. and Sahling, F. (2010). A fix-and-optimize approach for the multi-level capacitated lot sizing problem.
  *International Journal of Production Economics* 123(2).
