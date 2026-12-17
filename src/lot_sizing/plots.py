"""Figures for the README."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

COLORS = {
    "Planner (POQ + repair)": "#8a8f98",
    "MILP": "#2a6fdb",
    "MRP + CRP": "#8a8f98",  # v2 names: same colours for "today" and "the model"
    "MIP (R&F + F&O)": "#2a6fdb",
}
INK, MUTED, GRID = "#1f2328", "#59636e", "#e6e8eb"


def _style(ax) -> None:
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRID)
    ax.tick_params(colors=MUTED, labelsize=9)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def plot_frontier(
    df: pd.DataFrame,
    path: Path,
    title: str = "The MILP plan is cheaper and calmer at every frozen window (F weeks)",
    ylabel: str = "Cost over 52 weeks ($K)",
) -> None:
    """Cost against plan nervousness, one line per policy, points labelled by frozen weeks."""
    fig, ax = plt.subplots(figsize=(7, 4.2), dpi=150)
    for policy, part in df.groupby("policy", sort=False):
        part = part.sort_values("frozen_weeks")
        x, y = part["near_nervousness"] * 100, part["total_cost"] / 1000
        ax.plot(
            x,
            y,
            color=COLORS[policy],
            linewidth=2,
            marker="o",
            markersize=7,
            markeredgecolor="white",
            markeredgewidth=1.5,
        )
        for xi, yi, f in zip(x, y, part["frozen_weeks"], strict=True):
            ax.annotate(
                f"F={f}",
                (xi, yi),
                xytext=(6, 6),
                textcoords="offset points",
                fontsize=8,
                color=MUTED,
            )
        ax.annotate(
            policy,
            (x.iloc[-1], y.iloc[-1]),
            xytext=(6, -14),
            textcoords="offset points",
            fontsize=9,
            color=INK,
            weight="bold",
        )
    ax.set_xlabel(
        "Schedule changes: setups in the next 4 weeks that differ from last week's plan (%)",
        color=MUTED,
        fontsize=9,
    )
    ax.set_ylabel(ylabel, color=MUTED, fontsize=9)
    ax.set_title(
        title,
        loc="left",
        fontsize=10,
        color=INK,
    )
    _style(ax)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def plot_breakdown(df: pd.DataFrame, path: Path) -> None:
    """Horizontal stacked bars of cost by component, one bar per policy."""
    parts = [
        ("setup_cost", "Changeovers", "#2a6fdb"),
        ("holding_cost", "Holding", "#7fb0f0"),
        ("overtime_cost", "Overtime", "#e5a23b"),
        ("backlog_cost", "Late delivery", "#c94f4f"),
    ]
    parts = [p for p in parts if df[p[0]].sum() > 1.0]  # no empty legend entries
    fig, ax = plt.subplots(figsize=(7, 2.6), dpi=150)
    policies = list(df["policy"])
    for row, policy in enumerate(policies):
        left = 0.0
        rec = df[df["policy"] == policy].iloc[0]
        for col, label, color in parts:
            width = rec[col] / 1000
            ax.barh(
                row,
                width,
                left=left,
                color=color,
                edgecolor="white",
                linewidth=2,
                label=label if row == 0 else None,
                height=0.55,
            )
            left += width
        ax.annotate(
            f"${left:.0f}K",
            (left, row),
            xytext=(6, 0),
            textcoords="offset points",
            va="center",
            fontsize=9,
            color=INK,
        )
    ax.set_yticks(range(len(policies)), policies)
    ax.invert_yaxis()
    ax.set_xlabel("Cost over 52 weeks ($K)", color=MUTED, fontsize=9)
    ax.legend(ncols=4, frameon=False, fontsize=8, loc="lower left", bbox_to_anchor=(0, 1.0))
    _style(ax)
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def plot_scenarios(df: pd.DataFrame, path: Path) -> None:
    """Cost per scenario, MRP and MIP side by side (horizontal bars), saving labelled."""
    scenarios = list(dict.fromkeys(df["scenario"]))
    policies = ["MRP + CRP", "MIP (R&F + F&O)"]
    fig, ax = plt.subplots(figsize=(7, 4.0), dpi=150)
    height = 0.36
    for n, policy in enumerate(policies):
        part = df[df["policy"] == policy].set_index("scenario").loc[scenarios]
        rows = [i + (n - 0.5) * (height + 0.04) for i in range(len(scenarios))]
        ax.barh(rows, part["total"] / 1000, height=height, color=COLORS[policy], label=policy)
        for r, v in zip(rows, part["total"] / 1000, strict=True):
            ax.annotate(
                f"${v:,.0f}K",
                (v, r),
                xytext=(4, 0),
                textcoords="offset points",
                va="center",
                fontsize=8,
                color=MUTED,
            )
    saving = df.drop_duplicates("scenario").set_index("scenario").loc[scenarios, "mip_saving"]
    labels = [f"{s}\nMIP −{v:.0%}" for s, v in saving.items()]
    ax.set_yticks(range(len(scenarios)), labels, fontsize=9, color=INK)
    ax.invert_yaxis()
    ax.set_xlabel("Cost over 51 weeks ($K), 1 frozen week", color=MUTED, fontsize=9)
    ax.legend(ncols=2, frameon=False, fontsize=8, loc="lower left", bbox_to_anchor=(0, 1.0))
    _style(ax)
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
