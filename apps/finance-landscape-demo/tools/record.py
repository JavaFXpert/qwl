"""Record real runs of the demo's workloads on the ideal simulator, one for each preset of each page: the outputs a
page replays, and how long the run took. Runs locally and contacts nothing.

    python apps/finance-landscape-demo/tools/record.py apps/finance-landscape-demo/web/data            every page
    python apps/finance-landscape-demo/tools/record.py apps/finance-landscape-demo/web/data decide     one of them

Decide (the course notebook's section 1.2): examples/19-trade-settlement.qwl.yaml on the notebook's three accounts
and four trades, the same with A starting at $70 (T4 can then settle), six trades, and eight between four accounts, at
32 shots per strength of the penalty.

Price (the course notebook's section 1.3): an asset worth $100 today and $80 or $130 on the payoff date, money growing
5% over the period, and a call struck at $100 (the notebook's), $110 (its check), $120 (its "try one number") or $90
(the low end of its guided range).

Risk (its section 1.4): two loans of $100, each defaulting with probability 10%, losing 40% and 60% when they do, the
chance of losing more than $80 at a dependence of 0 and 0.8 (the notebook's) and 1 (its "also try 1"), and the
expected loss at 0.8.

Learn (its section 1.5): examples/18-quantum-features.qwl.yaml on each of its datasets (the notebook's moons, circles
and xor), at a precision of 0.05; the recording carries the observations too, for the page to draw. On the ideal
simulator the features are exact, whatever the precision.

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
DECIDE_KEEP = ("choice", "exact_best", "found_best", "gap", "archive", "per_strength", "feasible_share",
               "feasible_by_chance", "beats_guessing", "batches")
LEARN_KEEP = ("results", "quantum_log_loss", "constant_log_loss", "exact_quantum_log_loss", "feature_error", "sizes")
FEATURE_DATA = EXAMPLES / "lib" / "feature_data.json"

NOTEBOOK_ACCOUNTS = [[40, 0], [10, 1], [0, 1]]
NOTEBOOK_TRADES = [[0, 1, 40, 1, 8], [1, 2, 30, 1, 7], [2, 0, 20, 1, 6], [0, 2, 70, 1, 20]]
DECIDE_PRESETS = [
    ("nb", "The notebook's four trades", {"accounts": NOTEBOOK_ACCOUNTS, "trades": NOTEBOOK_TRADES}),
    ("a70", "A starts with $70", {"accounts": [[70, 0], [10, 1], [0, 1]], "trades": NOTEBOOK_TRADES}),
    ("six", "Six trades", {"accounts": NOTEBOOK_ACCOUNTS, "trades": NOTEBOOK_TRADES + [[2, 1, 10, 1, 5], [1, 0, 20, 1, 4]]}),
    ("eight", "Eight trades, four accounts", {"accounts": [[50, 0], [20, 1], [0, 2], [30, 1]], "trades": NOTEBOOK_TRADES + [
        [3, 2, 30, 1, 9], [2, 3, 40, 1, 5], [1, 3, 20, 1, 6], [3, 0, 10, 1, 3]]}),
]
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


def decide_inputs(ledger):
    """The workload's inputs for a ledger: the number of trades, the accounts and the trades (settlement.js; the
    server's ledger_inputs())."""
    return {"trade_count": len(ledger["trades"]), "accounts": ledger["accounts"], "trades": ledger["trades"]}


LEARN_PRESETS = [
    ("moons", "The notebook's two moons", {"dataset": "moons"}),
    ("circles", "Two circles", {"dataset": "circles"}),
    ("xor", "A checkerboard (xor)", {"dataset": "xor"}),
]


def learn_inputs(model):
    """The workload's inputs for the Learn page: its dataset (the precision is the page's setting)."""
    return {"dataset": model["dataset"]}


# page: (presets, the model's inputs, the workload, the page's setting and its value when recorded, outputs kept)
PAGES = {"decide": (DECIDE_PRESETS, decide_inputs, "19-trade-settlement.qwl.yaml", "shots", 32, DECIDE_KEEP),
         "price": (PRICE_PRESETS, price_inputs, "17-amplitude-estimation.qwl.yaml", "shots", SHOTS, KEEP),
         "risk": (RISK_PRESETS, risk_inputs, "17-amplitude-estimation.qwl.yaml", "shots", SHOTS, KEEP),
         "learn": (LEARN_PRESETS, learn_inputs, "18-quantum-features.qwl.yaml", "precision", 0.05, LEARN_KEEP)}


def record(given, workload="17-amplitude-estimation.qwl.yaml", setting="shots", value=SHOTS, keep=KEEP):
    sets = [a for k, v in given.items() for a in ("--set", f"{k}={json.dumps(v) if not isinstance(v, str) else v}")]
    sets += ["--set", f"{setting}={value}"]
    with tempfile.TemporaryDirectory() as home:
        start = time.monotonic()
        done = subprocess.run(["qwl", "run", workload, *sets, "--json", "-q"], cwd=EXAMPLES,
                              capture_output=True, text=True, env={**os.environ, "QWL_HOME": home,
                                                                   "QWL_STATE_DIR": str(pathlib.Path(home) / "run")})
        seconds = time.monotonic() - start
    if done.returncode != 0:
        sys.exit(done.stderr[-2000:])
    out = json.loads(done.stdout)
    return {k: out[k] for k in keep} | {"seconds": round(seconds, 2)}


def main(folder, *pages):
    for page in pages or PAGES:
        presets, inputs, workload, setting, value, keep = PAGES[page]
        found = []
        for key, name, model in presets:
            given = inputs(model)
            run = record(given, workload, setting, value, keep)
            entry = {"key": key, "name": name, "model": model, "inputs": given, setting: value, "ideal": run}
            if page == "decide":
                print(page, key, run["choice"]["bits"], run["exact_best"]["bits"], run["seconds"], "s", flush=True)
            elif page == "learn":
                entry["points"] = json.loads(FEATURE_DATA.read_text())[model["dataset"]]
                print(page, key, round(run["quantum_log_loss"], 3), run["seconds"], "s", flush=True)
            else:
                print(page, key, round(run["estimate"], 4), round(run["exact"], 4), run["seconds"], "s", flush=True)
            found.append(entry)
        path = pathlib.Path(folder) / f"{page}.json"
        path.write_text(json.dumps(found, separators=(",", ":")))
        print("written", path)


if __name__ == "__main__":
    main(*sys.argv[1:])
