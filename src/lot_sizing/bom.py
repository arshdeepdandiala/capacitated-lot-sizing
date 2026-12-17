"""The v2 plant: a food co-packer that makes bulk recipes and packs them into the 30 SKUs.

Two levels (P&W §14.1, "making and packing"):

- **Making:** 8 bulk recipes (sauces, mixes) in 2 mixing tanks, measured in kg. A recipe made
  in week ``t`` can be packed from week ``t + 1`` (one-week lead time: cooling, QA release).
- **Packing:** 30 retail SKUs on 2 packing lines, in units. Each SKU uses one recipe,
  ``rho`` kg per unit.

Demand (the SKUs only) is real: Walmart M5 CA DC sales via the forecasting engine
(``demand.py``). Recipes, rates, setups and costs are synthetic and seeded; every number is an
assumption stated here and in ``data/README.md``. Rates are sized so that processing alone uses
``utilisation`` of each resource's regular hours at the SKUs' average demand, which keeps the
real demand untouched.

**Volume.** One Walmart DC's demand for one grocery item is far too small for a plant line: at
M5 volumes, setup costs would be weeks of an item's holding cost and every item would run a few
times a year. The co-packer is assumed to serve about 20 DCs like CA, so plant demand is M5 CA
demand x ``VOLUME_SCALE`` = 20. The weekly pattern and the forecast errors stay real (in relative
terms). Pooling 20 real DCs would cut the relative noise by about sqrt(20), so this is
pessimistic about forecast error.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import pandas as pd

from lot_sizing.data import CARRYING_RATE, CREW_COST, HOURS_PER_WEEK, MAX_OVERTIME
from lot_sizing.demand import OUT_DIR

N_RECIPES = 8
TANKS = ("MIX1", "MIX2")
LINES = ("PACK1", "PACK2")
UTILISATION = 0.70
OVERTIME_COST = {"line": 150.0, "tank": 200.0}  # $/h: crew premium + overhead (+ CIP utilities)
BULK_VALUE_SHARE = 0.60  # bulk is worth 60% of the packed unit's cost per kg; packing adds the rest
BACKLOG_RATE = 0.10  # per week late, share of unit cost (as v1)
INITIAL_WEEKS = 1.0
VOLUME_SCALE = 20.0  # plant volume = M5 CA DC demand x 20: the co-packer serves ~20 DCs like it


@dataclass(frozen=True)
class Plant:
    """A multi-level instance. Items are SKUs first, then recipes; arrays are indexed by item."""

    items: list[str]
    is_sku: np.ndarray  # bool
    resource: np.ndarray  # index into resources
    resources: list[str]
    lead_time: np.ndarray  # weeks: 1 for recipes, 0 for SKUs
    bom_parent: np.ndarray  # BOM edges: parent (SKU) index ...
    bom_child: np.ndarray  # ... uses child (recipe) index ...
    bom_qty: np.ndarray  # ... rho kg per unit of parent
    process_time: np.ndarray  # a_i, h per unit (SKU) or per kg (recipe)
    setup_time: np.ndarray  # b_i, h
    setup_cost: np.ndarray  # f_i, $
    holding_cost: np.ndarray  # h_i, $ per unit or kg per week
    backlog_cost: np.ndarray  # p_i, $ per unit per week (0 for recipes)
    capacity: np.ndarray  # C_k regular hours per week
    max_overtime: np.ndarray  # O_bar_k, h per week
    overtime_cost: np.ndarray  # c^O_k, $ per h
    initial_inventory: np.ndarray  # units or kg on hand at the start
    mean_demand: np.ndarray  # average weekly external demand (SKUs), 0 for recipes
    volume_scale: float  # plant units per M5 unit

    @property
    def n_items(self) -> int:
        return len(self.items)

    @property
    def skus(self) -> np.ndarray:
        return np.flatnonzero(self.is_sku)

    @property
    def recipes(self) -> np.ndarray:
        return np.flatnonzero(~self.is_sku)

    def dependent(self, external: np.ndarray) -> np.ndarray:
        """Gross requirement per item and week, (items, weeks): external demand of the SKUs plus
        what packing them draws from each recipe in the same week (no lead-time offset).
        BOM edges must be listed top-down (a parent's edges before its children's)."""
        req = np.zeros((self.n_items, external.shape[1]))
        req[self.skus] = external[self.skus]
        for parent, child, qty in zip(self.bom_parent, self.bom_child, self.bom_qty, strict=True):
            req[child] += qty * req[parent]
        return req

    def load(self, external: np.ndarray) -> np.ndarray:
        """Processing hours (no setups) per resource and week, (resources, weeks)."""
        req = self.dependent(external)
        out = np.zeros((len(self.resources), external.shape[1]))
        np.add.at(out, self.resource, self.process_time[:, None] * req)
        return out

    def utilisation(self, external: np.ndarray) -> np.ndarray:
        """Average processing load as a share of regular hours, per resource."""
        return self.load(external).mean(axis=1) / self.capacity

    def with_initial(self, inventory: np.ndarray) -> Plant:
        return replace(self, initial_inventory=np.asarray(inventory, dtype=float))


def assign_lines(load: np.ndarray, n_lines: int) -> np.ndarray:
    """Greedy balance: biggest load first, onto the least-loaded line. Returns line per item."""
    out = np.empty(len(load), dtype=int)
    totals = np.zeros(n_lines)
    for i in np.argsort(-load, kind="stable"):
        k = int(np.argmin(totals))
        out[i] = k
        totals[k] += load[i]
    return out


def generate_plant(
    skus: pd.DataFrame,
    seed: int = 11,
    utilisation: float = UTILISATION,
    n_recipes: int = N_RECIPES,
    volume_scale: float = VOLUME_SCALE,
) -> Plant:
    """Build the plant around the SKU table (``item, unit_cost, mean_week``)."""
    rng = np.random.default_rng(seed)
    n_sku = len(skus)
    sku_names = skus["item"].astype(str).tolist()
    mean_week = volume_scale * skus["mean_week"].to_numpy(float)
    unit_cost = skus["unit_cost"].to_numpy(float)

    # Recipes: shuffle the SKUs and split them into n_recipes groups of 3-4.
    groups = np.array_split(rng.permutation(n_sku), n_recipes)
    recipe_of = np.empty(n_sku, dtype=int)
    for r, members in enumerate(groups):
        recipe_of[members] = r
    rho = np.round(rng.uniform(0.3, 1.2, size=n_sku) * 20) / 20  # kg per unit, 0.05 steps

    names = sku_names + [f"B{r + 1}" for r in range(n_recipes)]
    n = n_sku + n_recipes
    is_sku = np.arange(n) < n_sku
    resources = list(LINES) + list(TANKS)

    # Relative speeds, then scaled per resource so processing = utilisation x regular hours.
    rel_time = np.empty(n)
    rel_time[:n_sku] = 1 / rng.uniform(150, 400, size=n_sku)  # units per hour on a line
    rel_time[n_sku:] = 1 / rng.uniform(300, 600, size=n_recipes)  # kg per hour in a tank
    recipe_kg = np.bincount(recipe_of, weights=rho * mean_week, minlength=n_recipes)
    volume = np.concatenate([mean_week, recipe_kg])

    resource = np.empty(n, dtype=int)
    resource[:n_sku] = assign_lines(rel_time[:n_sku] * mean_week, len(LINES))
    resource[n_sku:] = len(LINES) + assign_lines(rel_time[n_sku:] * recipe_kg, len(TANKS))
    capacity = np.full(len(resources), HOURS_PER_WEEK)
    process_time = rel_time.copy()
    for k in range(len(resources)):
        on_k = resource == k
        process_time[on_k] *= utilisation * capacity[k] / (rel_time[on_k] @ volume[on_k])

    setup_time = np.empty(n)
    setup_time[:n_sku] = np.round(rng.uniform(1, 3, size=n_sku) * 2) / 2  # changeover, 0.5 h steps
    setup_time[n_sku:] = np.round(rng.uniform(3, 6, size=n_recipes) * 2) / 2  # tank clean-in-place
    scrap = np.concatenate(
        [rng.uniform(100, 300, size=n_sku), rng.uniform(300, 800, size=n_recipes)]
    )
    setup_cost = np.round(CREW_COST * setup_time + scrap)

    kg_cost = np.array(
        [
            BULK_VALUE_SHARE * np.average(unit_cost[g] / rho[g], weights=mean_week[g] * rho[g])
            for g in groups
        ]
    )
    cost = np.concatenate([unit_cost, kg_cost])
    holding_cost = np.round(cost * CARRYING_RATE / 52, 5)
    backlog_cost = np.concatenate([np.round(unit_cost * BACKLOG_RATE, 4), np.zeros(n_recipes)])

    overtime_cost = np.array(
        [OVERTIME_COST["line"]] * len(LINES) + [OVERTIME_COST["tank"]] * len(TANKS)
    )
    return Plant(
        items=names,
        is_sku=is_sku,
        resource=resource,
        resources=resources,
        lead_time=np.where(is_sku, 0, 1),
        bom_parent=np.arange(n_sku),
        bom_child=n_sku + recipe_of,
        bom_qty=rho,
        process_time=process_time,
        setup_time=setup_time,
        setup_cost=setup_cost,
        holding_cost=holding_cost,
        backlog_cost=backlog_cost,
        capacity=capacity,
        max_overtime=np.full(len(resources), MAX_OVERTIME),
        overtime_cost=overtime_cost,
        initial_inventory=np.round(INITIAL_WEEKS * volume),
        mean_demand=np.concatenate([mean_week, np.zeros(n_recipes)]),
        volume_scale=volume_scale,
    )


ITEM_COLUMNS = [
    "item",
    "is_sku",
    "resource",
    "lead_time",
    "process_time",
    "setup_time",
    "setup_cost",
    "holding_cost",
    "backlog_cost",
    "initial_inventory",
    "mean_demand",
]


def save_plant(plant: Plant, out_dir: Path = OUT_DIR) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    items = pd.DataFrame(
        {
            "item": plant.items,
            "is_sku": plant.is_sku,
            "resource": [plant.resources[k] for k in plant.resource],
            "lead_time": plant.lead_time,
            "process_time": plant.process_time.round(12),
            "setup_time": plant.setup_time,
            "setup_cost": plant.setup_cost,
            "holding_cost": plant.holding_cost,
            "backlog_cost": plant.backlog_cost,
            "initial_inventory": plant.initial_inventory,
            "mean_demand": plant.mean_demand,
        }
    )
    items.to_csv(out_dir / "items.csv", index=False)
    pd.DataFrame(
        {
            "parent": [plant.items[i] for i in plant.bom_parent],
            "child": [plant.items[i] for i in plant.bom_child],
            "qty": plant.bom_qty,
        }
    ).to_csv(out_dir / "bom.csv", index=False)
    pd.DataFrame(
        {
            "resource": plant.resources,
            "capacity": plant.capacity,
            "max_overtime": plant.max_overtime,
            "overtime_cost": plant.overtime_cost,
            "volume_scale": plant.volume_scale,
        }
    ).to_csv(out_dir / "resources.csv", index=False)


def load_plant(in_dir: Path = OUT_DIR) -> Plant:
    items = pd.read_csv(in_dir / "items.csv")
    bom = pd.read_csv(in_dir / "bom.csv")
    res = pd.read_csv(in_dir / "resources.csv")
    names = items["item"].astype(str).tolist()
    index = {name: n for n, name in enumerate(names)}
    resources = res["resource"].tolist()
    return Plant(
        items=names,
        is_sku=items["is_sku"].to_numpy(bool),
        resource=items["resource"].map({r: k for k, r in enumerate(resources)}).to_numpy(int),
        resources=resources,
        lead_time=items["lead_time"].to_numpy(int),
        bom_parent=bom["parent"].astype(str).map(index).to_numpy(int),
        bom_child=bom["child"].astype(str).map(index).to_numpy(int),
        bom_qty=bom["qty"].to_numpy(float),
        process_time=items["process_time"].to_numpy(float),
        setup_time=items["setup_time"].to_numpy(float),
        setup_cost=items["setup_cost"].to_numpy(float),
        holding_cost=items["holding_cost"].to_numpy(float),
        backlog_cost=items["backlog_cost"].to_numpy(float),
        capacity=res["capacity"].to_numpy(float),
        max_overtime=res["max_overtime"].to_numpy(float),
        overtime_cost=res["overtime_cost"].to_numpy(float),
        initial_inventory=items["initial_inventory"].to_numpy(float),
        mean_demand=items["mean_demand"].to_numpy(float),
        volume_scale=float(res["volume_scale"].iloc[0]),
    )


def summary(plant: Plant, sales: np.ndarray) -> pd.DataFrame:
    """Per resource: items, utilisation on actual hold-out sales, and setup hours if every item
    on it ran once."""
    util = plant.utilisation(sales)
    peak = plant.load(sales).max(axis=1) / plant.capacity
    rows = []
    for k, name in enumerate(plant.resources):
        on_k = plant.resource == k
        rows.append(
            {
                "resource": name,
                "items": int(on_k.sum()),
                "load_mean": round(float(util[k]), 3),
                "load_peak_week": round(float(peak[k]), 3),
                "setup_hours_all_once": float(plant.setup_time[on_k].sum()),
            }
        )
    return pd.DataFrame(rows)


def external_demand(plant: Plant, weekly: pd.DataFrame) -> np.ndarray:
    """(items, weeks) plant demand from a (week, item) table of M5 units; recipes get zeros."""
    out = np.zeros((plant.n_items, len(weekly)))
    out[plant.skus] = plant.volume_scale * weekly[[plant.items[i] for i in plant.skus]].to_numpy().T
    return out


def main() -> None:
    from lot_sizing.demand import load_sales

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=11)
    args = parser.parse_args()
    plant = generate_plant(pd.read_csv(OUT_DIR / "skus.csv"), seed=args.seed)
    save_plant(plant)
    sales = external_demand(plant, load_sales())
    table = summary(plant, sales)
    Path("results").mkdir(exist_ok=True)
    table.to_csv("results/v2_plant_load.csv", index=False)
    print(table.to_string(index=False))


if __name__ == "__main__":
    main()
