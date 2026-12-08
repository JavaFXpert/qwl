"""Set the expectations of examples/20-portfolio-allocation.qwl.yaml from noisy simulations, against random guessing.

    python tools/calibrate_portfolio_allocation.py [--random 4] [--simulators FakeKingston,FakeFez]

The notebook's eight cases and a few random ones (menus and rules within the demo's bounds) are run with QWL on fake
IBM machines (their noise models, on this computer) and on the ideal simulator. The same cases are then "solved" by
random guessing with the same number of shots per circuit, many times over. An expectation's threshold has to sit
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
WORKLOAD = ROOT / "examples" / "20-portfolio-allocation.qwl.yaml"
sys.path.insert(0, str(ROOT / "examples"))
from lib import portfolio_allocation as pa  # noqa: E402

SHOTS = 1024
METRICS = ("beats_guessing", "budget_margin")


def case(rng):
    """A random case inside the demo's bounds: profits $0.5 to $15, responses -10 to 10, own risk $0.5 to $10; a
    sector cap, rebalancing with fees up to 10% and $5, either risk model, a limit of $5 to $40 or none."""
    menu = [[round(float(rng.uniform(0.5, 15)), 1), round(float(rng.uniform(-10, 10)), 1),
             round(float(rng.uniform(-10, 10)), 1), round(float(rng.uniform(0.5, 10)), 1)] for _ in range(pa.ASSETS)]
    rebalance = bool(rng.integers(0, 2))
    rules = {"sector_cap": int(rng.integers(1, 7)), "rebalance": rebalance,
             "fee_rate": round(float(rng.uniform(0, 0.1)), 3) if rebalance else 0.0,
             "fixed_fee": round(float(rng.uniform(0, 5)), 2) if rebalance else 0.0,
             "risk_model": str(rng.choice(["gaussian", "scenario"])), "limit_risk": bool(rng.integers(0, 2)),
             "cvar_limit": round(float(rng.uniform(5, 40)), 1)}
    return menu, rules


def metrics(out):
    return {"beats_guessing": out["beats_guessing"], "budget_margin": out["budget_share"] - out["budget_by_chance"]}


def run(menu, rules, simulator, home):
    sets = ["--set", f"menu={json.dumps(menu)}", "--set", f"shots={SHOTS}"]
    for key, value in rules.items():
        sets += ["--set", f"{key}={json.dumps(value)}"]
    done = subprocess.run(["qwl", "run", str(WORKLOAD), "--simulator", simulator, "--json", "-q", *sets],
                          capture_output=True, text=True, cwd=home, env={**os.environ, "QWL_HOME": str(home)})
    if done.returncode != 0:
        sys.exit(done.stderr[-3000:])
    return metrics(json.loads(done.stdout))


def guessing(menu, rules, trials, rng):
    """The metrics of random guessing: the same number of shots per circuit, drawn uniformly."""
    training = pa.train(menu, **rules)
    found = {m: [] for m in METRICS}

    class Drawn:                                  # what compare() reads of the sampler's BitArray
        def __init__(self, draws):
            self.draws, self.shape = draws, (len(draws),)

        def get_bitstrings(self, c):
            return [format(int(i), f"0{pa.QUBITS}b") for i in self.draws[c]]

    for _ in range(trials):
        draws = rng.integers(0, pa.HOLDINGS, size=(len(training["circuits"]), SHOTS))
        for m, v in metrics(pa.compare(Drawn(draws), menu, training, **rules)).items():
            found[m].append(v)
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--random", type=int, default=4, help="random cases beside the notebook's eight (default 4)")
    parser.add_argument("--simulators", default="FakeKingston,FakeFez")
    parser.add_argument("--trials", type=int, default=100, help="random-guessing trials per case (default 100)")
    args = parser.parse_args()
    rng = np.random.default_rng(2003)
    simulators = ["ideal", *args.simulators.split(",")]
    cases = [(name, pa.MENU, rules) for name, rules in pa.CASES.items()]
    cases += [(f"random {n + 1}", *case(rng)) for n in range(args.random)]
    table = []
    with tempfile.TemporaryDirectory() as home:
        for name, menu, rules in cases:
            row = {"case": name, "guessing": guessing(menu, rules, args.trials, rng)}
            for sim in simulators:
                row[sim] = run(menu, rules, sim, pathlib.Path(home))
            table.append(row)
            print(name, {s: {m: round(row[s][m], 3) for m in METRICS} for s in simulators},
                  {m: round(float(np.quantile(row["guessing"][m], 0.99)), 3) for m in METRICS}, flush=True)
    print("\nOver all cases:")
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
