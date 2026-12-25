"""Write tests/data/golden.json: plans costed by Python's `multilevel.evaluate`.

The C++ test `Evaluate.MatchesPythonOnGoldenPlans` re-costs each plan and must agree.
Run from the repo root after `pip install -e .`:  python cpp/tests/make_golden.py
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from lot_sizing import cpp_bridge, mrp
from lot_sizing import multilevel as ml

OUT = Path(__file__).parent / "data" / "golden.json"


def plans(plant, ext, rng):
    req = plant.dependent(ext)
    lfl = np.zeros_like(req)  # make each week's requirement, recipes a week early
    for i in range(plant.n_items):
        lt = int(plant.lead_time[i])
        lfl[i, : ext.shape[1] - lt] = req[i, lt:]
    yield "lot-for-lot", lfl
    yield "mrp", mrp.mrp_plan(plant, ext)
    for k in range(3):  # random lots: some zero weeks, some 2-3x lots (backlog, shortage, overtime)
        mask = rng.random(req.shape) < 0.5
        yield f"random-{k}", np.where(mask, req * rng.uniform(0.5, 3.0, req.shape), 0.0)
    yield "nothing", np.zeros_like(req)
    yield "overload", 4.0 * lfl


def main() -> None:
    rng = np.random.default_rng(2026)
    out = []
    for start in (0, 20):
        plant, ext = cpp_bridge.window(start)
        rows = []
        for label, x in plans(plant, ext, rng):
            p = ml.evaluate(plant, ext, x)
            rows.append(
                {
                    "label": label,
                    "x": x.tolist(),
                    "total": p.total_cost,
                    "setup": p.setup_cost,
                    "holding": p.holding_cost,
                    "backlog": p.backlog_cost,
                    "overtime": p.overtime_cost,
                    "excess_hours": p.excess_hours,
                    "bulk_short": p.bulk_short,
                    "feasible": bool(p.feasible),
                }
            )
        out.append({"instance": f"w{start:02d}.json", "plans": rows})
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out))
    print(f"wrote {sum(len(w['plans']) for w in out)} plans to {OUT}")
    for w in out:
        print(w["instance"], [(r["label"], round(r["total"]), r["feasible"]) for r in w["plans"]])


if __name__ == "__main__":
    main()
