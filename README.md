# capacitated-lot-sizing

[![CI](https://github.com/arshdeepdandiala/capacitated-lot-sizing/actions/workflows/ci.yml/badge.svg)](https://github.com/arshdeepdandiala/capacitated-lot-sizing/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

A weekly production plan for a two-level plant: mixing tanks make bulk recipes, and packing lines fill them into
retail SKUs a week later. A mixed-integer program plans every tank and line together. It is compared with what an
ERP does (MRP level by level, then capacity repair), re-planning every week for a year on real forecasts and real
sales.

> **Result:** over 51 weeks of real Walmart M5 sales, the MIP plan costs **29% less** than MRP with capacity repair
> ($522K against $738K, each at its best frozen window) and ships **99.9% of orders on time against 98.1%**. It
> stays 16–71% cheaper at a higher fill rate in every sensitivity scenario.

v2 is core repo 4 of 5 in a connected portfolio. Demand comes from the
[forecasting engine](https://github.com/arshdeepdandiala/demand-forecast-replenishment). The SKUs are the 30 items
that [supplier-allocation-milp](https://github.com/arshdeepdandiala/supplier-allocation-milp) buys, and the
safety-stock logic follows [inventory-optimization](https://github.com/arshdeepdandiala/inventory-optimization).
The single-line v1 is in [docs/v1.md](docs/v1.md).

## 1. Business problem

A food co-packer supplies a distributor's California DC. Two mixing tanks make 8 bulk recipes, and two packing lines
fill them into 30 retail SKUs. Every tank clean and every line changeover costs money and eats hours, and a SKU can
only be packed once its bulk was made, a week earlier. Today the planner runs MRP in the ERP: lot sizes per SKU,
exploded into bulk orders a week earlier, then capacity planning shows the overloaded weeks and someone moves lots
or books overtime. The plan is redone every week as the forecast changes.

**Question:** each week, what should every tank and line make, and how much, to meet demand at the lowest total of
changeover, holding, overtime and late-order cost? How much does planning both levels together save over MRP, and
can it be re-planned every week fast enough?

This is the "making and packing" case of Pochet and Wolsey, *Production Planning by Mixed Integer Programming*
(§14.1), rebuilt on public demand.

## 2. Mathematical formulation

Multi-level capacitated lot sizing (MLCLSP; P&W ch. 13): big buckets, setup times, a one-week lead time from tank to
line.

| Symbol | Meaning |
| --- | --- |
| $I$, $I^F \subset I$ | all items (30 SKUs and 8 recipes); SKUs, the only items with external demand |
| $R$, $I_k$ | resources (2 tanks, 2 lines); items made on resource $k$ |
| $\Gamma(i)$, $\rho_{ij}$ | items that use $i$; kg of recipe $i$ per unit of SKU $j$ |
| $d_{it}$ | demand for SKU $i$ in week $t$ (engine forecast when planning, actual sales when executing) |
| $a_i$, $b_i$ | processing hours per unit and setup hours |
| $C_k$, $\bar O_k$, $c^O_k$ | regular hours, overtime limit and overtime cost of resource $k$ |
| $f_i$, $h_i$, $p_i$ | setup cost, holding cost per unit-week, late-order penalty per unit-week |
| $\lambda_i$ | lead time: 1 week for recipes, 0 for SKUs |

Decisions: production $x_{it} \ge 0$, setup $y_{it} \in \{0,1\}$, stock $s_{it} \ge 0$, SKU backlog
$r_{it} \ge 0$, overtime $o_{kt} \ge 0$.

```math
\min \sum_{i,t} \big(f_i y_{it} + h_i s_{it}\big) + \sum_{i \in I^F,\, t} p_i r_{it} + \sum_{k,t} c^O_k o_{kt}
```

```math
\begin{aligned}
&\text{(1) Balance} && s_{i,t-1} + x_{i,t-\lambda_i} - s_{it} = d_{it} - r_{it} + r_{i,t-1} + \textstyle\sum_{j \in \Gamma(i)} \rho_{ij}\, x_{jt} && \forall i, t \\
&\text{(2) Capacity} && \textstyle\sum_{i \in I_k} (a_i x_{it} + b_i y_{it}) \le C_k + o_{kt},\quad o_{kt} \le \bar O_k && \forall k, t \\
&\text{(3) Setup} && x_{it} \le M_{it}\, y_{it} && \forall i, t
\end{aligned}
```

A recipe cannot be late ($r_{it} = 0$); it can only hold up packing. Big-M is tight: the hours the resource has
that week, capped by the item's remaining net echelon demand.

**The reformulation that makes it solvable.** The natural model's LP relaxation pays for a fraction $x/M$ of each
setup, so its bound is weak. Two steps from P&W fix that:

1. **Echelon demand** (§13.1.2): every recipe's demand is the external demand of the SKUs it goes into, which is
   data. Each item then has a single-item lot-sizing structure of its own.
2. **Facility location on net echelon demand** (§13.1.3, ch. 4–5): split production $w_{it\tau}$ by the week $\tau$
   of echelon demand it serves, with $\sum_t w_{it\tau} = D_{i\tau}$, $w_{it\tau} \le D_{i\tau}\, y_{it}$ and
   $\sum_\tau w_{it\tau} \le x_{it}$, using only pairs that arrive on time ($t + \lambda_i \le \tau$). The relaxation
   now has to pay for almost whole setups. The split is valid only when every order is met on time, so this form
   plans without backlog.

## 3. Approach and solver choice

**Pyomo + HiGHS**, free and reproducible; Gurobi or CPLEX is a one-line change in the solver call.

- **Formulation (M2).** On 5 static 12-week windows of real sales, the facility-location form reaches **88% of the
  best plan with its LP bound, against 28%** for the natural and echelon-stock forms. In 60 s it finds plans 9%
  cheaper ($80.3K against $88.6K) with a 10% gap, but no form proves optimality.
- **Heuristics (M3, P&W §3.6).** Relax-and-fix (setups binary in a 3-week block, relaxed later) builds a plan;
  fix-and-optimize (Helber and Sahling, 2010) then frees one resource or one 4-week block at a time. With the same
  60 s, it beats the full MIP in 4 of 5 windows and is 29% cheaper than MRP. It is the weekly planner.
- **Baseline (M3).** MRP as an ERP runs it: periodic order quantity per SKU, capacity repair per line, explode into
  recipe orders a week earlier, lot-size and repair per tank, then a component-availability check that moves packing
  to the week its bulk exists.
- **Rolling run (M4).** Every week of the M5 hold-out year, both policies plan 12 weeks on the engine's forecast,
  keep $F$ frozen weeks from last week's plan, and run the week against **actual** sales. Production is cut to the
  hours and bulk that exist; what cannot ship is late. Both hold the same safety stock, $z = 1.65$ times the
  forecast error over the $F + 2$ weeks a plan cannot react to (frozen weeks, this week, the bulk lead time). The MIP
  gets 25 s a week. Demand that no plan could meet on time is moved a week first; if no on-time plan exists, the
  natural model with backlog plans that week.
- **C++ engine (v2.1).** A C++20 metaheuristic over setup patterns ([`cpp/`](cpp)): a zero-inventory decoder,
  flip and shift moves priced in O(T) by delta evaluation, and tabu search or simulated annealing. It is
  benchmarked against the Python heuristics on the same windows and costed by the same evaluator (§4).
- **One evaluator.** Every plan is costed from its production quantities alone (`multilevel.evaluate` for static
  plans, `ml_rolling.execute` for executed weeks), so all comparisons are like for like.

## 4. Results

51 weekly re-plans, May 2015 to May 2016, on the CA DC's real sales of 30 food items, scaled to a plant serving
about 20 such DCs (`results/v2_rolling.csv`).

| Frozen weeks $F$ | MRP + repair | MRP fill | **MIP** | **MIP fill** | Saving | Near-term changes MRP → MIP |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | $904.0K | 96.4% | **$522.2K** | **99.9%** | −42% | 23.7% → 23.4% |
| 1 | $738.3K | 98.1% | $545.4K | 99.5% | −26% | 18.4% → 17.3% |
| 2 | $849.7K | 96.7% | $605.5K | 99.0% | −29% | 12.9% → 11.4% |
| 4 | $960.8K | 94.8% | $643.5K | 98.5% | −33% | 0% → 0% |

![Cost against schedule changes](docs/figures/v2_rolling_frontier.png)

- **29% cheaper, about $216K a year, at a higher fill rate.** Each policy is compared at its own best frozen
  window (MIP at $F = 0$, MRP at $F = 1$). The MIP is cheaper at every window and in 40 of 51 weeks at $F = 1$.
- **It buys changeovers to avoid overtime and late orders.** At $F = 1$ it spends $41K more on setups and saves
  $102K of overtime, $72K of late orders and $61K of holding. MRP sizes each level alone and only then meets the
  tanks' limits.
- **MRP needs a frozen week; the MIP does not.** Without one, 8% of the packing MRP plans for the current week has
  no bulk, because last week's tank plan was made for a different packing plan. The MIP plans both levels together.
- **Calm costs money for both.** Freezing 4 weeks removes all near-term changes and costs the MIP 23%. Its schedule
  is as calm as MRP's at every window (within 1.5 points), so the saving does not come from a more nervous plan.
- **Fast enough.** 203 of 204 weekly MIP plans were on time in 18–25 s; one week needed the backlog fallback.

### C++ engine against the MIP heuristics

Same 5 static windows as M3, every order on time, mean over windows and seeds (`results/cpp_summary.csv`).

| Method | Time per plan | Mean cost | Above best known plan |
| --- | ---: | ---: | ---: |
| MRP + CRP | < 1 s | $98.7K | 42.1% |
| R&F + F&O (Python + HiGHS) | 53 s | $69.7K | 0.6% |
| Full MIP (HiGHS) | 60 s | $70.5K | 1.8% |
| Simulated annealing (C++) | 1 s | $70.6K | 1.8% |
| Tabu search (C++) | 10 s | $70.2K | 1.2% |
| Tabu search (C++) | 60 s | $69.9K | 0.9% |

![Gap against time](docs/figures/cpp_benchmark.png)

- **Within 1.6% of the weekly planner in 1 s, about 50× faster.** From 10 s on, both engines beat the full MIP
  given 60 s.
- **The MIP heuristic stays ahead on final cost.** After 60 s the engines are 0.3% above it on average, beating it
  in a third of runs. A 600 s MIP found the best plan in every window. On a plant this size a strong MIP model is
  hard to beat; the engines' case is speed.
- **Fast by design.** Pricing a move by delta evaluation is 11–17× faster than re-costing the plan (about 200 ns),
  with no heap allocation in the loop. A profiling pass cut instructions per tabu step by 14%.

Write-up, profile and the questions to prepare for: [docs/cpp-results.md](docs/cpp-results.md); design:
[docs/cpp-plan.md](docs/cpp-plan.md).

## 5. Sensitivity and scenario analysis

One change at a time, 51 weeks, 1 frozen week (MRP's best) (`results/v2_sensitivity.csv`).

| Scenario | MRP + repair | MRP fill | MIP | MIP fill | Saving |
| --- | ---: | ---: | ---: | ---: | ---: |
| Base | $738.3K | 98.1% | $545.4K | 99.5% | −26% |
| Perfect forecast | $672.8K | 96.8% | $351.9K | 100.0% | −48% |
| No safety stock | $795.0K | 94.3% | $556.9K | 95.7% | −30% |
| Load 85% (from 70%) | $2,563.0K | 91.6% | $750.6K | 98.4% | −71% |
| Setup cost × 2 | $1,394.1K | 94.6% | $823.5K | 99.8% | −41% |
| No bulk lead time | $653.7K | 99.6% | $550.0K | 99.9% | −16% |

![Cost by scenario](docs/figures/v2_sensitivity.png)

- **The edge holds everywhere and grows when the plant is tight.** At 85% load MRP's late orders reach $1.8M while
  the MIP keeps 98.4% fill.
- **It is smallest without the bulk lead time.** Much of MRP's penalty comes from planning the tanks after the lines
  across the lead time. That is the coupling a multi-level model exists for.
- **A better forecast pays more with the MIP.** A perfect forecast cuts its cost 35% but MRP's only 9%, and MRP
  still pays $164K of late orders: its shortfall is structural.
- **An optimiser still needs a buffer.** Without safety stock the MIP saves $84K of holding, pays $74K more in late
  orders and falls to 95.7% fill.

## 6. Limitations and next steps

- **Synthetic plant on real demand.** Recipes, routings and costs come from a seeded generator
  ([data/README.md](data/README.md)); demand is M5 CA sales × 20, so lot sizes are a real trade-off (at the volume
  of one DC, economic cycles are 6–24 weeks and lot sizing is trivial).
- **MRP does not expedite.** A human planner would rescue some of its late orders by hand, so its late-order cost is
  an upper bound on the ERP plan alone.
- **Gap to the bound.** The best plans are 2–6% above the best proven bound on static windows (target was 2%). The
  bound is not tight, so the true gap is smaller, but it is not proven.
- **Safety stock by formula.** $z\sigma$ with independent weekly errors. A stochastic lot-sizing model could size
  the buffer together with the plan.
- **No sequencing inside a week.** Changeovers do not depend on the order of recipes; sequence-dependent cleaning
  (allergens, colours) needs a scheduling layer, for example CP-SAT.

## 7. How to run

```bash
git clone https://github.com/arshdeepdandiala/capacitated-lot-sizing && cd capacitated-lot-sizing
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"                             # plant and demand are committed in data/v2/
python -m lot_sizing.ml_rolling                     # M4: 51-week run (~25 min on 4 cores)
python -m lot_sizing.ml_sensitivity                 # M5: scenarios (~30 min on 4 cores)
```

The C++ engine (CMake 3.25+, Ninja and a C++20 compiler; on a Mac: Xcode command line tools and `brew install cmake ninja`):

```bash
cmake -S cpp --preset release && cmake --build cpp/build && ctest --test-dir cpp/build
cpp/build/lsengine --instance cpp/instances/w00.json --method tabu --seconds 10 --out plan.csv
python -m lot_sizing.cpp_bridge benchmark && python -m lot_sizing.cpp_bridge summary   # ~1 h on 4 cores
```

`pytest` runs the tests (hand-solved two-level cases, every formulation, MRP, heuristics, the rolling simulator) in
a few seconds. `python -m lot_sizing.ml_study formulations` and `... heuristics` reproduce M2 and M3. Full write-up
by milestone: [docs/v2-results.md](docs/v2-results.md); plan and decisions: [docs/v2-plan.md](docs/v2-plan.md).

## Related projects

[demand-forecast-replenishment](https://github.com/arshdeepdandiala/demand-forecast-replenishment) (forecasting
engine), [inventory-optimization](https://github.com/arshdeepdandiala/inventory-optimization),
[supplier-allocation-milp](https://github.com/arshdeepdandiala/supplier-allocation-milp). Portfolio and case studies:
[arshdeepsingh.ca](https://arshdeepsingh.ca).
