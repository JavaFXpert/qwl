"""Draw the figures of the course in tutorials/ from the numbers printed in its lessons.

    pip install matplotlib
    python tools/make_tutorial_figures.py            # writes tutorials/images/*.svg

The numbers are the ones in the lessons' tables: the documents run on the ideal simulator with seed 7.
If a lesson's numbers change, change them here and run this again.
"""

import math
import pathlib
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

OUT = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parents[1] / "tutorials" / "images"
BLUE, ORANGE = "#257de0", "#f47230"          # two series, checked for colour-blind separation
INK, MUTED, GRID, SURFACE = "#191919", "#666666", "#e6e6e6", "#ffffff"

plt.rcParams.update({
    "font.size": 11, "font.family": "DejaVu Sans", "text.color": INK, "axes.labelcolor": MUTED,
    "axes.edgecolor": GRID, "xtick.color": MUTED, "ytick.color": MUTED, "axes.spines.top": False,
    "axes.spines.right": False, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8,
    "axes.axisbelow": True, "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
    "svg.hashsalt": "qwl-tutorial", "legend.frameon": False,
})

ANGLES = [i * math.pi / 8 for i in range(9)]
ANGLE_TICKS = ([0, math.pi / 4, math.pi / 2, 3 * math.pi / 4, math.pi], ["0", "π/4", "π/2", "3π/4", "π"])
ONES = [0, 26, 120, 291, 481, 699, 843, 954, 1000]                   # lesson 3: shots that gave 1, of 1000


def save(fig, name):
    OUT.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / f"{name}.svg", metadata={"Date": None})
    if len(sys.argv) > 2:                                             # a preview, for looking at
        fig.savefig(pathlib.Path(sys.argv[2]) / f"{name}.png", dpi=110)
    plt.close(fig)


def dial():
    fig, ax = plt.subplots(figsize=(7.2, 4.0), layout="constrained")
    fine = [i * math.pi / 200 for i in range(201)]
    ax.plot(fine, [math.sin(t / 2) ** 2 for t in fine], color=BLUE, linewidth=2, label="Theory")
    ax.plot(ANGLES, [n / 1000 for n in ONES], linestyle="none", marker="o", markersize=8.5, color=ORANGE,
            markeredgecolor=SURFACE, markeredgewidth=2, label="Measured, 1000 shots each")
    ax.annotate("theory", (2.45, math.sin(2.45 / 2) ** 2), xytext=(-52, 8), textcoords="offset points", color=INK)
    ax.annotate("measured", (ANGLES[2], ONES[2] / 1000), xytext=(12, -10), textcoords="offset points", color=INK)
    ax.set_xticks(*ANGLE_TICKS)
    ax.set_ylim(-0.04, 1.04)
    ax.set_xlabel("Angle of the RY gate")
    ax.set_ylabel("Fraction of shots that gave 1")
    ax.legend(loc="upper left")
    save(fig, "dial")


def two_questions():
    z = [math.cos(t) for t in ANGLES]
    x = [math.sin(t) for t in ANGLES]
    fig, (left, right) = plt.subplots(1, 2, figsize=(9.6, 4.0), layout="constrained", width_ratios=[1.05, 1])
    for values, colour, name, at in ((z, BLUE, "⟨Z⟩", (ANGLES[7], z[7])), (x, ORANGE, "⟨X⟩", (ANGLES[6], x[6]))):
        left.plot(ANGLES, values, color=colour, linewidth=2, marker="o", markersize=8.5, markeredgecolor=SURFACE,
                  markeredgewidth=2, label=name)
        left.annotate(name, at, xytext=(10, 6), textcoords="offset points", color=INK)
    left.axhline(0, color=MUTED, linewidth=0.8)
    left.set_xticks(*ANGLE_TICKS)
    left.set_ylim(-1.12, 1.12)
    left.set_xlabel("Angle of the RY gate")
    left.set_ylabel("Average answer")
    left.legend(loc="lower left")

    ring = [i * math.pi / 100 for i in range(201)]
    right.plot([math.cos(t) for t in ring], [math.sin(t) for t in ring], color=MUTED, linewidth=1)
    right.plot(x, z, linestyle="none", marker="o", markersize=8.5, color=BLUE, markeredgecolor=SURFACE, markeredgewidth=2)
    for label, i, offset in (("angle 0: sure about Z", 0, (12, 9)), ("π/2: sure about X", 4, (13, -4)),
                             ("π: sure about Z again", 8, (12, -17))):
        right.annotate(label, (x[i], z[i]), xytext=offset, textcoords="offset points", color=INK)
    right.axhline(0, color=GRID, linewidth=0.8)
    right.axvline(0, color=GRID, linewidth=0.8)
    right.set_aspect("equal")
    right.set_xlim(-1.25, 2.75)
    right.set_ylim(-1.32, 1.32)
    right.set_xticks([-1, 0, 1])
    right.set_yticks([-1, 0, 1])
    right.grid(False)
    right.set_xlabel("⟨X⟩")
    right.set_ylabel("⟨Z⟩")
    save(fig, "two-questions")


def second_question():
    panels = (("Bell pair", {"00": 489, "11": 511}), ("A pair that is always 00", {"00": 258, "01": 240, "10": 254, "11": 248}),
              ("A pair that is always 11", {"00": 258, "01": 264, "10": 264, "11": 214}))
    fig, axes = plt.subplots(1, 3, figsize=(9.6, 3.4), layout="constrained", sharey=True)
    for ax, (title, counts) in zip(axes, panels):
        answers = ["00", "01", "10", "11"]
        ax.bar(answers, [counts.get(a, 0) for a in answers], width=0.62, color=BLUE)
        ax.set_title(title, fontsize=11, color=INK, loc="left")
        ax.grid(axis="x", visible=False)
        ax.set_ylim(0, 560)
    axes[0].set_ylabel("Shots, of 1000")
    fig.supxlabel("Answer, after an H gate on each qubit", color=MUTED, fontsize=11)
    save(fig, "second-question")


def ghz_growth():
    qubits = [2, 3, 4, 5]
    right = [968, 851, 838, 793]                                      # lesson 9: all zeros or all ones, of 1000
    fig, ax = plt.subplots(figsize=(7.2, 4.0), layout="constrained")
    ax.plot(qubits, [100] * 4, color=BLUE, linewidth=2, marker="o", markersize=8.5, markeredgecolor=SURFACE,
            markeredgewidth=2, label="Ideal simulator")
    ax.plot(qubits, [n / 10 for n in right], color=ORANGE, linewidth=2, marker="o", markersize=8.5,
            markeredgecolor=SURFACE, markeredgewidth=2, label="Simulated device")
    ax.annotate("ideal simulator", (4, 100), xytext=(-40, -17), textcoords="offset points", color=INK)
    ax.annotate("simulated device", (4, 83.8), xytext=(-40, -19), textcoords="offset points", color=INK)
    ax.set_xticks(qubits)
    ax.set_ylim(0, 106)
    ax.set_xlabel("Qubits in the GHZ state")
    ax.set_ylabel("Shots with the right answer (%)")
    ax.legend(loc="lower left")
    save(fig, "ghz-growth")


def search_rounds():
    found = [762, 948, 311]                                           # lesson 12: shots that gave 111, of 1000
    fig, ax = plt.subplots(figsize=(6.2, 3.8), layout="constrained")
    ax.bar(["1 round", "2 rounds", "3 rounds"], found, width=0.55, color=BLUE)
    for i, n in enumerate(found):
        ax.annotate(str(n), (i, n), xytext=(0, 5), textcoords="offset points", ha="center", color=INK)
    ax.grid(axis="x", visible=False)
    ax.set_ylim(0, 1080)
    ax.set_ylabel("Shots that found the answer, of 1000")
    save(fig, "search-rounds")


def mitigation():
    names = ["⟨ZZI⟩", "⟨IZZ⟩", "⟨XXX⟩"]
    plain = [0.792, 0.927, 0.710]                                     # lesson 14
    mitigated, errors = [0.995, 1.003, 0.942], [0.015, 0.007, 0.019]
    fig, ax = plt.subplots(figsize=(7.2, 4.0), layout="constrained")
    width = 0.34
    ax.bar([i - width / 2 - 0.02 for i in range(3)], plain, width=width, color=BLUE, label="No mitigation")
    ax.bar([i + width / 2 + 0.02 for i in range(3)], mitigated, width=width, color=ORANGE, label="Mitigated",
           yerr=errors, error_kw={"ecolor": INK, "elinewidth": 1.2, "capsize": 3})
    ax.axhline(1, color=MUTED, linewidth=1, linestyle=(0, (4, 3)))
    ax.text(-0.56, 1.035, "true value", color=INK, ha="left", va="bottom")
    ax.set_xticks(range(3), names)
    ax.grid(axis="x", visible=False)
    ax.set_ylim(0, 1.34)
    ax.set_yticks([0, 0.2, 0.4, 0.6, 0.8, 1.0])
    ax.set_ylabel("Average")
    ax.legend(loc="upper left", ncols=2)
    save(fig, "mitigation")


def chain_16():
    rows = [("Random arrangements", -15.13), ("Simulated ibm_kingston", -17.1862), ("Ideal simulator", -17.2036),
            ("Real ibm_kingston", -17.2114)]                           # lesson 17
    exact = -17.2947
    fig, ax = plt.subplots(figsize=(7.6, 3.2), layout="constrained")
    ax.axvline(exact, color=MUTED, linewidth=1, linestyle=(0, (4, 3)))
    ax.annotate("exact  −17.29", (exact, 3.62), xytext=(6, 0), textcoords="offset points", color=INK, va="center")
    for i, (name, energy) in enumerate(rows):
        ax.plot([energy], [i], linestyle="none", marker="o", markersize=9.5, color=BLUE, markeredgecolor=SURFACE,
                markeredgewidth=2)
        ax.annotate(f"{energy:.2f}".replace("-", "−"), (energy, i), xytext=(10, 0), textcoords="offset points",
                    va="center", color=INK)
    ax.set_yticks(range(len(rows)), [name for name, _ in rows])
    ax.tick_params(axis="y", colors=INK, length=0)
    ax.set_ylim(-0.6, 3.95)
    ax.set_xlim(-17.6, -14.6)
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("Energy found for 16 magnets (lower is better)")
    save(fig, "chain-16")


if __name__ == "__main__":
    dial()
    two_questions()
    second_question()
    ghz_growth()
    search_rounds()
    mitigation()
    chain_16()
    print("wrote", ", ".join(sorted(p.name for p in OUT.glob("*.svg"))))
