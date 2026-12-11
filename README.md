# capacitated-lot-sizing

Plan what a bottleneck production line makes each week, and how much, so that demand is met
at the lowest setup and holding cost, and keep the plan stable when it is re-planned every week.

> Status: scaffold. The formulation comes next, then data, model and analysis.

## 1. Business problem
_To be written in the formulation PR._

## 2. Mathematical formulation
_To be written in the formulation PR._

## 3. Approach and solver choice
_TBD._

## 4. Results
_TBD._

## 5. Sensitivity and scenario analysis
_TBD._

## 6. Limitations and next steps
_TBD._

## 7. How to run

```bash
git clone https://github.com/arshdeepdandiala/capacitated-lot-sizing
cd capacitated-lot-sizing
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest
```
