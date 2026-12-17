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
   in 60 s. M4 uses relax-and-fix + fix-and-optimize with a 25 s budget per weekly plan, which keeps 51 weeks of
   re-planning inside the 1-hour limit.
4. **Where the saving comes from** (per 12 weeks, heuristic against MRP): setups −$14.1K, overtime −$8.0K, holding
   −$6.8K. Half of it is fewer changeovers (a tank clean costs $669–1,030, a line changeover $188–461).

## M4: 51 weeks of re-planning on real sales

`python -m lot_sizing.ml_rolling` (about 25 minutes on 4 cores) → `results/v2_rolling.csv`,
`results/v2_rolling_weeks.csv`, `docs/figures/v2_rolling_frontier.png`

Every week of the M5 hold-out year (51 weeks from 2015-05-25), each policy plans 12 weeks on the forecasting
engine's forecast made that week, keeps the first F weeks of last week's plan, and runs the current week against
**actual** sales. Production is cut to the hours and bulk that exist; what cannot ship is late and is due at once in
the next plan. Both policies hold the same safety stock, $z = 1.65$ times the forecast error over the weeks a plan
cannot react to (F frozen weeks, the current week, and the 1-week bulk lead time). The MIP gets 25 s per week.

| Frozen weeks F | MRP + CRP cost | MRP fill | MIP cost | MIP fill | MIP vs MRP | Near-term changes MRP → MIP |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | $904.0K | 96.4% | **$522.2K** | **99.9%** | **−42%** | 23.7% → 23.4% |
| 1 | $738.3K | 98.1% | $545.4K | 99.5% | −26% | 18.4% → 17.3% |
| 2 | $849.7K | 96.7% | $605.5K | 99.0% | −29% | 12.9% → 11.4% |
| 4 | $960.8K | 94.8% | $643.5K | 98.5% | −33% | 0% → 0% |

Near-term changes: share of setups in the next 4 weeks that differ from last week's plan (P&W's "nervousness").

![Cost against schedule changes, by frozen weeks](figures/v2_rolling_frontier.png)

**Where the saving comes from** (F = 1, MRP's best setting, against the MIP at the same F):

| Cost over 51 weeks | MRP + CRP | MIP | Difference |
| --- | ---: | ---: | ---: |
| Setups | $273.0K | $314.5K | +$41.5K |
| Holding | $270.4K | $209.4K | −$60.9K |
| Overtime | $116.0K | $14.0K | −$102.0K |
| Late orders | $79.0K | $7.5K | −$71.5K |
| **Total** | **$738.3K** | **$545.4K** | **−$192.9K** |

**Findings**

1. **Out of sample, on real sales, the MIP plan costs 26–42% less than MRP at every frozen window, at a higher
   fill rate** (98.5–99.9% against 94.8–98.1%). The best setting of each is −29%: $522K (MIP, F = 0) against $738K
   (MRP, F = 1), or about $216K a year at this plant's volume. The MIP is cheaper in 40 of 51 weeks at F = 1.
2. **The MIP buys more changeovers to avoid overtime and late orders.** It spends $41K more on setups and saves
   $102K of overtime and $72K of late-order cost. MRP sizes lots level by level and only then meets the tanks'
   limits; the MIP sizes them knowing what the tanks and lines can do that week.
3. **MRP needs a frozen week; the MIP does not.** At F = 0, 8% of the packing MRP plans for the current week has no
   bulk (last week's tank plan was made for a different packing plan) and the material check pushes it a week late.
   Freezing one week keeps the bulk and the packing consistent, which is why MRP is best at F = 1. The MIP plans
   both levels together, so its cheapest setting is F = 0.
4. **Calm costs money, for both.** Going from F = 0 to F = 4 removes all near-term changes and costs the MIP 23%
   ($522K → $644K). Its plans are as calm as MRP's at every F (within 1.5 points), so the saving does not come
   from a more nervous schedule.
5. **The run is robust.** In 204 MIP plans (51 weeks × 4 windows) relax-and-fix + fix-and-optimize found an on-time
   plan in all but one, which fell back to the natural model with backlog. No executed week needed more hours than
   the plant has. A plan took 18–25 s, so each 51-week run took 15–21 minutes.

**Caveats.** MRP here does not expedite: a human planner would rescue some of its late orders by hand, so its
late-order cost is an upper bound on what the ERP plan alone costs. The forecast is the engine's flat
exponential-smoothing level; M5 tests a perfect forecast and other settings.

## M5: sensitivity

`python -m lot_sizing.ml_sensitivity` (about 30 minutes on 4 cores) → `results/v2_sensitivity.csv`,
`docs/figures/v2_sensitivity.png`

Each scenario changes one thing against the M4 base case and re-runs all 51 weeks for both policies with 1 frozen
week (MRP's best setting in M4; the MIP's cost there is within 5% of its best).

| Scenario | MRP + CRP | MRP fill | MIP | MIP fill | MIP vs MRP |
| --- | ---: | ---: | ---: | ---: | ---: |
| Base (M4, F = 1) | $738.3K | 98.1% | $545.4K | 99.5% | −26% |
| Perfect forecast, no safety stock | $672.8K | 96.8% | $351.9K | 100.0% | −48% |
| Engine forecast, no safety stock | $795.0K | 94.3% | $556.9K | 95.7% | −30% |
| Load 85% (demand × 85/70) | $2,563.0K | 91.6% | $750.6K | 98.4% | −71% |
| Setup cost × 2 | $1,394.1K | 94.6% | $823.5K | 99.8% | −41% |
| No bulk lead time | $653.7K | 99.6% | $550.0K | 99.9% | −16% |

![Cost by scenario](figures/v2_sensitivity.png)

**Findings**

1. **The MIP's edge survives every scenario: 16–71% cheaper, at a higher fill rate in all six.**
2. **It grows when the plant is tight.** At 85% load MRP's level-by-level plan cannot keep up: late orders cost
   $1.80M and fill falls to 91.6%. The MIP keeps 98.4% fill for $751K. It found no on-time plan in 11 of the 51
   weeks (the natural model with backlog planned those) and no plan at all in the time limit once (the MRP plan was
   used that week).
3. **It shrinks most without the bulk lead time (−16%).** MRP's late orders nearly vanish ($79K → $9K, fill 99.6%):
   much of MRP's penalty comes from planning the tanks after the lines across a one-week lead time, as M4 found. The
   MIP's cost hardly moves ($545K → $550K, within the heuristic's noise).
4. **A better forecast is worth more to the MIP.** With perfect knowledge of the next 12 weeks the MIP's cost falls
   35% ($545K → $352K); MRP's falls 9%. Even then MRP is 96.8% on time and pays $164K of late orders, so its
   shortfall is structural, not a forecasting problem.
5. **The safety stock earns its keep.** Without it the MIP saves $84K of holding but pays $74K more in late orders
   and drops to 95.7% fill. Keep it: a deterministic plan in a rolling loop needs a buffer, as v1 found.
6. **Dearer changeovers favour the MIP (−41%).** It answers by making longer runs (setups ×1.7 in $ for ×2 in price)
   and still ships 99.8% on time; MRP's cost nearly doubles, mostly in late orders ($496K).
