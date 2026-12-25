"""Bridge to the C++ tabu-search engine in ``cpp/`` (see ``docs/cpp-plan.md``).

The engine reads an instance as JSON and writes a production plan as CSV. Everything it returns
is re-costed here with ``multilevel.evaluate``, the evaluator every v2 result uses, so engine
plans compare like for like with MRP, the MIP heuristics and the full MIP.

``python -m lot_sizing.cpp_bridge export``      writes the 5 static windows to ``cpp/instances/``
``python -m lot_sizing.cpp_bridge bounds``      600 s facility-location MIP per window (bounds)
``python -m lot_sizing.cpp_bridge benchmark``   engine runs (methods x budgets x seeds)
``python -m lot_sizing.cpp_bridge summary``     results/cpp_summary.csv from the files above
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from lot_sizing import bom
from lot_sizing import heuristics as heur
from lot_sizing import multilevel as ml
from lot_sizing.demand import HORIZON, load_sales
from lot_sizing.ml_study import STARTS, steady_start

ROOT = Path(__file__).resolve().parents[2]
INSTANCE_DIR = ROOT / "cpp" / "instances"
DEFAULT_BINARY = ROOT / "cpp" / "build" / "lsengine"


def window(start: int, plant: bom.Plant | None = None) -> tuple[bom.Plant, np.ndarray]:
    """The static 12-week window of the v2 heuristic study: steady start, actual sales."""
    plant = steady_start(plant or bom.load_plant())
    sales = bom.external_demand(plant, load_sales())
    return plant, sales[:, start : start + HORIZON]


def instance_dict(plant: bom.Plant, external: np.ndarray, name: str = "") -> dict:
    """Everything the engine needs, as plain lists. Items keep the plant's order (SKUs first)."""
    return {
        "name": name,
        "weeks": int(external.shape[1]),
        "items": list(plant.items),
        "is_sku": [bool(v) for v in plant.is_sku],
        "resource": [int(v) for v in plant.resource],
        "lead_time": [int(v) for v in plant.lead_time],
        "process_time": [float(v) for v in plant.process_time],
        "setup_time": [float(v) for v in plant.setup_time],
        "setup_cost": [float(v) for v in plant.setup_cost],
        "holding_cost": [float(v) for v in plant.holding_cost],
        "backlog_cost": [float(v) for v in plant.backlog_cost],
        "initial_inventory": [float(v) for v in plant.initial_inventory],
        "resources": list(plant.resources),
        "capacity": [float(v) for v in plant.capacity],
        "max_overtime": [float(v) for v in plant.max_overtime],
        "overtime_cost": [float(v) for v in plant.overtime_cost],
        "bom": [
            {"parent": int(p), "child": int(c), "qty": float(q)}
            for p, c, q in zip(plant.bom_parent, plant.bom_child, plant.bom_qty, strict=True)
        ],
        "demand": [[float(v) for v in row] for row in external],
    }


def write_instance(path: Path, plant: bom.Plant, external: np.ndarray, name: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(instance_dict(plant, external, name)))


def find_binary() -> Path:
    path = Path(os.environ.get("LSENGINE", DEFAULT_BINARY))
    if not path.exists():
        raise FileNotFoundError(
            f"engine binary not found at {path}; build it with "
            "`cmake -S cpp -B cpp/build && cmake --build cpp/build` or set LSENGINE"
        )
    return path


@dataclass
class EngineRun:
    production: np.ndarray  # x[i, t] from the engine
    stats: dict  # what the engine reports: cost, iterations, seconds, ...


def run_engine(
    instance: Path,
    method: str = "tabu",
    seconds: float = 1.0,
    seed: int = 1,
    binary: Path | None = None,
) -> EngineRun:
    """Run the engine once and read its plan back."""
    binary = binary or find_binary()
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "plan.csv"
        cmd = [
            str(binary),
            "--instance",
            str(instance),
            "--method",
            method,
            "--seconds",
            str(seconds),
            "--seed",
            str(seed),
            "--out",
            str(out),
        ]
        done = subprocess.run(cmd, check=True, capture_output=True, text=True)
        stats = json.loads(done.stdout)
        production = pd.read_csv(out, header=None).to_numpy(float)
    return EngineRun(production, stats)


def on_time(plan: ml.MLPlan) -> bool:
    """Feasible with no order late in any week, the rule of the v2 static study."""
    return bool(plan.feasible and plan.backlog_cost <= 1e-9)


def lp_polish(
    plant: bom.Plant, external: np.ndarray, production: np.ndarray, time_limit: float = 30.0
) -> tuple[ml.MLPlan, float]:
    """Best quantities for the engine's setup pattern: the LP with every setup fixed.

    The engine's decoder makes each lot cover demand up to the item's next setup (zero-inventory
    ordering); it cannot split a lot to use spare hours in an earlier week. The LP can. It plans
    without backlog, like the engine; ``evaluate`` re-costs the result. Setups the LP leaves
    empty are not paid, so the polished plan is never dearer than the engine's.
    """
    t0 = time.perf_counter()
    model = ml.build_model(plant, external, "natural", backlog=False)
    setups = production > ml.TOL
    for i in model.I:
        for t in model.T:
            model.y[i, t].fix(int(setups[i, t]))
    if heur._solve(model, time_limit) is None:
        raise RuntimeError("LP polish found no plan for the engine's setup pattern")
    x = np.where(setups, ml.production_of(model), 0.0)
    polished = ml.evaluate(plant, external, x)
    if polished.total_cost > ml.evaluate(plant, external, production).total_cost:
        polished = ml.evaluate(plant, external, production)
    return polished, time.perf_counter() - t0


def export(starts=STARTS) -> list[Path]:
    plant = bom.load_plant()
    paths = []
    for start in starts:
        p, ext = window(start, plant)
        path = INSTANCE_DIR / f"w{start:02d}.json"
        write_instance(path, p, ext, name=f"week {start}, 12 weeks, steady start")
        paths.append(path)
    return paths


def bounds(starts=STARTS, time_limit: float = 600.0) -> pd.DataFrame:
    """Facility-location MIP with a long time limit: best plan and best bound per window."""
    plant = bom.load_plant()
    rows = []
    for start in starts:
        p, ext = window(start, plant)
        model = ml.build_model(p, ext, "fl", backlog=False)
        res = ml.solve(model, p, ext, time_limit=time_limit)
        rows.append(
            {
                "start_week": start,
                "time_limit": time_limit,
                "best_plan": round(res.plan.total_cost, 1),
                "mip_bound": round(res.bound, 1),
                "seconds": round(res.seconds, 1),
            }
        )
        print(rows[-1], flush=True)
    return pd.DataFrame(rows)


def benchmark(
    starts=STARTS,
    methods=("tabu", "anneal"),
    budgets=(1.0, 10.0, 60.0),
    seeds=range(1, 11),
    workers: int = 4,
    polish: bool = True,
) -> pd.DataFrame:
    """Every (window, method, budget, seed) once; ``workers`` engine runs at a time."""
    plant = bom.load_plant()
    binary = find_binary()
    windows = {start: window(start, plant) for start in starts}
    paths = export(starts)
    jobs = [
        (start, path, method, budget, seed)
        for start, path in zip(starts, paths, strict=True)
        for method in methods
        for budget in budgets
        for seed in seeds
    ]

    def one(job):
        start, path, method, budget, seed = job
        run = run_engine(path, method, budget, seed, binary)
        return job, run

    rows = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for (start, _, method, budget, seed), run in pool.map(one, jobs):
            p, ext = windows[start]
            plan = ml.evaluate(p, ext, run.production)
            row = {
                "start_week": start,
                "method": method,
                "budget": budget,
                "seed": seed,
                "total": round(plan.total_cost, 1),
                "setup": round(plan.setup_cost, 1),
                "holding": round(plan.holding_cost, 1),
                "overtime": round(plan.overtime_cost, 1),
                "late": round(plan.backlog_cost, 1),
                "on_time": on_time(plan),
                "engine_cost": round(run.stats["cost"], 1),
                "iterations": run.stats["iterations"],
                "seconds": round(run.stats["seconds"], 2),
                "best_found_at": round(run.stats["best_found_at"], 2),
            }
            if polish:
                polished, secs = lp_polish(p, ext, run.production)
                row["polished"] = round(polished.total_cost, 1)
                row["polished_on_time"] = on_time(polished)
                row["polish_seconds"] = round(secs, 2)
            rows.append(row)
            print(row, flush=True)
    return pd.DataFrame(rows)


BASELINE_NAMES = {
    "MRP + CRP": "MRP + CRP",
    "Relax-and-fix": "R&F (Python + HiGHS)",
    "Relax-and-fix + fix-and-optimize": "R&F + F&O (Python + HiGHS)",
    "Full MIP (facility location)": "Full MIP, 60 s (HiGHS)",
}
METHOD_NAMES = {"tabu": "Tabu search (C++)", "anneal": "Simulated annealing (C++)"}


def summary(
    runs: pd.DataFrame,
    heuristics: pd.DataFrame,
    bounds_table: pd.DataFrame,
) -> pd.DataFrame:
    """One row per method and budget, averaged over the windows.

    ``gap_best`` is the gap to the best plan anyone found for the window (any method, any seed, the
    600 s MIP included); ``gap_bound`` to the 600 s MIP's proven lower bound; ``vs_fo`` the cost
    against R&F + F&O, the v2 weekly planner. Engine rows give the mean over seeds; ``best_seed``
    columns the best seed per window.
    """
    fo = heuristics[heuristics["policy"] == "Relax-and-fix + fix-and-optimize"].set_index(
        "start_week"
    )["total"]
    bound = bounds_table.set_index("start_week")["mip_bound"]
    best = pd.concat(
        [
            heuristics.groupby("start_week")["total"].min(),
            bounds_table.set_index("start_week")["best_plan"],
            runs.groupby("start_week")["total"].min(),
            runs.groupby("start_week")["polished"].min(),
        ],
        axis=1,
    ).min(axis=1)

    def describe(cost: pd.Series, start: pd.Series) -> dict:
        c = cost.to_numpy()
        b, lb, f = best[start].to_numpy(), bound[start].to_numpy(), fo[start].to_numpy()
        return {
            "cost": c.mean(),
            "gap_best": ((c - b) / b).mean(),
            "gap_bound": ((c - lb) / c).mean(),
            "vs_fo": ((c - f) / f).mean(),
            "beats_fo": float((c < f - 1e-6).mean()),
        }

    rows = []
    for policy, name in BASELINE_NAMES.items():
        part = heuristics[heuristics["policy"] == policy]
        rows.append(
            {
                "method": name,
                "seconds": part["seconds"].mean(),
                **describe(part["total"], part["start_week"]),
            }
        )
    rows.append(
        {
            "method": "Full MIP, 600 s (HiGHS)",
            "seconds": bounds_table["seconds"].mean(),
            **describe(bounds_table["best_plan"], bounds_table["start_week"]),
        }
    )
    for (method, budget), part in runs.groupby(["method", "budget"], sort=False):
        for column, label in (("total", ""), ("polished", " + LP polish")):
            row = {
                "method": f"{METHOD_NAMES[method]}{label}",
                "seconds": budget,
                **describe(part[column], part["start_week"]),
            }
            per_window = part.groupby("start_week")[column].min()
            row["best_seed_gap_best"] = (
                (per_window - best[per_window.index]) / best[per_window.index]
            ).mean()
            flag = "on_time" if column == "total" else "polished_on_time"
            row["on_time"] = float(part[flag].mean())
            row["iterations"] = part["iterations"].mean()
            rows.append(row)
    return pd.DataFrame(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("task", choices=["export", "bounds", "benchmark", "summary"])
    parser.add_argument("--time-limit", type=float, default=600.0)
    parser.add_argument("--seeds", type=int, default=10)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--budgets", type=float, nargs="+", default=[1.0, 10.0, 60.0])
    parser.add_argument("--out", default="results/cpp_benchmark.csv")
    args = parser.parse_args()
    Path("results").mkdir(exist_ok=True)
    if args.task == "export":
        for path in export():
            print(path)
    elif args.task == "bounds":
        bounds(time_limit=args.time_limit).to_csv("results/cpp_bounds.csv", index=False)
    elif args.task == "summary":
        runs = pd.concat(
            [pd.read_csv(p) for p in sorted(Path("results").glob("cpp_benchmark*.csv"))]
        )
        table = summary(
            runs,
            pd.read_csv("results/v2_heuristics.csv"),
            pd.read_csv("results/cpp_bounds.csv"),
        )
        table.round(4).to_csv("results/cpp_summary.csv", index=False)
        print(table.round(4).to_string(index=False))
    else:
        table = benchmark(
            budgets=tuple(args.budgets), seeds=range(1, args.seeds + 1), workers=args.workers
        )
        table.to_csv(args.out, index=False)
        cols = ["total", "polished", "iterations", "best_found_at"]
        print(table.groupby(["method", "budget"])[cols].mean().round(1).to_string())


if __name__ == "__main__":
    main()
