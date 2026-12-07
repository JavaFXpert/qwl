"""Record real runs of the portfolio-selection workload on the ideal simulator, one for each preset menu of the
demo: the outputs the page replays, and how long the run took. Runs locally and contacts nothing.

    python apps/portfolio-selection-demo/tools/record.py apps/portfolio-selection-demo/web/data/recorded.json

The assets are the course notebook's ten fictional ones; the presets are the ten, the first eight, the first six,
and four with the one that moves against the economy."""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time

EXAMPLES = pathlib.Path(__file__).resolve().parents[3] / "examples"
NOTEBOOK = [("STDY", [5.0, 3, 1, 3.0]), ("GROW", [8.0, 8, 2, 5.0]), ("INDU", [7.0, 7, 4, 4.0]),
            ("UTIL", [4.0, 1, 3, 2.0]), ("HEDG", [2.0, -4, 1, 3.0]), ("TECH", [10.0, 10, 3, 6.0]),
            ("HLTH", [6.0, 4, -1, 3.5]), ("CONS", [4.5, 2, 2, 2.5]), ("REAL", [5.5, 3, 5, 4.0]),
            ("GLBL", [7.5, 5, -2, 4.5])]
PICK = lambda *names: [(n, row) for n, row in NOTEBOOK if n in names]  # noqa: E731
PRESETS = [
    ("ten", "The notebook's ten", NOTEBOOK),
    ("eight", "Eight of the ten", NOTEBOOK[:8]),
    ("six", "Six of the ten", NOTEBOOK[:6]),
    ("hedge", "Four, with a hedge", PICK("GROW", "UTIL", "HEDG", "TECH")),
]
RULE = {"confidence": 0.95, "cvar_limit": 10}
KEEP = ("choice", "exact_best", "gap", "front", "archive", "per_weight", "beats_guessing", "on_front", "front_coverage")


def record(assets):
    menu = [row for _, row in assets]
    sets = ["--set", f"assets={len(menu)}", "--set", f"menu={json.dumps(menu)}"]
    with tempfile.TemporaryDirectory() as home:
        start = time.monotonic()
        done = subprocess.run(["qwl", "run", "16-portfolio-selection.qwl.yaml", *sets, "--json", "-q"], cwd=EXAMPLES,
                              capture_output=True, text=True, env={**os.environ, "QWL_HOME": home,
                                                                   "QWL_STATE_DIR": str(pathlib.Path(home) / "run")})
        seconds = time.monotonic() - start
    if done.returncode != 0:
        sys.exit(done.stderr[-2000:])
    out = json.loads(done.stdout)
    return {k: out[k] for k in KEEP} | {"seconds": round(seconds, 2)}


def main(path):
    found = []
    for key, name, assets in PRESETS:
        run = record(assets)
        found.append({"key": key, "name": name, "names": [n for n, _ in assets], "menu": [r for _, r in assets],
                      "rule": RULE, "shots": 16, "ideal": run})
        print(key, run["choice"]["profit"], run["exact_best"]["profit"], run["seconds"], "s", flush=True)
    pathlib.Path(path).write_text(json.dumps(found, separators=(",", ":")))
    print("written", path)


if __name__ == "__main__":
    main(sys.argv[1])
