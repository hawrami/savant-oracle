"""Charts from results/scores.json: static SVG and PNG, for the README and the video."""
from __future__ import annotations

import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyBboxPatch  # noqa: E402

from common import RESULTS, questions  # noqa: E402
from score import LABEL, mean  # noqa: E402

INK, INK2, GRID, SURFACE = "#191919", "#666666", "#e4e4e4", "#ffffff"
COLOR = {"full": "#257de0", "rag": "#f47230", "grep-agent": "#00b894", "rag500": "#6a4ce2", "savant-grep": "#b5307a"}
NAME = {"full": "FULL: whole repository in one Savant request", "rag": "RAG-128K: hybrid retrieval, same model and prompts",
        "rag500": "RAG-500K: the same retrieval with a larger budget", "savant-grep": "SAVANT-GREP: same model with search tools, 128K window, many rounds",
        "grep-agent": "Claude Code (Opus 5.5) with grep, on a random subset of the questions"}
plt.rcParams.update({"font.family": "DejaVu Sans", "text.color": INK, "axes.labelcolor": INK2, "svg.fonttype": "none"})


def bars(ax, groups, conds, data, notes=None, unit="%", top=100):
    """Grouped horizontal bars, value at the tip, rounded data end."""
    h, gap = (0.24, 0.04) if len(conds) < 4 else (0.185, 0.03)
    for gi, g in enumerate(groups):
        for ci, c in enumerate(conds):
            v = data[c][gi]
            y = gi + (ci - (len(conds) - 1) / 2) * (h + gap)
            if v is None:
                continue
            if v > 1.5:
                ax.add_patch(FancyBboxPatch((0, y - h / 2), v, h, boxstyle=f"round,pad=0,rounding_size={top * 0.007}",
                                            mutation_aspect=h / (top * 0.028), fc=COLOR[c], ec="none"))
                ax.add_patch(plt.Rectangle((0, y - h / 2), v / 2, h, fc=COLOR[c], ec="none"))
            ax.text(v + top * 0.012, y, f"{v:.0f}{unit}{(notes or {}).get((c, gi), '')}", va="center", ha="left", fontsize=9, color=INK)
    ax.set_ylim(len(groups) - 0.5, -0.5)
    ax.set_xlim(0, top * (1.2 if notes else 1.1))
    ax.set_yticks(range(len(groups)), groups, fontsize=10)
    ax.tick_params(length=0, colors=INK2)
    for t in ax.get_yticklabels():
        t.set_color(INK)
    ax.xaxis.grid(True, color=GRID, lw=1)
    ax.set_axisbelow(True)
    for s in ax.spines.values():
        s.set_visible(False)


def figure(groups, conds, data, title, sub, name, xlabel, notes=None):
    fig, ax = plt.subplots(figsize=(9, 1.75 + 0.3 * len(groups) * len(conds)), facecolor=SURFACE)
    bars(ax, groups, conds, data, notes)
    ax.set_xticks([0, 25, 50, 75, 100], ["0%", "25%", "50%", "75%", "100%"], fontsize=9)
    ax.set_xlabel(xlabel, fontsize=9)
    H = fig.get_figheight()
    fig.text(0.02, 1 - 0.28 / H, title, fontsize=13, fontweight="bold", va="center")
    fig.text(0.02, 1 - 0.55 / H, sub, fontsize=9, color=INK2, va="center")
    fig.legend([plt.Rectangle((0, 0), 1, 1, fc=COLOR[c]) for c in conds], [NAME[c] for c in conds], loc="lower left", ncols=1,
               bbox_to_anchor=(0.01, 0.0), frameon=False, fontsize=9, handlelength=1, handleheight=1)
    fig.subplots_adjust(left=0.23, right=0.97, top=1 - 0.8 / H, bottom=(0.62 + 0.2 * len(conds)) / H)
    for ext in ("svg", "png"):
        fig.savefig(RESULTS / f"{name}.{ext}", dpi=200, facecolor=SURFACE)
    plt.close(fig)


def coverage(ret):
    """Share of the true locations that retrieval puts in front of the model, by budget."""
    b = [int(x) for x in next(iter(ret.values()))]
    lines = [("Whole-repo sets, dbt-adapters (7)", "W", "#008a17"), ("Whole-repo sets, lazygit (12)", "C", "#ee7fac"),
             ("References, impact, trace (22)", "RIT", "#666666")]
    fig, ax = plt.subplots(figsize=(9, 4.4), facecolor=SURFACE)
    ends = []
    for lab, kinds, col in lines:
        rows = [v for k, v in ret.items() if k[0] in kinds]
        if rows:
            y = [100 * mean([r[str(x)] for r in rows]) for x in b]
            ax.plot(range(len(b)), y, color=col, lw=2, marker="o", ms=8, mec=SURFACE, mew=2, label=lab)
            i = b.index(128_000)
            ax.annotate(f"{y[i]:.0f}%", (i, y[i]), xytext=(0, -16 if kinds == "RIT" else 9), textcoords="offset points", ha="center", fontsize=9, color=INK)
            ends.append((y[-1], lab))
    ax.set_xticks(range(len(b)), [f"{x // 1000}K" if x < 1_000_000 else "1M" for x in b], fontsize=9)
    ax.set_yticks([0, 25, 50, 75, 100], ["0%", "25%", "50%", "75%", "100%"], fontsize=9)
    ax.set_ylim(0, 108)
    ax.set_xlabel("Tokens of retrieved code", fontsize=9)
    ax.yaxis.grid(True, color=GRID, lw=1)
    ax.set_axisbelow(True)
    ax.tick_params(length=0, colors=INK2)
    for sp in ax.spines.values():
        sp.set_visible(False)
    fig.text(0.02, 0.945, "How much of the answer does retrieval put in front of the model?", fontsize=13, fontweight="bold", va="center")
    fig.text(0.02, 0.885, "Share of true locations inside the retrieved text. Measured without a model writing an answer.", fontsize=9, color=INK2, va="center")
    fig.legend(loc="lower left", bbox_to_anchor=(0.01, 0.0), frameon=False, fontsize=9, ncols=3)
    fig.subplots_adjust(left=0.07, right=0.97, top=0.83, bottom=0.21)
    for ext in ("svg", "png"):
        fig.savefig(RESULTS / f"coverage.{ext}", dpi=200, facecolor=SURFACE)
    plt.close(fig)


def main():
    s = json.loads((RESULTS / "scores.json").read_text())["per_question"]
    qs = {q["id"]: q for q in questions()}
    grep = s.get("grep-agent", {})
    first = [i for i in qs if i[0] != "C" and i in s["full"] and i in s["rag"]]
    groups, data, notes = [], {"full": [], "rag": [], "grep-agent": []}, {}
    for t, lab in [*LABEL.items(), (None, "All questions")]:
        ids = [i for i in first if t is None or qs[i]["type"] == t]
        if not ids:
            continue
        g = [i for i in ids if i in grep]
        for c, use in (("full", ids), ("rag", ids), ("grep-agent", g)):
            data[c].append(100 * mean([s[c][i]["recall"] for i in use]) if use else None)
        notes[("grep-agent", len(groups))] = f"  ({len(g)} of {len(ids)})"
        groups.append(f"{lab} ({len(ids)})")
    figure(groups, ["full", "rag", "grep-agent"], data, "Share of true locations found, by type of question",
           f"{len(first)} questions on dbt-labs/dbt-adapters (2.2M tokens). Ground truth from static analysis, not from a model.", "recall", "Mean recall per question", notes)
    conds = [c for c in ("full", "savant-grep", "rag", "rag500") if c in s]
    groups, data = [], {c: [] for c in conds}
    for pre, lab in (("W", "dbt-adapters\nPython and SQL"), ("C", "lazygit\nGo, confirmation set")):
        ids = [i for i in qs if i[0] == pre and all(i in s[c] for c in conds)]
        if ids:
            groups.append(f"{lab} ({len(ids)})")
            for c in conds:
                data[c].append(100 * mean([s[c][i]["recall"] for i in ids]))
    if groups:
        figure(groups, conds, data, "Whole-repository sets: share of true locations found", "Questions of the form \"which X have no Y\"" + (", on two repositories" if len(groups) > 1 else ""),
               "whole_repo", "Mean recall per question")
    if (RESULTS / "retrieval.json").exists():
        coverage(json.loads((RESULTS / "retrieval.json").read_text()))


if __name__ == "__main__":
    main()
