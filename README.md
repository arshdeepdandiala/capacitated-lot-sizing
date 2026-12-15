# capacitated-lot-sizing

[![CI](https://github.com/arshdeepdandiala/capacitated-lot-sizing/actions/workflows/ci.yml/badge.svg)](https://github.com/arshdeepdandiala/capacitated-lot-sizing/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

Plan what a bottleneck production line makes each week, and how much, so that demand is met
at the lowest setup and holding cost, and keep the plan stable when it is re-planned every week.

> **Result:** re-planned every week for a year with a 2-week frozen window, the MILP plan costs **13% less** than an ERP planner's POQ-plus-repair plan ($220K against $254K) at the same 100% on-time delivery, with **35% fewer near-term schedule changes**.

## 1. Business problem

A mid-size consumer-goods manufacturer fills 10 products on one bottleneck line. Every switch from one product to another takes a changeover (cleaning, retooling), which costs money and, worse, eats line hours. Planners build a 12-week plan in the ERP: MRP proposes lot sizes item by item, the plan overloads some weeks, and someone moves lots by hand or books overtime. The plan is redone every week as orders change, and the shop floor complains that it never stops moving.

**Question:** each week, which products should run and how much, so that demand is met at the lowest total of changeover, holding, overtime and late-delivery cost? And how do we keep that plan stable when it is re-planned every week?

## 2. Mathematical formulation

Multi-item **capacitated lot-sizing problem (CLSP) with setup times**, single machine, big-bucket (several products per week). Overtime and backlog are allowed at a price, so the plan is always feasible and its cost shows what capacity is worth.

### Sets

| Symbol | Meaning |
| --- | --- |
| $I$ | products (items) |
| $T = \{1,\dots,n\}$ | weeks in the planning horizon |

### Parameters

| Symbol | Meaning | Unit |
| --- | --- | --- |
| $d_{it}$ | demand for item $i$ due in week $t$ | units |
| $C_t$ | regular line hours in week $t$ | h |
| $\bar O_t$ | maximum overtime in week $t$ | h |
| $a_i$ | processing time | h / unit |
| $b_i$ | setup (changeover) time | h |
| $f_i$ | setup cost (labour, scrap, cleaning) | \$ / setup |
| $h_i$ | holding cost | \$ / unit / week |
| $p_i$ | backlog penalty | \$ / unit / week |
| $c^O$ | overtime cost | \$ / h |
| $s_{i0}$ | starting inventory | units |

### Decision variables

| Symbol | Meaning |
| --- | --- |
| $x_{it} \ge 0$ | units of $i$ produced in week $t$ |
| $y_{it} \in \{0,1\}$ | 1 if the line is set up for $i$ in week $t$ |
| $s_{it} \ge 0$ | inventory of $i$ at the end of week $t$ |
| $r_{it} \ge 0$ | backlog of $i$ at the end of week $t$ (demand not yet met) |
| $o_t \ge 0$ | overtime hours used in week $t$ |

### Objective

$$
\min \; \sum_{i \in I}\sum_{t \in T} \big( f_i\, y_{it} + h_i\, s_{it} + p_i\, r_{it} \big) \;+\; \sum_{t \in T} c^O o_t
$$

### Constraints

$$
\begin{aligned}
& s_{i,t-1} - r_{i,t-1} + x_{it} - s_{it} + r_{it} = d_{it} && \forall i, t && \text{(inventory balance, } r_{i0} = 0\text{)} \\
& \sum_{i \in I} \big( a_i\, x_{it} + b_i\, y_{it} \big) \le C_t + o_t && \forall t && \text{(capacity incl. setup time)} \\
& o_t \le \bar O_t && \forall t && \text{(overtime limit)} \\
& x_{it} \le M_{it}\, y_{it} && \forall i, t && \text{(produce only if set up)} \\
& r_{in} = 0 && \forall i && \text{(no backlog left at the end of the horizon)}
\end{aligned}
$$

**Big-M, chosen tight on purpose.** $M_{it} = \min\Big\{ \frac{C_t + \bar O_t - b_i}{a_i},\; \sum_{\tau \in T} d_{i\tau} - s_{i0} \Big\}$: never more than the line can make that week, and never more than the item's whole net demand. A loose $M$ (say $10^6$) gives the same optimum but a much weaker LP relaxation, so the solver branches far more.

### Tighter formulation (facility location)

The model above is correct but its LP relaxation is weak: a fractional $y_{it} = x_{it}/M_{it}$ pays only a sliver of the setup cost. The facility-location reformulation (Krarup and Bilde, 1977) splits production by the week it serves. With $w_{it\tau} \ge 0$ = units made in week $t$ for demand of week $\tau$ (net of starting inventory, $\tau \ge t$ when no backlog is used):

$$
\begin{aligned}
& \sum_{t \le \tau} w_{it\tau} = d_{i\tau} && \forall i, \tau \\
& w_{it\tau} \le d_{i\tau}\, y_{it} && \forall i, t \le \tau \\
& x_{it} = \textstyle\sum_{\tau \ge t} w_{it\tau}, \quad \text{holding cost } = \textstyle\sum h_i (\tau - t)\, w_{it\tau}
\end{aligned}
$$

Without capacity, this LP already gives integer solutions. With capacity it is much tighter than the big-M form. It uses $|I| \cdot n^2/2$ variables instead of $|I| \cdot n$, which is cheap at 12 weeks. **Both formulations are implemented, and the README will report the LP gap and solve time of each.** This is the "defend your formulation" part of the project. The facility-location form is compared on the pure CLSP (no overtime or backlog) on generated test instances.

### Baseline: what the ERP planner does today

1. **MRP lot sizing per item, ignoring capacity:** periodic order quantity (POQ). Each item is made every $P_i = \text{round}\big(\sqrt{2 f_i / (h_i \bar d_i)}\big)$ weeks, covering the next $P_i$ weeks of net demand. This is the EOQ logic behind most ERP lot-sizing settings.
2. **Capacity repair, by hand:** walk backwards from the last week. If a week is overloaded, move whole or partial lots to the nearest earlier week with spare hours (paying holding cost). If none, book overtime up to $\bar O_t$. Anything left becomes backlog.

The baseline is costed with the same objective, so every number is like for like.

### Rolling horizon: re-planning every week

In practice the 12-week plan is rebuilt every week with new demand. The simulation runs 52 weeks:

- In week $k$, solve the model for weeks $k, \dots, k+11$ on the **forecast** (actual demand plus noise that shrinks closer to the due week).
- **Frozen window:** decisions for weeks $k, \dots, k+F-1$ stay as planned last week ($F = 0, 1, 2, 4$ compared). Only week $k$ is executed against **actual** demand, and any shortfall becomes backlog.
- **Safety stock**, as an ERP holds it: planning may only use stock above $SS_i = z \, \bar d_i \sqrt{\sum_{\ell=1}^{F+1} \sigma_\ell^2}$, where $\sigma_\ell$ is the forecast CV at lead time $\ell$ and $z = 1.65$. The buffer covers the weeks the plan can no longer change. Both policies use the same buffer.
- Track realised cost, on-time fill rate and **schedule changes**: the share of setup decisions in the next 4 weeks that differ from last week's plan (what the shop floor feels).

The output is the trade-off curve planners argue about: a longer frozen window means a calmer shop floor but higher cost.

### Scope guard

Single bottleneck, no multi-level bill of materials, no sequence-dependent changeovers, deterministic times. Each of these is a known extension and is listed in section 6, not built.

## 3. Approach and solver choice

**Pyomo + HiGHS.** Pyomo keeps the model readable and solver-neutral: the same `build_model` runs on Gurobi or CPLEX by changing one line in `solve.py`. HiGHS is the best free MILP solver and is installed with `pip`, so anyone can reproduce the results.

**Both formulations are built, and the tighter one is the default.** On the 12-week base case (seeds 7, 8, 9), the LP relaxation of the big-M model reaches only **14–17%** of the optimal cost, because a fractional setup pays a tiny share of its cost. The facility-location model reaches **99.5–99.8%**. HiGHS therefore proves optimality (0.1% gap) in **0.3–3.4 s** with facility location and 2.1–4.0 s with big-M. The gap widens with load: at 80% processing load, big-M still had a 0.7% gap after 120 s.

**Every plan is costed the same way.** `solve.evaluate` recomputes inventory, backlog and overtime from a production plan using the balance equation. The MILP's own objective is checked against it in the tests, and the planner baseline goes through the same function, so the comparison is like for like.

**Load level is a deliberate choice.** The CLSP with setup times has a known hardness cliff as capacity tightens. The base case uses a 70% processing load, which with changeovers fills most of the regular hours. Higher loads are tested in the sensitivity analysis with a time limit, and the reported gap is shown.

## 4. Results

52 weeks of weekly re-planning on the base case: 12-week plans, 2 frozen weeks, forecast error growing to 25% CV at 8 weeks out, and safety stock for both policies.

| Policy | Changeovers | Holding | Overtime | Late | **Total** | On-time fill | Schedule changes (next 4 wks) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Planner: POQ + capacity repair | $127.8K | $101.8K | $24.5K (163 h) | $0 | **$254.1K** | 100% | 11.3% |
| **MILP (facility location)** | $125.3K | $94.0K | $1.0K (7 h) | $0 | **$220.3K (−13%)** | 100% | **7.4%** |

![Cost breakdown](docs/figures/cost_breakdown.png)

- **13% cheaper ($34K a year) at the same 100% on-time delivery.** Most of the saving is overtime. The planner fixes overloads one week at a time and books 163 hours of overtime. The MILP sees the whole horizon, builds ahead in quiet weeks, and needs 7 hours.
- **A calmer schedule, not a busier one.** The MILP changes 7.4% of near-term setups from one week to the next, against 11.3% for the planner. Over the full 12-week horizon it re-plans slightly more (22% against 20%), but those changes are far out, where they cost nothing.
- **Formulation matters.** On static 12-week plans (5 seeds), the facility-location LP bound reaches 99.5–99.8% of the optimum against 15–17% for big-M. At 80% load, big-M hit the 60 s limit on 2 of 5 seeds, while facility location proved optimality within 0.5% on all 5. The static MILP beats the planner by 7–19% at 70% load and by 14–44% at 80%.

![Cost vs schedule changes](docs/figures/cost_vs_nervousness.png)

**The frozen-window trade-off.** Each extra frozen week calms the floor and costs money: the plan reacts later, so it needs more safety stock and loses chances to combine runs. For the MILP, going from 0 to 2 frozen weeks halves near-term changes (14.8% to 7.4%) and costs 19% more ($184.5K to $220.3K). The MILP is 13–19% cheaper than the planner at every window, and calmer at every window.

## 5. Sensitivity and scenario analysis

All runs use 52 weeks and 2 frozen weeks (`results/sensitivity.csv`).

| Scenario | Planner | MILP | Saving | On-time fill (planner / MILP) |
| --- | ---: | ---: | ---: | ---: |
| **Base case** | $254.1K | $220.3K | **13%** | 100% / 100% |
| Load 60% | $223.8K | $202.8K | 9% | 100% / 100% |
| Load 75% | $275.8K | $233.6K | 15% | 100% / 100% |
| Setup cost ×0.5 | $204.0K | $159.0K | 22% | 99.7% / 100% |
| Setup cost ×2 | $357.1K | $314.5K | 12% | 99.8% / 100% |
| Late penalty ×3 | $254.1K | $233.2K | 8% | 100% / 100% |
| Forecast error 10% | $229.8K | $183.7K | 20% | 100% / 100% |
| Forecast error 40% | $282.4K | $249.3K | 12% | 100% / 100% |
| No safety stock | $248.7K | $233.7K | 6% | 98.2% / 97.7% |

- **The saving holds at 8–22% in every scenario with safety stock.** It grows with load, because a tighter line leaves more room for smart sequencing, and it grows as forecasts get better.
- **An optimiser still needs a buffer.** Without safety stock, the MILP plans just in time against a forecast, gets caught by forecast errors inside the frozen window, and its edge falls to 6% at a lower fill rate. A deterministic model in a rolling loop needs the same safety stock that MRP uses. That is a point worth making in interviews.

## 6. Limitations and next steps

- **Normal-style safety stock rule.** The buffer uses a simple $z\sigma$ formula over the frozen weeks. A stochastic or robust lot-sizing model (scenarios of demand) could size it jointly with the plan.
- **Single line, no sequence.** Changeovers do not depend on the order of products, and there is one machine and no bill of materials. Sequence-dependent setups need a scheduling model (CP-SAT) and are the natural extension.
- **Solve time at high load.** Above about 80% load, the CLSP with setup times gets much harder. Valid inequalities, relax-and-fix or a commercial solver would be the next step.
- **Synthetic data.** The data comes from a generator with stated assumptions. A plant would plug in its routings, changeover matrix and demand history from the ERP.
- **One forecast-error path.** The rolling runs use one seeded error path. More seeds would put error bars on the savings.

## 7. How to run

```bash
git clone https://github.com/arshdeepdandiala/capacitated-lot-sizing
cd capacitated-lot-sizing
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m lot_sizing.data                       # writes the base case (under a second)
python -m lot_sizing.analysis                   # results/ and docs/figures/ (~20 min, mostly MILP solves)
```

`pytest` runs the tests (hand-solved cases, both formulations, baseline, rolling horizon) in about a second.

## Related projects

Sister repos: [demand-forecast-replenishment](https://github.com/arshdeepdandiala/demand-forecast-replenishment), [inventory-optimization](https://github.com/arshdeepdandiala/inventory-optimization), [supplier-allocation-milp](https://github.com/arshdeepdandiala/supplier-allocation-milp). Portfolio and case studies: [arshdeepsingh.ca](https://arshdeepsingh.ca).
