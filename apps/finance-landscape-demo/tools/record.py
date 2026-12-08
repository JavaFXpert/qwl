"""Record real runs of the amplitude-estimation workload on the ideal simulator, one for each preset of the demo's
estimation pages: the outputs a page replays, and how long the run took. Runs locally and contacts nothing.

    python apps/finance-landscape-demo/tools/record.py apps/finance-landscape-demo/web/data            both pages
    python apps/finance-landscape-demo/tools/record.py apps/finance-landscape-demo/web/data risk       one of them

Price (the course notebook's section 1.3): an asset worth $100 today and $80 or $130 on the payoff date, money growing
5% over the period, and a call struck at $100 (the notebook's), $110 (its check), $120 (its "try one number") or $90
(the low end of its guided range).

Risk (its section 1.4): two loans of $100, each defaulting with probability 10%, losing 40% and 60% when they do, the
chance of losing more than $80 at a dependence of 0 and 0.8 (the notebook's) and 1 (its "also try 1"), and the
expected loss at 0.8.

The workload's inputs are worked out from a page's model as the page's model.js and the demo's server work them out
(tests hold the three to the same numbers)."""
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
SHOTS = 256
KEEP = ("estimate", "exact", "error", "amplitude", "trace", "ordinary", "monte_carlo", "work")

NOTEBOOK_OPTION = {"down": 80, "up": 130, "rate": 0.05}
PRICE_PRESETS = [
    ("k100", "The notebook's call, strike $100", {**NOTEBOOK_OPTION, "strike": 100}),
    ("k110", "Strike $110", {**NOTEBOOK_OPTION, "strike": 110}),
    ("k120", "Strike $120", {**NOTEBOOK_OPTION, "strike": 120}),
    ("k90", "Strike $90", {**NOTEBOOK_OPTION, "strike": 90}),
]
NOTEBOOK_LOANS = {"pd": 10, "lgd1": 40, "lgd2": 60, "threshold": 80}
RISK_PRESETS = [
    ("rho0", "The notebook's loans, independent (ρ = 0)", {**NOTEBOOK_LOANS, "rho": 0, "measure": "tail"}),
    ("rho8", "Dependent (ρ = 0.8)", {**NOTEBOOK_LOANS, "rho": 0.8, "measure": "tail"}),
    ("rho10", "Shared fate (ρ = 1)", {**NOTEBOOK_LOANS, "rho": 1, "measure": "tail"}),
    ("el8", "Expected loss, ρ = 0.8", {**NOTEBOOK_LOANS, "rho": 0.8, "measure": "expected"}),
]


def price_inputs(option):
    """The workload's inputs for a call: the risk-neutral weights, each scenario's payoff, the bound and the discount
    (model.js: option())."""
    p = (TODAY * (1 + option["rate"]) - option["down"]) / (option["up"] - option["down"])
    payoffs = [max(option["down"] - option["strike"], 0), max(option["up"] - option["strike"], 0)]
    return {"scenario_qubits": 1, "probabilities": [round(1 - p, 12), round(p, 12)], "payoffs": payoffs,
            "bound": max(40, 10 * math.ceil(max(payoffs) / 10)), "discount": round(1 + option["rate"], 12)}


def risk_inputs(loans):
    """The workload's inputs for the two loans: the four joint outcomes' probabilities (neither, loan 1 only, loan 2
    only, both), and either 1 for a loss above the threshold and 0 otherwise (bound 1), or the loss itself (bound the
    largest loss) (model.js: loans())."""
    p, r = loans["pd"] / 100, loans["rho"]
    q = 1 - p
    probabilities = [round(v, 12) for v in ((1 - r) * q * q + r * q, (1 - r) * p * q, (1 - r) * p * q,
                                            (1 - r) * p * p + r * p)]
    losses = [0, loans["lgd1"], loans["lgd2"], loans["lgd1"] + loans["lgd2"]]
    if loans["measure"] == "tail":
        return {"scenario_qubits": 2, "probabilities": probabilities,
                "payoffs": [1 if loss > loans["threshold"] else 0 for loss in losses], "bound": 1, "discount": 1}
    return {"scenario_qubits": 2, "probabilities": probabilities, "payoffs": losses,
            "bound": loans["lgd1"] + loans["lgd2"], "discount": 1}


PAGES = {"price": (PRICE_PRESETS, price_inputs), "risk": (RISK_PRESETS, risk_inputs)}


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


def main(folder, *pages):
    for page in pages or PAGES:
        presets, inputs = PAGES[page]
        found = []
        for key, name, model in presets:
            given = inputs(model)
            run = record(given)
            found.append({"key": key, "name": name, "model": model, "inputs": given, "shots": SHOTS, "ideal": run})
            print(page, key, round(run["estimate"], 4), round(run["exact"], 4), run["seconds"], "s", flush=True)
        path = pathlib.Path(folder) / f"{page}.json"
        path.write_text(json.dumps(found, separators=(",", ":")))
        print("written", path)


if __name__ == "__main__":
    main(*sys.argv[1:])
