"""Render the published aggregate L4 comparison; no raw responses or health data are read.

Run: uv run --with matplotlib python scripts/plot_serving_comparison.py
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


def main():
    output = Path(__file__).resolve().parents[1] / "docs/delivery/assets"
    output.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(10, 5.8), layout="constrained")
    names = ["Ollama 0.35.1\nQ4_K_M, merged Writer", "vLLM 0.32.0\nBF16, Step 32 LoRA"]
    medians = [8.535, 15.761]
    lower = [8.535 - 8.238, 15.761 - 14.511]
    upper = [8.827 - 8.535, 16.980 - 15.761]
    ax.barh(
        names, medians, xerr=[lower, upper], capsize=6, color=["#176d66", "#536b7c"], height=0.48
    )
    ax.invert_yaxis()
    ax.set_xlim(0, 20)
    ax.set_xlabel("End-to-end question latency (seconds)")
    ax.set_title("Observed serial question latency on one L4", loc="left", pad=22, fontsize=16)
    for index, value in enumerate(medians):
        ax.text(
            value / 2,
            index,
            f"{value:.3f} s",
            color="white",
            va="center",
            ha="center",
            fontsize=13,
            weight="bold",
        )
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.tick_params(axis="y", length=0, pad=12)
    ax.set_axisbelow(True)
    ax.grid(axis="x", alpha=0.18)
    fig.supxlabel(
        "6 measured questions/backend after 2 warmups; whiskers show min–max.\n"
        "Precision, templates and context settings differ. Single-request concurrency.",
        fontsize=10,
    )
    fig.savefig(output / "l4-serving-comparison.png", dpi=180, facecolor="white")
    fig.savefig(
        output / "l4-serving-comparison.svg", facecolor="white", metadata={"Date": "2026-11-26"}
    )
    svg = output / "l4-serving-comparison.svg"
    svg.write_text("\n".join(line.rstrip() for line in svg.read_text().splitlines()) + "\n")
    plt.close(fig)


if __name__ == "__main__":
    main()
