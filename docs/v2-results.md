# v2 results: multi-level production planning

Each milestone adds a section. Plans are scored by one function (`multilevel.evaluate`), which recomputes stock,
backlog, overtime and bulk shortages from the production plan alone.

## M2: formulations

`python -m lot_sizing.ml_study` (about 15 minutes) → `results/v2_formulations.csv`

Static 12-week plans for the whole plant (30 SKUs, 8 recipes, 2 lines, 2 tanks) on actual hold-out sales, from 5
start weeks. Every order is due on time; overtime is allowed. HiGHS, 60 s per solve, one thread budget each.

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
