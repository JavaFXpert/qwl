"""Set the expectations of examples/16-portfolio-selection.qwl.yaml from noisy simulations, against random guessing.

    python tools/calibrate_portfolio_selection.py [--menus 3] [--simulators FakeKingston,FakeFez]

For each number of assets from 4 to 10 and a few random menus (within the demo's bounds), the workload is run with
QWL on fake IBM machines (their noise models, on this computer) and on the ideal simulator. The same menus are then
"solved" by random guessing with the same number of shots, many times over. An expectation's threshold has to sit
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
WORKLOAD = ROOT / "examples" / "16-portfolio-selection.qwl.yaml"
sys.path.insert(0, str(ROOT / "examples"))
from lib import portfolio_selection as ps  # noqa: E402

METRICS = ("beats_guessing", "front_coverage", "on_front")


def menu(rng, assets):
    """A random menu inside the demo's bounds: profit 0.5 to 15, responses -10 to 10, own risk 0.5 to 10."""
    return [[round(float(rng.uniform(0.5, 15)), 1), round(float(rng.uniform(-10, 10)), 1),
             round(float(rng.uniform(-10, 10)), 1), round(float(rng.uniform(0.5, 10)), 1)] for _ in range(assets)]


def run(assets, rows, simulator, home):
    sets = ["--set", f"assets={assets}", "--set", f"menu={json.dumps(rows)}"]
    done = subprocess.run(["qwl", "run", str(WORKLOAD), "--simulator", simulator, "--json", "-q", *sets],
                          capture_output=True, text=True, cwd=home, env={**os.environ, "QWL_HOME": str(home)})
    if done.returncode != 0:
        sys.exit(done.stderr[-3000:])
    return json.loads(done.stdout)


def guessing(assets, rows, shots, trials, rng):
    """The metrics of random guessing: the same number of shots per weight, drawn uniformly."""
    training = ps.train(assets, rows)
    found = {m: [] for m in METRICS}

    class Drawn:                                  # what choose() reads of the sampler's BitArray
        def __init__(self, draws):
            self.draws, self.shape = draws, (len(draws),)

        def get_bitstrings(self, w):
            return [format(int(i), f"0{assets}b") for i in self.draws[w]]

    for _ in range(trials):
        draws = rng.integers(0, 2 ** assets, size=(len(training["weights"]), shots))
        result = ps.choose(Drawn(draws), assets, rows, training)
        for m in METRICS:
            found[m].append(result[m])
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--menus", type=int, default=3, help="random menus per number of assets (default 3)")
    parser.add_argument("--simulators", default="FakeKingston,FakeFez")
    parser.add_argument("--trials", type=int, default=200, help="random-guessing trials per menu (default 200)")
    args = parser.parse_args()
    rng = np.random.default_rng(2609)
    simulators = ["ideal", *args.simulators.split(",")]
    table = []
    with tempfile.TemporaryDirectory() as home:
        for assets in range(4, 11):
            menus = [menu(rng, assets) for _ in range(args.menus)]
            if assets == 10:
                menus[0] = json.loads(json.dumps(ps_default()))
            for rows in menus:
                row = {"assets": assets, "guessing": guessing(assets, rows, 16, args.trials, rng)}
                for sim in simulators:
                    out = run(assets, rows, sim, pathlib.Path(home))
                    row[sim] = {m: out[m] for m in METRICS}
                table.append(row)
                print(assets, {s: {m: round(row[s][m], 3) for m in METRICS} for s in simulators},
                      {m: round(float(np.quantile(row["guessing"][m], 0.99)), 3) for m in METRICS}, flush=True)
    print("\nOver all menus:")
    for m in METRICS:
        lows = {s: min(r[s][m] for r in table) for s in simulators}
        chance = max(float(np.quantile(r["guessing"][m], 0.99)) for r in table)
        print(f"  {m}: lowest {', '.join(f'{s} {v:.3f}' for s, v in lows.items())}; "
              f"random guessing's 99th percentile, at its highest: {chance:.3f}")


def ps_default():
    import yaml

    return yaml.safe_load(WORKLOAD.read_text())["inputs"]["menu"]["default"]


if __name__ == "__main__":
    main()
