# v2 results: multi-level production planning

Each milestone adds a section. Plans are scored by one function (`multilevel.evaluate`), which recomputes stock,
backlog, overtime and bulk shortages from the production plan alone.

## M2: formulations

`python -m lot_sizing.ml_study` (about 15 minutes) → `results/v2_formulations.csv`

Static 12-week plans for the whole plant (30 SKUs, 8 recipes, 2 lines, 2 tanks) on actual hold-out sales, from 5
start weeks. Every order is due on time; overtime is allowed. HiGHS, 60 s per solve.

| Formulation | Size (vars / rows) | LP bound as % of best plan | Gap after 60 s | Best plan found (mean) |
| --- | ---: | ---: | ---: | ---: |
| Natural (big-M) | 1,872 / 960 | 28% | 36% | $88.6K |
| Echelon stock | 1,872 / 1,416 | 28% | 39% | $91.6K |
| **Facility location on echelon demand** | ~4,650 / ~4,600 | **88%** | **10%** | **$80.3K** |

**Findings**

1. **Facility location triples the LP bound.** The natural model's LP relaxation pays for a fraction of each setup
   (x / M of it), so it reaches only 28% of the best plan's cost. Splitting each item's production by the week of
   echelon demand it serves forces the relaxation to pay almost whole setups: 83–92% of the best plan.
2. **A tighter model finds better plans, not just better bounds.** In the same 60 s it finds plans 9% cheaper
   ($80.3K against $88.6K) and proves them within 6–14% of optimal. The natural model never gets below a 33% gap.
3. **The echelon-stock form alone does nothing for the bound**, as theory says: it is a change of variables, so its LP
   is the natural LP. Its value is that echelon demand is fixed data, which is what makes the facility-location split
   possible for the recipes as well as the SKUs.
4. **No formulation proves optimality in 60 s.** Setup times on four shared resources are what keep the gap open.
   The rolling run in M4 solves 51 of these plans, so M3 adds relax-and-fix and fix-and-optimize to find good plans
   quickly, and the facility-location form is their default.
5. **Facility location needs on-time delivery.** With backlog allowed, any week can "serve" a demand and the split no
   longer forces production early: in a test with backlog, its LP bound fell back to the natural one. So formulations
   are compared without backlog, as in the textbook setting.

## M3: MRP baseline and MIP heuristics

`python -m lot_sizing.ml_study heuristics` (about 20 minutes) → `results/v2_heuristics.csv`

The same 5 static windows as M2, now compared with what the ERP does. Every policy gets the same 60 s budget, and
every plan starts from 2 weeks of stock at every level.

**Why a 2-week start.** The instance file starts with 1 week of stock. With 3–5 week lot cycles that is below a
plant's normal cycle stock, and MRP cannot recover from it. Its first lots need bulk the tanks cannot make in time, so
its plan runs up to $47K of overtime and $88K of late orders in a window. That says more about the starting
state than about MRP, so both policies start from an ordinary state instead. The 51-week rolling run in M4 removes
the question, because each policy then lives with the stock it built.

| Policy | Mean cost per 12 weeks | vs MRP | Gap to the best MIP bound | Time |
| --- | ---: | ---: | ---: | ---: |
| MRP + capacity repair (today) | $98.7K | | 32% | < 1 s |
| Relax-and-fix | $70.4K | −28% | 4.9% | 23 s |
| **Relax-and-fix + fix-and-optimize** | **$69.7K** | **−29%** | **3.9%** | 53 s |
| Full MIP (facility location, 60 s) | $70.5K | −28% | 5.1% | 60 s |

**Findings**

1. **Planning both levels together costs 29% less than MRP** (about $29K per 12 weeks at this plant's volume). MRP
   uses more setups ($54.7K against $40.6K) and $8K of overtime, because it sizes each level's lots alone and only
   then finds out the tanks are overloaded. It is also infeasible in one window: it needs 0.8 hours more than the
   line has, even with overtime.
2. **The heuristic beats the full MIP in the same time.** Relax-and-fix + fix-and-optimize finds the cheapest plan in
   4 of 5 windows and is within 0.1% in the fifth. Relax-and-fix alone, in 23 s, is already as good as 60 s of full
   branch-and-bound.
3. **The 2% target is missed against the bound, not against the optimum.** The best plans sit 2.0–5.7% above the best
   proven lower bound (3.9% on average). The bound is not tight, so the true gap is smaller, but it cannot be proven
   in 60 s. M4 uses relax-and-fix + fix-and-optimize with a 30 s budget per weekly plan, which keeps 51 weeks of
   re-planning inside the 1-hour limit.
4. **Where the saving comes from** (per 12 weeks, heuristic against MRP): setups −$14.1K, overtime −$8.0K, holding
   −$6.8K. Half of it is fewer changeovers (a tank clean costs $669–1,030, a line changeover $188–461).
