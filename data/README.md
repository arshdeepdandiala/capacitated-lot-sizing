# Data

No employer or customer data is used. Every instance comes from a seeded, documented generator
(`src/lot_sizing/data.py`); `python -m lot_sizing.data` writes the base case to
`data/processed/base_case.json` (not committed, rebuilt in under a second).

Instead of the public CLSP benchmark sets (Trigeiro, Thomas and McClain, 1989), a seeded
generator is used so every result can be rebuilt from scratch in seconds. It follows the same
design ideas: a target utilisation, setup times that eat real capacity, and a range of
setup-to-holding cost ratios. Correctness is checked by the two formulations agreeing and by
hand-solved tests.

## Base case: a consumer-goods filling line

| Assumption | Value | Why |
| --- | --- | --- |
| Products | 10, lognormal (ABC-like) volume mix | a few runners, a long tail |
| Horizon | 64 weeks (52 simulated + 12 look-ahead) | one year of rolling re-planning |
| Regular capacity | 80 h/week (2 shifts × 5 days) | typical two-shift plant |
| Overtime | up to 16 h/week at $150/h | one Saturday, crew premium + overhead |
| Line rate | 100–250 cases/h per product | |
| Load | demand scaled so processing uses 70% of regular hours; changeovers take most of the rest | a busy line; 75–85% load is tested in the sensitivity analysis |
| Setup time | 2–6 h per changeover | one changeover of every product = 51% of a week, so not every product can run every week |
| Setup cost | $60/h crew × setup time + $100–400 scrap and cleaning | |
| Unit cost | $20–60 per case | |
| Holding cost | 25% a year of unit cost | |
| Backlog penalty | 10% of unit cost per case per week late | late is 20× dearer than early |
| Demand | ±15% annual season per product, gamma noise CV 20% | |
| Starting inventory | 1 week of average demand | |

The resulting POQ cycles (EOQ logic) are 2–5 weeks, so lot sizing genuinely matters.

## v2 data: a making-and-packing plant (multi-level)

`data/v2/` holds the v2 instance. **Demand is real** (Walmart M5, via the forecasting engine). **The plant is
synthetic.** The CSVs are committed, so the models, tests and CI never need M5. Rebuild them with:

```bash
pip install -e ".[dev,engine]"
python -m inventory_optimization.data      # M5 download, once (~50 MB)
python -m lot_sizing.demand                # skus.csv, sales_weekly.csv, forecasts.csv, results/v2_forecast_coverage.csv
python -m lot_sizing.bom                   # items.csv, bom.csv, resources.csv, results/v2_plant_load.csv
```

### Demand and forecasts (`demand.py`)

| Item | How | Why |
| --- | --- | --- |
| SKUs | The 30 contract items of [supplier-allocation-milp](https://github.com/arshdeepdandiala/supplier-allocation-milp) (top CA FOODS_3 steady sellers) | Core 3 buys them; here we make them |
| Actual demand | Weekly CA DC sales for the 51 hold-out weeks, each starting the day after an engine origin (2015-05-26 on) | The rolling run executes against what really sold |
| Forecast mean | Engine 10-day mean at each origin × 7/10, flat over the 12-week plan | The engine is exponential smoothing: its forecast is a level |
| Forecast spread | CV of week *h* from history: a trailing 28-day level forecast scored *h* weeks ahead, weekly over the two years before the hold-out, errors scaled by the item's mean week, shrunk halfway to the median item | The engine covers only 10 days |
| Plant volume | M5 CA demand × 20 (in `bom.py`) | One DC's volume is too small for a plant line; see below |

Median CV is 29% one week out and 42% twelve weeks out. **Hold-out check** (`results/v2_forecast_coverage.csv`, nothing
from the hold-out used to fit): the central 80% interval holds 88% of actual weeks at 1 and 4 weeks out and 85% at 12,
so the spread is slightly wide. Actual sales ran 4% above the engine one week out (3% at four weeks).

### Plant (`bom.py`, seed 11)

| Item | Value | Why |
| --- | --- | --- |
| Structure | 8 bulk recipes (kg) → 30 SKUs (units); each SKU uses one recipe, 3–4 SKUs per recipe | Pochet and Wolsey's making-and-packing case (§14.1) |
| Usage ρ | 0.30–1.20 kg per unit | Pack sizes |
| Resources | 2 mixing tanks (4 recipes each), 2 packing lines (15 SKUs each, balanced by load) | |
| Lead time | Recipes 1 week (cooling, QA release); SKUs 0 | A recipe made in week *t* can be packed from week *t* + 1 |
| Regular hours | 80 h/week per resource (2 shifts × 5 days) | As v1 |
| Overtime | up to 16 h/week; $150/h on lines, $200/h in tanks | Tanks add clean-in-place utilities |
| Rates | lines 150–400 units/h, tanks 300–600 kg/h relative, then scaled so processing alone uses 70% of regular hours at average demand | Keeps real demand untouched; same load as v1 |
| Setup time | lines 1–3 h, tanks 3–6 h (0.5 h steps) | Tanks need a full clean between recipes |
| Setup cost | $60/h crew × setup time, plus $100–300 (lines) or $300–800 (tanks) of scrap and flush | |
| Unit cost | 70% of the M5 shelf price (as in every core repo); a kg of bulk is worth 60% of its SKUs' cost per kg | Packing and packaging add the rest |
| Holding | 25% a year of cost | |
| Backlog | 10% of unit cost per unit per week late (SKUs only; a recipe cannot be late, it only holds up packing) | As v1 |
| Starting stock | 1 week of average demand (SKUs) and of average requirement (recipes) | |
| **Volume** | **plant demand = M5 CA demand × 20** | At one DC's volume a setup costs weeks of holding and every item would run a few times a year. The co-packer is assumed to serve about 20 DCs like CA. The weekly pattern and relative forecast errors stay real; 20 pooled DCs would have about √20 less relative noise, so this is pessimistic |

**Load on actual hold-out sales** (`results/v2_plant_load.csv`): processing alone uses 66–72% of regular hours on
average, and 80–94% in the busiest week. Running every item once a week would add 29 h on each line and 17–19 h per
tank, so not every item can run every week. Economic order cycles (EOQ logic) are 1.3–5.4 weeks, median 3.5–4.0, so
lot sizing matters at every level.
