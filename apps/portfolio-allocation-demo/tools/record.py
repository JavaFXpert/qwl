"""Record real runs of the portfolio-allocation workload on the ideal simulator, one for each of the demo's preset
cases: the outputs the page replays, and how long the run took. Runs locally and contacts nothing.

    python apps/portfolio-allocation-demo/tools/record.py apps/portfolio-allocation-demo/web/data/recorded.json

The presets are the course notebook's eight cases (its section 3.7), on its four fictional assets."""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time

EXAMPLES = pathlib.Path(__file__).resolve().parents[3] / "examples"
sys.path.insert(0, str(EXAMPLES))
from lib import portfolio_allocation as pa  # noqa: E402

NAMES = ["STDY", "GROW", "UTIL", "HEDG"]
KEYS = {"Base budget": "base", "Sector cap": "sector", "Gaussian risk": "gaussian", "Rebalance free": "rebalance",
        "Rebalance fees": "fees", "Fees + sector": "fees-sector", "Stress guardrail": "stress", "High fees": "high-fees"}
SHOTS = 1024
KEEP = ("exact", "methods", "per_circuit", "archive", "strengths", "beats_guessing", "budget_share", "budget_by_chance")


def record(case):
    sets = ["--set", f"menu={json.dumps(pa.MENU)}", "--set", f"shots={SHOTS}"]
    for key, value in case.items():
        sets += ["--set", f"{key}={json.dumps(value)}"]
    with tempfile.TemporaryDirectory() as home:
        start = time.monotonic()
        done = subprocess.run(["qwl", "run", "20-portfolio-allocation.qwl.yaml", *sets, "--json", "-q"], cwd=EXAMPLES,
                              capture_output=True, text=True, env={**os.environ, "QWL_HOME": home,
                                                                   "QWL_STATE_DIR": str(pathlib.Path(home) / "run")})
        seconds = time.monotonic() - start
    if done.returncode != 0:
        sys.exit(done.stderr[-2000:])
    out = json.loads(done.stdout)
    return {k: out[k] for k in KEEP} | {"seconds": round(seconds, 2)}


def main(path):
    found = []
    for name, case in pa.CASES.items():
        run = record(case)
        found.append({"key": KEYS[name], "name": name, "names": NAMES, "menu": pa.MENU, "case": case, "shots": SHOTS,
                      "ideal": run})
        print(KEYS[name], run["exact"]["feasible"], [m["profit_gap"] for m in run["methods"]], run["seconds"], "s",
              flush=True)
    pathlib.Path(path).write_text(json.dumps(found, separators=(",", ":")))
    print("written", path)


if __name__ == "__main__":
    main(sys.argv[1])
