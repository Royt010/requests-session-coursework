"""Draw the annual Session commit counts and the subset touching test paths."""

import argparse
import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=Path("results/annual.csv"))
    parser.add_argument("--out", type=Path, default=Path("results/annual.png"))
    args = parser.parse_args()
    with args.csv.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    years = [int(row["year"]) for row in rows]
    totals = [int(row["session_commits"]) for row in rows]
    with_tests = [int(row["with_tests"]) for row in rows]
    moves = [int(row["path_moves"]) for row in rows]

    fig, ax = plt.subplots(figsize=(7.1, 3.15), layout="constrained")
    x = range(len(years))
    total_bars = ax.bar(
        [index - 0.19 for index in x], [total - move for total, move in zip(totals, moves)],
        width=0.34, label="Session file changes", color="#28577c",
    )
    moved_bars = ax.bar(
        [index - 0.19 for index in x], moves,
        bottom=[total - move for total, move in zip(totals, moves)],
        width=0.34, label="Path move only", color="white", edgecolor="#28577c", hatch="////",
    )
    test_bars = ax.bar(
        [index + 0.19 for index in x], with_tests,
        width=0.34, label="Also touch test paths", color="#b06b36",
    )
    # Label the totals on stacked bars and the separate test subset.
    for bar, move_bar, count in zip(total_bars, moved_bars, totals):
        if count:
            ax.annotate(str(count), (bar.get_x() + bar.get_width() / 2,
                                    bar.get_height() + move_bar.get_height()),
                        xytext=(0, 4), textcoords="offset points", ha="center", fontsize=9)
    ax.bar_label(test_bars, labels=[str(count) if count else "" for count in with_tests],
                 padding=4, fontsize=9)
    ax.set_xticks(list(x), years)
    ax.set_ylabel("Non-merge commits")
    ax.set_yticks(range(max(totals, default=0) + 1))
    ax.set_ylim(0, max(totals, default=0) + 1.55)
    ax.spines[["top", "right"]].set_visible(False)
    ax.set_axisbelow(True)
    ax.grid(axis="y", alpha=0.21)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, 1.14), ncols=3,
              frameon=False, fontsize=9)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.out, dpi=260)
    plt.close(fig)


if __name__ == "__main__":
    main()
