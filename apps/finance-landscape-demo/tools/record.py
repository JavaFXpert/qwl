"""Record real runs of the amplitude-estimation workload on the ideal simulator, one for each preset of the demo's
Price page: the outputs the page replays, and how long the run took. Runs locally and contacts nothing.

    python apps/finance-landscape-demo/tools/record.py apps/finance-landscape-demo/web/data/price.json

The presets are the course notebook's option (section 1.3): an asset worth $100 today and $80 or $130 on the payoff
date, money growing 5% over the period, and a call struck at $100 (the notebook's), $110 (its check), $120 (its "try
one number") or $90 (the low end of its guided range). The workload's inputs are worked out from the option as the
page's model.js works them out (a test holds the two to the same numbers)."""
import json
import math
import os
import pathlib
import subprocess
import sys
import tempfile
import time

EXAMPLES = pathlib.Path(__file__).resolve().parents[3] / "examples"
TODAY = 100
NOTEBOOK = {"down": 80, "up": 130, "rate": 0.05}
PRESETS = [
    ("k100", "The notebook's call, strike $100", {**NOTEBOOK, "strike": 100}),
    ("k110", "Strike $110", {**NOTEBOOK, "strike": 110}),
    ("k120", "Strike $120", {**NOTEBOOK, "strike": 120}),
    ("k90", "Strike $90", {**NOTEBOOK, "strike": 90}),
]
SHOTS = 256
KEEP = ("estimate", "exact", "error", "amplitude", "trace", "ordinary", "monte_carlo", "work")


def inputs(option):
    """The workload's inputs for a call: the risk-neutral weights, each scenario's payoff, the bound and the discount
    (model.js: option())."""
    p = (TODAY * (1 + option["rate"]) - option["down"]) / (option["up"] - option["down"])
    payoffs = [max(option["down"] - option["strike"], 0), max(option["up"] - option["strike"], 0)]
    return {"scenario_qubits": 1, "probabilities": [round(1 - p, 12), round(p, 12)], "payoffs": payoffs,
            "bound": max(40, 10 * math.ceil(max(payoffs) / 10)), "discount": round(1 + option["rate"], 12)}


def record(given):
    sets = [a for k, v in given.items() for a in ("--set", f"{k}={json.dumps(v)}")] + ["--set", f"shots={SHOTS}"]
    with tempfile.TemporaryDirectory() as home:
        start = time.monotonic()
        done = subprocess.run(["qwl", "run", "17-amplitude-estimation.qwl.yaml", *sets, "--json", "-q"], cwd=EXAMPLES,
                              capture_output=True, text=True, env={**os.environ, "QWL_HOME": home,
                                                                   "QWL_STATE_DIR": str(pathlib.Path(home) / "run")})
        seconds = time.monotonic() - start
    if done.returncode != 0:
        sys.exit(done.stderr[-2000:])
    out = json.loads(done.stdout)
    return {k: out[k] for k in KEEP} | {"seconds": round(seconds, 2)}


def main(path):
    found = []
    for key, name, option in PRESETS:
        given = inputs(option)
        run = record(given)
        found.append({"key": key, "name": name, "option": option, "inputs": given, "shots": SHOTS, "ideal": run})
        print(key, round(run["estimate"], 4), round(run["exact"], 4), run["seconds"], "s", flush=True)
    pathlib.Path(path).write_text(json.dumps(found, separators=(",", ":")))
    print("written", path)


if __name__ == "__main__":
    main(sys.argv[1])
