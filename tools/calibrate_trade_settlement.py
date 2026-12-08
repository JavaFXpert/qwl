"""Set the expectations of examples/19-trade-settlement.qwl.yaml from noisy simulations, against random guessing.

    python tools/calibrate_trade_settlement.py [--ledgers 3] [--simulators FakeKingston,FakeFez]

For each number of trades from 3 to 8 and a few random ledgers (within the demo's bounds), the workload is run with
QWL on fake IBM machines (their noise models, on this computer) and on the ideal simulator. The same ledgers are then
"settled" by random guessing with the same number of shots, many times over. An expectation's threshold has to sit
above what random guessing reaches and below what the noisy runs reach. Contacts nothing: run it with the IBM
variables unset (env -u QISKIT_IBM_TOKEN -u QISKIT_IBM_INSTANCE).
"""

import argparse
import json
import os
import pathlib
import subprocess
import sys
import tempfile

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
WORKLOAD = ROOT / "examples" / "19-trade-settlement.qwl.yaml"
sys.path.insert(0, str(ROOT / "examples"))
from lib import trade_settlement as ts  # noqa: E402

SHOTS = 32
METRICS = ("beats_guessing", "feasible_margin", "found_best")


def ledger(rng, trades):
    """A random ledger inside the demo's bounds: 2 to 4 accounts of $0 to $100 and 0 to 2 shares; trades of $10 to
    $100 for one share, priorities 1 to 20. Ledgers where nothing but the empty batch settles are drawn again."""
    while True:
        n = int(rng.integers(2, 5))
        accounts = [[int(rng.integers(0, 11)) * 10, int(rng.integers(0, 3))] for _ in range(n)]
        rows = []
        for _ in range(trades):
            buyer, seller = (int(a) for a in rng.choice(n, 2, replace=False))
            rows.append([buyer, seller, int(rng.integers(1, 11)) * 10, 1, int(rng.integers(1, 21))])
        opening, moves, _ = ts.model(accounts, rows)
        if ts.feasible(opening, moves, ts.batches(trades)).sum() > 1:
            return accounts, rows


def metrics(out):
    return {"beats_guessing": out["beats_guessing"], "feasible_margin": out["feasible_share"] - out["feasible_by_chance"],
            "found_best": float(out["found_best"])}


def run(accounts, rows, simulator, home):
    sets = ["--set", f"trade_count={len(rows)}", "--set", f"accounts={json.dumps(accounts)}",
            "--set", f"trades={json.dumps(rows)}", "--set", f"shots={SHOTS}"]
    done = subprocess.run(["qwl", "run", str(WORKLOAD), "--simulator", simulator, "--json", "-q", *sets],
                          capture_output=True, text=True, cwd=home, env={**os.environ, "QWL_HOME": str(home)})
    if done.returncode != 0:
        sys.exit(done.stderr[-3000:])
    return metrics(json.loads(done.stdout))


def guessing(accounts, rows, trials, rng):
    """The metrics of random guessing: the same number of shots per strength, drawn uniformly."""
    training = ts.train(accounts, rows)
    n = len(rows)
    found = {m: [] for m in METRICS}

    class Drawn:                                  # what choose() reads of the sampler's BitArray
        def __init__(self, draws):
            self.draws, self.shape = draws, (len(draws),)

        def get_bitstrings(self, k):
            return [format(int(i), f"0{n}b") for i in self.draws[k]]

    for _ in range(trials):
        draws = rng.integers(0, 2 ** n, size=(len(training["strengths"]), SHOTS))
        for m, v in metrics(ts.choose(Drawn(draws), accounts, rows, training)).items():
            found[m].append(v)
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ledgers", type=int, default=3, help="random ledgers per number of trades (default 3)")
    parser.add_argument("--simulators", default="FakeKingston,FakeFez")
    parser.add_argument("--trials", type=int, default=200, help="random-guessing trials per ledger (default 200)")
    args = parser.parse_args()
    rng = np.random.default_rng(1902)
    simulators = ["ideal", *args.simulators.split(",")]
    notebook = ([[40, 0], [10, 1], [0, 1]], [[0, 1, 40, 1, 8], [1, 2, 30, 1, 7], [2, 0, 20, 1, 6], [0, 2, 70, 1, 20]])
    table = []
    with tempfile.TemporaryDirectory() as home:
        for trades in range(3, 9):
            ledgers = [ledger(rng, trades) for _ in range(args.ledgers)]
            if trades == 4:
                ledgers[0] = notebook
            for accounts, rows in ledgers:
                row = {"trades": trades, "guessing": guessing(accounts, rows, args.trials, rng)}
                for sim in simulators:
                    row[sim] = run(accounts, rows, sim, pathlib.Path(home))
                table.append(row)
                print(trades, {s: {m: round(row[s][m], 3) for m in METRICS} for s in simulators},
                      {m: round(float(np.quantile(row["guessing"][m], 0.99)), 3) for m in METRICS}, flush=True)
    print("\nOver all ledgers:")
    for m in METRICS:
        lows = {s: min(r[s][m] for r in table) for s in simulators}
        mean = {s: float(np.mean([r[s][m] for r in table])) for s in simulators}
        chance = max(float(np.quantile(r["guessing"][m], 0.99)) for r in table)
        chance_mean = float(np.mean([np.mean(r["guessing"][m]) for r in table]))
        print(f"  {m}: lowest {', '.join(f'{s} {v:.3f}' for s, v in lows.items())}; mean "
              f"{', '.join(f'{s} {v:.3f}' for s, v in mean.items())}; random guessing's 99th percentile, at its "
              f"highest: {chance:.3f}, its mean {chance_mean:.3f}")


if __name__ == "__main__":
    main()
