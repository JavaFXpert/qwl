"""Set the expectation of examples/17-amplitude-estimation.qwl.yaml from noisy simulations, against a device that
answers at random.

    python tools/calibrate_amplitude_estimation.py [--models 8] [--simulators FakeKingston,FakeFez]

For one and for two scenario qubits, the course notebook's models (its option at strikes of $100 and $110; its two
loans' severe-loss probability at rho = 0 and 0.8, and their expected loss) and a few random models are run with QWL on
fake IBM machines (their noise models, on this computer) and on the ideal simulator. The threshold on the estimate's
error has to sit above what the noisy runs give. For comparison, the same models are "estimated" from a device that
answers 0 or 1 at random with the same shots, many times over: the share of those the threshold would refuse is
printed too. Such a device gives a near 1/2 whatever the model, so it cannot be refused when the exact a is near 1/2.
Contacts nothing: run it with the IBM variables unset (env -u QISKIT_IBM_TOKEN -u QISKIT_IBM_INSTANCE).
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
WORKLOAD = ROOT / "examples" / "17-amplitude-estimation.qwl.yaml"
sys.path.insert(0, str(ROOT / "examples"))
from lib import amplitude_estimation as ae  # noqa: E402


def credit(rho):
    return [.81 + .09 * rho, .09 * (1 - rho), .09 * (1 - rho), .01 + .09 * rho]


NOTEBOOK = [
    ("option, strike $100", {"scenario_qubits": 1, "probabilities": [.5, .5], "payoffs": [0, 30], "bound": 40,
                             "discount": 1.05}),
    ("option, strike $110", {"scenario_qubits": 1, "probabilities": [.5, .5], "payoffs": [0, 20], "bound": 40,
                             "discount": 1.05}),
    ("P(loss > $80), rho 0", {"scenario_qubits": 2, "probabilities": credit(0), "payoffs": [0, 0, 0, 1], "bound": 1,
                              "discount": 1}),
    ("P(loss > $80), rho 0.8", {"scenario_qubits": 2, "probabilities": credit(.8), "payoffs": [0, 0, 0, 1],
                                "bound": 1, "discount": 1}),
    ("expected loss, rho 0.8", {"scenario_qubits": 2, "probabilities": credit(.8), "payoffs": [0, 40, 60, 100],
                                "bound": 100, "discount": 1}),
]


def random_model(rng, scenario_qubits):
    """Probabilities from a flat Dirichlet, payoffs from 0 to a bound of 10 to 100 (a few of them 0)."""
    n = 2 ** scenario_qubits
    p = [round(float(v), 4) for v in rng.dirichlet(np.ones(n))]
    p[-1] = round(1 - sum(p[:-1]), 4)
    bound = float(rng.choice([10, 40, 100]))
    payoffs = [0.0 if rng.random() < 0.3 else round(float(rng.uniform(0, bound)), 2) for _ in range(n)]
    return {"scenario_qubits": scenario_qubits, "probabilities": p, "payoffs": payoffs, "bound": bound,
            "discount": 1.0}


def run(inputs, simulator, home):
    sets = [a for k, v in inputs.items() for a in ("--set", f"{k}={json.dumps(v)}")]
    done = subprocess.run(["qwl", "run", str(WORKLOAD), "--simulator", simulator, "--json", "-q", *sets],
                          capture_output=True, text=True, cwd=home, env={**os.environ, "QWL_HOME": str(home)})
    if done.returncode != 0:
        sys.exit(done.stderr[-3000:])
    return json.loads(done.stdout)


def at_random(inputs, shots, trials, rng):
    """The amplitude errors of a device that reads 0 or 1 at random on every shot."""
    exact = ae.prepare(**inputs)["a_exact"]
    errors = []
    for _ in range(trials):
        trace = [{"power": k, "hits": int(rng.binomial(shots, 0.5)), "shots": shots} for k in ae.POWERS]
        errors.append(abs(ae.most_likely(trace) - exact))
    return exact, np.array(errors)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--models", type=int, default=8, help="random models per number of scenario qubits")
    parser.add_argument("--simulators", default="FakeKingston,FakeFez")
    parser.add_argument("--trials", type=int, default=500, help="trials of the random device per model")
    parser.add_argument("--threshold", type=float, default=0.1, help="the threshold to report against")
    args = parser.parse_args()
    rng = np.random.default_rng(1904)
    simulators = ["ideal", *args.simulators.split(",")]
    models = NOTEBOOK + [(f"random, {q} scenario qubit(s)", random_model(rng, q))
                         for q in (1, 2) for _ in range(args.models)]
    table = []
    with tempfile.TemporaryDirectory() as home:
        for name, inputs in models:
            exact, chance = at_random(inputs, 256, args.trials, rng)
            row = {"name": name, "exact": exact, "random_refused": float(np.mean(chance > args.threshold))}
            for sim in simulators:
                out = run(inputs, sim, pathlib.Path(home))
                row[sim] = abs(out["amplitude"]["estimated"] - exact)
                row[sim + " ordinary"] = abs(out["ordinary"]["amplitude"] - exact)
            table.append(row)
            print(f"{name:28s} a={exact:.4f}  " + "  ".join(
                f"{s} {row[s]:.4f} (ordinary {row[s + ' ordinary']:.4f})" for s in simulators)
                + f"  random device refused {row['random_refused']:.0%}", flush=True)
    print("\nOver all models, the largest amplitude error:")
    for sim in simulators:
        print(f"  {sim}: amplified {max(r[sim] for r in table):.4f}, ordinary {max(r[sim + ' ordinary'] for r in table):.4f}")
    far = [r for r in table if abs(r["exact"] - 0.5) > 2 * args.threshold]
    if far:
        print(f"  a threshold of {args.threshold} refuses the random device in at least "
              f"{min(r['random_refused'] for r in far):.0%} of trials, for the models whose a is more than "
              f"{2 * args.threshold} from 1/2")


if __name__ == "__main__":
    main()
