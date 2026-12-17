# v2 plan: multi-level production planning

Status: proposal for review. Nothing in `src/` changes in this PR.

v1 plans one bottleneck line for 10 synthetic products. Real plants do not work that way. A finished product is made
from intermediates that are made on other equipment, so a lot on one line creates demand on another, a week
earlier. ERP systems handle this with MRP: explode the bill of materials level by level, ignore capacity, then repair
overloads by hand. v2 asks: **how much cost and schedule churn does a model that plans every level and every
resource at once save over MRP, and can it be solved fast enough to re-plan every week?**

v2 is core repo 4 of 5. It is connected to the earlier cores:

- **Demand** comes from the [forecasting engine](https://github.com/arshdeepdandiala/demand-forecast-replenishment)'s
  quantile contract: the CA DC total for real Walmart M5 food items, re-planned each week against the forecast that
  existed then, and executed against the sales that actually happened.
- **Safety stock** for finished goods comes from [inventory-optimization](https://github.com/arshdeepdandiala/inventory-optimization).
- **The items** are the 30 contract items of [supplier-allocation-milp](https://github.com/arshdeepdandiala/supplier-allocation-milp).
  Core 3 buys them; here we imagine the co-packer that makes them.
- **Recipes, lines and costs** are synthetic, made by a documented generator. No employer data is used.

## 1. Business problem

A food co-packer supplies the distributor's California DC. It makes bulk products (sauces, mixes, batters) in a few
mixing tanks, then fills and packs them into retail SKUs on two packing lines. Each tank and each line loses hours to
changeovers (cleaning between recipes, retooling between pack sizes). A SKU can only be packed in week $t$ if its
bulk product was made by week $t-1$. Today the planner runs MRP in the ERP: lot sizes per SKU, exploded into bulk
orders one week earlier, then capacity requirements planning (CRP) shows overloaded weeks and the planner moves lots
or books overtime.

**Question:** each week, what should every tank and line make, and how much, to meet DC demand at the lowest total of
changeover, holding, overtime and late-delivery cost? How much does planning all levels together save over MRP with
manual repair, and what does it cost to keep the schedule stable?

This is Pochet and Wolsey's "making and packing" case (*Production Planning by Mixed Integer Programming*, §14.1),
rebuilt on public demand.

## 2. Mathematical formulation

Multi-level capacitated lot sizing (MLCLSP), big buckets (several items per week on each resource), general product
structure, one-week lead time between levels (P&W ch. 13).

### Sets and parameters

| Symbol | Meaning |
| --- | --- |
| $I$, $I^{F} \subset I$ | all items; finished SKUs (only these have external demand) |
| $R$, $I_k$ | resources (tanks, lines); items made on resource $k$ |
| $\Gamma(i)$, $\rho_{ij}$ | successors of $i$ (items that use it); units of $i$ per unit of $j$ |
| $T = \{1,\dots,n\}$ | weeks |
| $d_{it}$ | external demand of finished SKU $i$ in week $t$ (engine forecast when planning, M5 sales when executing) |
| $a_{i}$, $b_{i}$ | processing time per unit and setup time on its resource |
| $C_{kt}$, $\bar O_{kt}$, $c^O_k$ | regular hours, overtime limit and overtime cost of resource $k$ |
| $f_i$, $h_i$, $p_i$ | setup cost, holding cost per unit-week, backlog penalty per unit-week (SKUs only) |
| $\lambda_i$ | lead time in weeks (1 for bulk items feeding packing, 0 for SKUs) |
| $SS_i$ | safety stock floor for SKU $i$ (from `iopt`) |

### Decision variables

$x_{it} \ge 0$ production, $y_{it} \in \{0,1\}$ setup, $s_{it} \ge 0$ stock, $r_{it} \ge 0$ backlog (SKUs only),
$o_{kt} \ge 0$ overtime.

### Model (natural formulation)

```math
\min \sum_{i,t} \big(f_i y_{it} + h_i s_{it}\big) + \sum_{i \in I^F,\, t} p_i r_{it} + \sum_{k,t} c^O_k o_{kt}
```

```math
\begin{aligned}
&\text{(1) Balance} && s_{i,t-1} + x_{i,t-\lambda_i} - s_{it} = d_{it} - r_{it} + r_{i,t-1} + \textstyle\sum_{j \in \Gamma(i)} \rho_{ij}\, x_{jt} && \forall i, t \\
&\text{(2) Capacity} && \textstyle\sum_{i \in I_k} (a_i x_{it} + b_i y_{it}) \le C_{kt} + o_{kt},\quad o_{kt} \le \bar O_{kt} && \forall k, t \\
&\text{(3) Setup} && x_{it} \le M_{it}\, y_{it} && \forall i, t \\
&\text{(4) Safety stock} && s_{it} \ge SS_i && \forall i \in I^F, t
\end{aligned}
```

$r_{it} = 0$ for intermediate items: a bulk product cannot be "late", it can only hold up packing. Backlog at the
SKU level is allowed at a price, as in v1, so every plan is feasible and its cost shows what capacity is worth.

### Reformulations (the part to defend in an interview)

The natural model has the weak LP relaxation v1 already measured (15–17% of the optimum with big-M), and the
multi-level coupling makes it worse: a fractional setup on a bulk item hides the capacity it really needs.

1. **Echelon stock** (P&W §13.1.2, §13.2.2). Replace $s_{it}$ with the echelon stock $E_{it}$: all units of $i$ in
   the plant, including those already built into successors. The balance becomes a single-item lot-sizing structure
   on echelon demand $D_{it} = d_{it} + \sum_{j \in \Gamma(i)} \rho_{ij} D_{jt}$, so the single-item reformulations
   apply item by item.
2. **Facility location / multi-commodity on echelon demand** (P&W §13.1.3), as in v1, plus **(l, S) inequalities**
   (P&W ch. 7) added as cuts for the items where the extended form is too big.
3. **Tight big-M** as in v1: $M_{it} = \min\{(C_{kt} + \bar O_{kt} - b_i)/a_i,\ \text{remaining echelon demand}\}$.

Every formulation is solved on the same instances, and the LP bound, the gap at a time limit and the solve time are
reported.

### MIP heuristics

At 12 weeks, 30 SKUs and 8 bulk items the full model may not prove optimality inside a weekly re-planning budget,
and the rolling run solves it 51 times. Two textbook heuristics (P&W §3.6):

- **Relax-and-fix:** keep binaries integer in the first few weeks, relax the rest, solve, fix the early weeks, slide
  the window.
- **Fix-and-optimize** (Helber and Sahling, 2010): start from any plan, re-solve with only one resource's or one
  window's binaries free, repeat until no sub-problem improves.

Each is compared with the full MIP on cost, gap to the best bound, and time.

### Baseline: MRP plus capacity repair (what the ERP does)

1. **MRP:** POQ lot sizes per SKU from net demand (v1's rule), offset by the lead time, exploded through the BOM
   into bulk requirements, and lot-sized again per bulk item. Capacity is ignored, as in MRP.
2. **CRP and repair:** for each resource, walk back from the last week and move lots to earlier weeks with spare hours,
   then book overtime, then backlog. A moved bulk lot must still be ready one week before packing.

It is costed with the same `evaluate`, so every comparison is like for like.

### Rolling horizon

The engine contract has 51 weekly forecast origins over the M5 hold-out year (2015-05-25 to 2016-05-09). Every week:

- Plan 12 weeks on that origin's forecast. The engine gives a 10-day level and spread. The level is flat beyond it
  (the engine is exponential smoothing), and the spread grows with the horizon as measured on history.
- Freeze the first $F$ weeks ($F = 0, 1, 2, 4$), execute week 1 against **actual** M5 sales, carry stock and backlog.
- Track realised cost, fill rate, overtime and schedule changes, as in v1.

## 3. Milestones

| Milestone | Delivers | Done when |
| --- | --- | --- |
| **M1 data** | `bom.py` generator: 30 SKUs grouped into 8 bulk recipes, 2 packing lines + 2 tanks, setup times and costs, documented in `data/README.md`; weekly demand and forecasts from the engine for the 30 core 3 items | Instance and forecasts written; load per resource reported; tests pass |
| **M2 model** | `multilevel.py`: natural, echelon-stock and facility-location formulations; v1's single-level model stays | LP bound, gap and time for each form on 5 seeds; hand-solved 2-level test cases |
| **M3 baseline + heuristics** | `mrp.py` (MRP + CRP repair), `heuristics.py` (relax-and-fix, fix-and-optimize) | All plans costed by one evaluator; heuristics within 2% of the best bound |
| **M4 rolling** | Rolling run on engine forecasts and actual sales, frozen window sweep | MIP vs MRP on cost, fill and churn for 51 weeks |
| **M5 analysis** | Sensitivity: load, setup cost, lead time 0 vs 1, forecast error (engine vs perfect), safety stock on/off | Each claim has a number and a chart |
| **M6 ship** | README v2, v2.0.0, career kit and website card | CI green, release notes |

## 4. Targets

- Out of sample (51 rolling weeks on real sales), the MIP plan costs less than MRP + repair at equal or better fill
  rate, with the saving in $ and its source (overtime, setups, holding) reported.
- The best reformulation closes most of the LP gap the natural model leaves; the numbers are reported either way.
- A heuristic re-plans a week within 2% of the best bound, fast enough that 51 weeks run within the 1-hour limit.
- If the multi-level MIP saves no more than v1's single-level model applied level by level, that is the finding.

## 5. Out of scope (scope guard)

- Sequence-dependent changeovers and detailed scheduling (that is a CP-SAT problem, the shift-scheduling breadth repo).
- Raw-material purchasing and supplier capacity (core 3 covers it; linking them is a capstone story).
- Stochastic lot sizing. Safety stock handles uncertainty, as v1 showed it must.
- Commercial solvers in CI. Gurobi is supported by changing the solver name.

## 6. Open decisions for review

1. **Repo:** extend `capacitated-lot-sizing` in place and keep the name (recommended: it is the textbook term,
   links stay valid), rename it, or start a new repo.
2. **Size:** 30 SKUs, 8 bulk recipes, 4 resources (recommended, matches core 3's items), or a smaller 12-SKU base
   case with 30 SKUs only as a scale test.
3. **Lead time:** one week between making and packing (recommended: it is how MRP offsets and it makes the levels
   interact), or zero (same-week make and pack, easier to solve).

## References

- Pochet, Y. and Wolsey, L. A. (2006). *Production Planning by Mixed Integer Programming*. Springer. §3.6 (primal
  heuristics), ch. 4–5 (reformulations), ch. 7 ((l, S) inequalities), ch. 13 (multi-level, echelon stock), §14.1
  (making and packing).
- Helber, S. and Sahling, F. (2010). A fix-and-optimize approach for the multi-level capacitated lot sizing problem.
  *International Journal of Production Economics* 123(2).
- Krarup, J. and Bilde, O. (1977). Plant location, set covering and economic lot size: an O(mn) algorithm for
  structured problems.
- Vandeput, N. *Inventory Optimization: Models and Simulations*, via `iopt`, for the safety stock.

## Changes after M2

- **Facility location is the default formulation, and it requires on-time delivery.** With backlog, the
  facility-location split stops binding (its LP bound fell to the natural one). The rolling run (M4) plans without
  backlog and carries any late orders into week 1 as demand that is already due.
- **(l, S) inequalities are not needed.** The extended form fits easily at this size (about 4,700 variables), so the
  separation loop planned as a fallback is dropped.

## Changes after M3

- **Static comparisons start from 2 weeks of stock at every level.** From the instance's 1-week start, MRP's first
  lots need bulk that cannot be made in time and its plan collapses. The rolling run (M4) keeps the 1-week start,
  since each policy then carries its own stock forward.
- **The baseline has a material check.** Packing that would use bulk not yet made moves to the week the bulk exists,
  as an ERP component availability check does.
- **Heuristic target:** within 2% of the best bound was not reached (3.9% on average), but relax-and-fix +
  fix-and-optimize finds the best plan in 4 of 5 windows. It is the planner used in M4.

## Changes after M4

- **Both policies start from the instance's 1-week stock plus their safety stock**, so neither starts the year
  below its own buffer. Safety stock is held back from planning; a SKU below it gets the refill as demand one week
  out (the refill needs bulk, which takes a week).
- **Frozen weeks are projected, not fixed in the model.** The state at the end of the frozen weeks is computed and
  only the free weeks are planned (12 − F of them). This treats MRP and the MIP the same way and keeps the
  heuristics unchanged.
- **The MIP budget is 25 s per week** (not 30 s), so four frozen-window runs fit in one 25-minute parallel run.
- **Usable echelon stock.** A SKU holding more than its whole horizon demand made its recipe's net echelon demand
  too small, and the model infeasible. Only the part of a SKU's stock it will sell in the horizon now counts toward
  its recipe. The static studies never hit this (SKU stock was at most 62% of 12-week demand), so M2 and M3 stand.

## Changes after M5

- **Sensitivity runs at 1 frozen week**, MRP's best setting, so the baseline is shown at its best.
- **A second fallback for very tight weeks.** At 85% load the natural model with backlog once found no plan inside
  the 25 s budget, so the MIP planner now uses the MRP plan for such a week and counts it.
- **Lead time 0 or 1.** The rolling run now also handles bulk that can be packed the week it is made; safety stock
  covers F + 1 + lead weeks.
