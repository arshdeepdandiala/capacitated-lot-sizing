# Data

No employer or customer data is used. Every instance comes from a seeded, documented generator
(`src/lot_sizing/data.py`); `python -m lot_sizing.data` writes the base case to
`data/processed/base_case.json` (not committed, rebuilt in under a second).

The well-known public CLSP benchmark sets (Trigeiro, Thomas and McClain, 1989) are hosted on
sites this project's build environment cannot reach, so the generator follows the same design
ideas instead: a target utilisation, setup times that eat real capacity, and a range of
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
| Load | demand scaled so processing uses 70% of regular hours; changeovers take most of the rest | a busy line: at 80% the plan needs overtime most weeks (tested in the sensitivity) |
| Setup time | 2–6 h per changeover | one changeover of every product = 51% of a week, so not every product can run every week |
| Setup cost | $60/h crew × setup time + $100–400 scrap and cleaning | |
| Unit cost | $20–60 per case | |
| Holding cost | 25% a year of unit cost | |
| Backlog penalty | 10% of unit cost per case per week late | late is 20× dearer than early |
| Demand | ±15% annual season per product, gamma noise CV 20% | |
| Starting inventory | 1 week of average demand | |

The resulting POQ cycles (EOQ logic) are 2–5 weeks, so lot sizing genuinely matters.
